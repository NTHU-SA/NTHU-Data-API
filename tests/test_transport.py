"""Offline tests for TDX off-campus transport integration, caching, REST, and MCP."""

import asyncio
import json
import logging
from collections import Counter
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from pydantic import SecretStr

from data_api.api.api import app, create_app
from data_api.core import config
from data_api.core.exceptions import (
    FeatureDisabledException,
    UpstreamBusyException,
    UpstreamException,
    UpstreamResponseException,
)
from data_api.core.settings import settings
from data_api.domain.transport.catalog import ALL_CITY_TDX_STOP_NAMES, CITY_SITE, CITY_STOPS, TZ
from data_api.domain.transport.services import TransportService, transport_service
from data_api.domain.transport.tdx import Feed, TdxClient
from data_api.mcp.server import mcp
from data_api.mcp.tools.transport import _get_public_transit, _get_youbike_status
from data_api.models.transport import (
    BusArrivalStatus,
    CityBusStop,
    CoachRoute,
    YouBikeServiceStatus,
    YouBikeStation,
)
from data_api.runtime import Runtime, bind_runtime

BASE_NOW = datetime(2026, 12, 14, 16, 0, tzinfo=TZ)


@pytest.fixture
def tdx_env(monkeypatch):
    timer = Mock(return_value=0.0)
    monkeypatch.setattr(settings, "tdx_enabled", True)
    monkeypatch.setattr(settings, "tdx_client_id", SecretStr("test-client-id"))
    monkeypatch.setattr(settings, "tdx_client_secret", SecretStr("test-client-secret"))
    monkeypatch.setattr(settings, "tdx_cache_ttl", 60)
    transport_service.reset()
    monkeypatch.setattr(transport_service.tdx, "_clock", timer)
    monkeypatch.setattr(transport_service, "_now", lambda: BASE_NOW)
    yield timer
    transport_service.reset()


def make_client(reply, *, clock=None, cache_ttl: float = 60.0) -> TdxClient:
    clock_fn = clock or Mock(return_value=0.0)

    async def handle(request):
        if request.method == "POST":
            return httpx.Response(200, json={"access_token": "tok-1", "expires_in": 300})
        return await reply(request)

    return TdxClient(
        client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
        client_id="cid",
        client_secret="csecret",
        cache_ttl=cache_ttl,
        clock=clock_fn,
    )


def test_settings_default_tdx_disabled():
    assert settings.tdx_enabled is False or isinstance(settings.tdx_enabled, bool)
    fresh = type(settings)(_env_file=None)
    assert fresh.tdx_enabled is False
    assert fresh.tdx_cache_ttl == 60


async def test_disabled_tdx_blocks_network_and_keeps_other_endpoints_healthy(
    monkeypatch, mock_upstream, dataset_runtime
):
    calls: list[str] = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200, json=[])

    mock_upstream(handler)
    monkeypatch.setattr(settings, "tdx_enabled", False)
    monkeypatch.setattr(settings, "tdx_client_id", SecretStr(""))
    monkeypatch.setattr(settings, "tdx_client_secret", SecretStr(""))

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as rest:
        for path in ("/transport/city-buses", "/transport/coaches", "/transport/youbike"):
            resp = await rest.get(path)
            assert resp.status_code == 503
            assert resp.json() == {"detail": "TDX transport service is disabled"}
        assert (await rest.get("/")).status_code == 200
        assert (await rest.get("/courses")).status_code == 200

    async with Client(mcp) as client:
        for tool, args in (
            ("get_public_transit", {"mode": "city_bus"}),
            ("get_public_transit", {"mode": "coach"}),
            ("get_youbike_status", {}),
        ):
            res = await client.call_tool(tool, args, raise_on_error=False)
            assert res.is_error
            assert res.content[0].text == "TDX transport service is disabled"

    assert calls == []


async def test_enabled_without_credentials_allows_startup_and_returns_503(
    monkeypatch, caplog, mock_upstream
):
    calls: list[str] = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == "/file_details.json":
            return httpx.Response(
                200,
                json={
                    "file_details": {
                        "/": [{"name": ep, "version": "v1"} for ep in config.PREFETCH_ENDPOINTS]
                    }
                },
            )
        if request.url.path == "/courses/sources.json":
            return httpx.Response(200, json={"semesters": []})
        if request.url.path in {"/buses.json", "/maps.json", "/libraries/rss.json"}:
            return httpx.Response(200, json={})
        return httpx.Response(200, json=[])

    mock_upstream(handler)
    local_app = create_app()
    monkeypatch.setattr(settings, "tdx_enabled", True)
    monkeypatch.setattr(settings, "tdx_client_id", SecretStr(""))
    monkeypatch.setattr(settings, "tdx_client_secret", SecretStr(""))

    with caplog.at_level(logging.WARNING):
        async with local_app.router.lifespan_context(local_app):
            assert "TDX transport is enabled without credentials" in caplog.text
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=local_app), base_url="http://test"
            ) as client:
                ping = await client.get("/ping")
                assert ping.status_code == 200
                resp = await client.get("/transport/youbike")
                assert resp.status_code == 503
                assert resp.json() == {"detail": "TDX transport service is not configured"}

                mcp_resp = await client.post(
                    "/mcp",
                    headers={"Accept": "application/json, text/event-stream"},
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": "get_youbike_status", "arguments": {}},
                    },
                )
                msg = json.loads(
                    next(
                        line.removeprefix("data: ")
                        for line in mcp_resp.text.splitlines()
                        if line.startswith("data: ")
                    )
                )
                assert msg["result"]["isError"] is True
                assert msg["result"]["content"][0]["text"] == (
                    "TDX transport service is not configured"
                )
    assert not any("tdx.transportdata.tw" in p for p in calls)


async def test_tdx_token_cache_eviction_on_401_and_invalid_token_payload():
    clock = Mock(return_value=0.0)
    token_calls = 0
    api_calls = 0

    async def handle(request):
        nonlocal token_calls, api_calls
        if request.method == "POST":
            token_calls += 1
            body = request.content.decode()
            assert "client_id=cid" in body
            assert "client_secret=csecret" in body
            return httpx.Response(
                200, json={"access_token": f"tok-{token_calls}", "expires_in": 120}
            )
        api_calls += 1
        if api_calls == 1:
            assert request.headers["Authorization"] == "Bearer tok-1"
            return httpx.Response(401, json=[])
        return httpx.Response(200, json=[])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        client = TdxClient(
            client=http,
            client_id="cid",
            client_secret="csecret",
            clock=clock,
        )
        with pytest.raises(UpstreamException):
            await client._get(Feed.BIKE_STATIONS)
        assert token_calls == 1
        # 401 cleared tok-1, so next request fetches tok-2
        rows = await client._get(Feed.BIKE_STATIONS)
        assert rows == []
        assert token_calls == 2
        # Token valid until 120 - 30 = 90s; at 89s it reuses tok-2
        clock.return_value = 89.0
        await client._token(http)
        assert token_calls == 2
        clock.return_value = 90.0
        await client._token(http)
        assert token_calls == 3


async def test_tdx_token_invalid_payload_and_missing_direct_credentials():
    async def bad_token(request):
        return httpx.Response(200, json={"access_token": "", "expires_in": 0})

    async with httpx.AsyncClient(transport=httpx.MockTransport(bad_token)) as http:
        bad_client = TdxClient(client=http, client_id="cid", client_secret="csecret")
        with pytest.raises(UpstreamResponseException):
            await bad_client.get_youbike_feeds()

        no_creds = TdxClient(client=http, client_id="", client_secret="")
        with pytest.raises(FeatureDisabledException, match="not configured"):
            await no_creds._token(http)


async def test_empty_bulk_feeds_are_shared_and_only_live_data_expires_after_a_minute():
    clock = Mock(return_value=0.0)
    calls = Counter()

    async def reply(request):
        calls[request.url.path] += 1
        return httpx.Response(200, json=[])

    client = make_client(reply, clock=clock)
    async with client.client:

        async def query():
            return await asyncio.gather(
                client.get_city_bus_rows(("北校門",)),
                client.get_coach_rows_batch(("2011",)),
            )

        await asyncio.gather(query(), query(), query())
        assert len(calls) == 5
        assert set(calls.values()) == {1}

        clock.return_value = 59.99
        await client.get_city_bus_rows(("清華大學",))
        await client.get_coach_rows("1822")
        assert set(calls.values()) == {1}

        clock.return_value = 60.0
        await query()
        assert calls.total() == 7
        for path, count in calls.items():
            assert count == (2 if "EstimatedTimeOfArrival" in path else 1)


async def test_all_transport_directories_expire_at_four_hours():
    clock = Mock(return_value=0.0)
    calls = Counter()

    async def reply(request):
        calls[request.url.path] += 1
        return httpx.Response(200, json=[])

    directories = (Feed.CITY_ROUTES, Feed.COACH_ROUTES, Feed.COACH_STOPS, Feed.BIKE_STATIONS)
    client = make_client(reply, clock=clock)
    async with client.client:
        for instant, expected in [(0, 1), (3600, 1), (14399.99, 1), (14400, 2)]:
            clock.return_value = instant
            for feed in directories:
                await client._get(feed)
            assert len(calls) == len(directories)
            assert set(calls.values()) == {expected}


async def test_quota_is_rolling_and_does_not_queue_or_charge_hits(monkeypatch):
    clock = Mock(return_value=0.0)
    calls = []

    async def reply(request):
        calls.append(request.url.path)
        return httpx.Response(200, json=[])

    client = make_client(reply, clock=clock)
    async with client.client:
        monkeypatch.setattr(asyncio, "sleep", AsyncMock(side_effect=AssertionError("queued")))
        await client._get(Feed.CITY_ETA)
        clock.return_value = 10.0
        await client._get(Feed.CITY_ROUTES)
        await client.get_coach_rows_batch(("2011",))
        assert len(calls) == 5
        clock.return_value = 59.99
        with pytest.raises(UpstreamBusyException):
            await client.get_youbike_feeds()
        assert await client.get_city_bus_rows(("北校門",)) == []
        assert len(calls) == 5

        # Only the first slot has reopened. Keep the directory for the next attempt.
        clock.return_value = 60.0
        with pytest.raises(UpstreamBusyException):
            await client.get_youbike_feeds()
        assert len(calls) == 6
        assert "/Bike/Station/" in calls[-1]
        clock.return_value = 70.0
        assert await client.get_youbike_feeds() == ([], [])
        assert len(calls) == 7
        assert "/Bike/Availability/" in calls[-1]


async def test_concurrent_misses_cannot_overspend_and_inflight_hits_still_join():
    release = asyncio.Event()
    full = asyncio.Event()
    calls = []

    async def reply(request):
        calls.append(request.url.path)
        if len(calls) == 5:
            full.set()
        await release.wait()
        return httpx.Response(200, json=[])

    client = make_client(reply)
    async with client.client, asyncio.timeout(3):
        tasks = [asyncio.create_task(client._get(feed)) for feed in Feed]
        await full.wait()
        duplicate = asyncio.create_task(client._get(Feed.CITY_ETA))
        await asyncio.sleep(0)
        assert not duplicate.done()
        release.set()
        results = await asyncio.gather(*tasks, return_exceptions=True)
        assert results.count([]) == 5
        assert sum(isinstance(result, UpstreamBusyException) for result in results) == 2
        assert await duplicate == []
        assert len(calls) == 5


@pytest.mark.parametrize(("headers", "delay"), [({}, 60), ({"Retry-After": "7"}, 7)])
async def test_tdx_429_blocks_new_fetches_but_preserves_cached_feeds(headers, delay):
    clock = Mock(return_value=0.0)
    calls = Counter()

    async def reply(request):
        feed = request.url.path.split("/")[-3]
        calls[feed] += 1
        if feed == "Availability" and calls[feed] == 1:
            return httpx.Response(429, headers=headers)
        return httpx.Response(200, json=[{"StationUID": "1"}])

    client = make_client(reply, clock=clock)
    async with client.client:
        with pytest.raises(UpstreamBusyException):
            await client.get_youbike_feeds()
        clock.return_value = delay - 0.01
        assert await client._get(Feed.BIKE_STATIONS) == [{"StationUID": "1"}]
        with pytest.raises(UpstreamBusyException):
            await client.get_city_bus_rows(("北校門",))
        assert calls == {"Station": 1, "Availability": 1}
        clock.return_value = delay
        stations, counts = await client.get_youbike_feeds()
        assert stations == counts == [{"StationUID": "1"}]
        assert calls == {"Station": 1, "Availability": 2}


async def test_token_429_sets_cooldown_before_releasing_token_lock():
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0)  # Let the second caller queue on the token lock.
        return httpx.Response(429, headers={"Retry-After": "12"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = TdxClient(client=http, client_id="cid", client_secret="csecret")
        results = await asyncio.gather(
            client._token(http), client._token(http), return_exceptions=True
        )
        assert all(isinstance(result, UpstreamBusyException) for result in results)
        assert calls == 1


async def test_oauth_rate_limit_is_shared_by_rest_and_mcp(tdx_env, mock_upstream):
    methods = []

    def handler(request):
        methods.append(request.method)
        if len(methods) == 1:
            return httpx.Response(429, headers={"Retry-After": "12"}, text="private error")
        if request.method == "POST":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 300})
        return httpx.Response(200, json=[])

    mock_upstream(handler)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as rest:
        response = await rest.get("/transport/youbike")
        assert response.status_code == 503
        assert response.json() == {"detail": "伺服器忙碌中，請稍後再試"}
        tdx_env.return_value = 11.99
        with pytest.raises(ToolError, match="伺服器忙碌中"):
            await _get_public_transit(mode="coach")
        assert methods == ["POST"]
        tdx_env.return_value = 12
        assert (await rest.get("/transport/youbike")).status_code == 200
        assert methods == ["POST", "POST", "GET", "GET"]


def test_transport_openapi_keeps_deployment_settings_private():
    schema = app.openapi()
    for path in ("/transport/city-buses", "/transport/coaches", "/transport/youbike"):
        operation = schema["paths"][path]["get"]
        assert "TDX_" not in json.dumps(operation)
        assert "忙碌" in operation["responses"]["503"]["description"]


async def test_transport_quota_is_shared_by_rest_and_mcp(tdx_env, mock_upstream):
    calls = []

    def handler(request):
        if request.method == "POST":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 300})
        calls.append(request.url)
        return httpx.Response(200, json=[])

    mock_upstream(handler)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as rest:
        first = await rest.get("/transport/coaches?route=2011")
        assert first.status_code == 200
        assert len(calls) == 3
        for url in calls:
            assert all(f"'{route.value}'" in url.params["$filter"] for route in CoachRoute)
        await _get_public_transit(mode="city_bus", stop=CityBusStop.north)
        assert len(calls) == 5
        busy = await rest.get("/transport/youbike")
        assert busy.status_code == 503
        assert busy.json() == {"detail": "伺服器忙碌中，請稍後再試"}
        assert "X-TDX-Fetched-At" not in busy.headers
        with pytest.raises(ToolError, match="伺服器忙碌中"):
            await _get_youbike_status()
        hit = await rest.get("/transport/coaches?route=1822")
        assert hit.status_code == 200
        assert hit.headers["X-TDX-Fetched-At"] == first.headers["X-TDX-Fetched-At"]
        assert len(calls) == 5
        tdx_env.return_value = 60.0
        assert (await rest.get("/transport/youbike")).status_code == 200
        assert len(calls) == 7

        # Once all directories are warm, only the three live feeds need refreshing.
        tdx_env.return_value = 120.0
        await _get_public_transit(mode="city_bus")
        await _get_public_transit(mode="coach")
        await _get_youbike_status()
        assert [url.path.rsplit("/v2/", 1)[-1] for url in calls[7:]] == [
            "Bus/EstimatedTimeOfArrival/City/Hsinchu",
            "Bus/EstimatedTimeOfArrival/InterCity",
            "Bike/Availability/City/Hsinchu",
        ]


async def test_failed_gets_consume_quota_without_caching_the_error():
    calls = 0

    async def reply(request):
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    client = make_client(reply)
    async with client.client:
        for _ in range(5):
            with pytest.raises(UpstreamException) as error:
                await client.get_youbike_feeds()
            assert error.value.status_code == 502
        with pytest.raises(UpstreamBusyException):
            await client.get_youbike_feeds()
        assert calls == 5


@pytest.mark.parametrize(
    "malformed",
    [
        {"RouteName": "83"},
        {"SubRouteUID": []},
        {"StopStatus": {}},
        {"SubRoutes": ["not-an-object"]},
        {"Stops": [{"StopName": {"Zh_tw": 83}}]},
    ],
)
async def test_tdx_rejects_malformed_nested_payloads(malformed):
    async def reply(request):
        return httpx.Response(200, json=[malformed])

    client = make_client(reply)
    try:
        with pytest.raises(UpstreamResponseException, match="Invalid TDX response payload"):
            await client._get(Feed.BIKE_STATIONS)
    finally:
        await client.client.aclose()


async def test_cancelling_one_caller_does_not_cancel_shared_inflight_request():
    started, release = asyncio.Event(), asyncio.Event()
    calls: list[str] = []

    async def reply(request):
        calls.append(request.url.path)
        if len(calls) == 1:
            started.set()
        await release.wait()
        return httpx.Response(200, json=[])

    client = make_client(reply)
    try:
        async with asyncio.timeout(3):
            first = asyncio.create_task(client.get_youbike_feeds())
            second = asyncio.create_task(client.get_youbike_feeds())
            await started.wait()
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            release.set()
            assert await second == ([], [])
        assert len(calls) == 2
    finally:
        await client.client.aclose()


async def test_reset_cancels_pending_fetches_without_repopulating_cache():
    started = asyncio.Event()
    calls = 0

    async def reply(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            await asyncio.Event().wait()
        return httpx.Response(200, json=[])

    client = make_client(reply)
    try:
        pending = asyncio.create_task(client._get(Feed.BIKE_STATIONS))
        await started.wait()
        client.reset()
        with pytest.raises(asyncio.CancelledError):
            await pending
        await asyncio.sleep(0)
        assert client._pending == {}
        assert await client._get(Feed.BIKE_STATIONS) == []
        assert calls == 2
    finally:
        await client.client.aclose()


async def test_city_buses_combined_filter_83a_inbound_aging_and_links(tdx_env, mock_upstream):
    captured_filters: list[str] = []
    now = BASE_NOW

    def handler(request):
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 300})
        if request.url.path.endswith("/Bus/Route/City/Hsinchu"):
            return httpx.Response(
                200,
                json=[
                    {
                        "RouteUID": "HSZ0008",
                        "RouteName": {"Zh_tw": "83", "En": "83"},
                        "SubRoutes": [
                            {
                                "SubRouteUID": "HSZ0008A2",
                                "SubRouteName": {"Zh_tw": "83A", "En": "83A"},
                                "Direction": 1,
                                "DestinationStopNameZh": "成德高中",
                                "DestinationStopNameEn": "Chengde Senior High School",
                                "Headsign": "清華大學→成德高中(區)",
                                "HeadsignEn": "NTHU -> Chengde",
                            }
                        ],
                    }
                ],
            )
        if request.url.path.endswith("/Bus/EstimatedTimeOfArrival/City/Hsinchu"):
            captured_filters.append(request.url.params.get("$filter", ""))
            return httpx.Response(
                200,
                json=[
                    {
                        "RouteUID": "HSZ0008",
                        "SubRouteUID": "HSZ0008A2",
                        "RouteName": {"Zh_tw": "83", "En": "83"},
                        "SubRouteName": {"Zh_tw": "83A", "En": "83A"},
                        "Direction": 1,
                        "StopName": {"Zh_tw": "清大北校門", "En": "North Campus"},
                        "StopStatus": 0,
                        "EstimateTime": 130,
                        "IsLastBus": False,
                        "SrcUpdateTime": now.isoformat(),
                    },
                    {
                        "RouteUID": "HSZ0182",
                        "SubRouteUID": "HSZ018201",
                        "RouteName": {"Zh_tw": "182", "En": "182"},
                        "SubRouteName": {"Zh_tw": "182", "En": "182"},
                        "Direction": 0,
                        "StopName": {"Zh_tw": "清華大學"},
                        "DestinationStopName": {"Zh_tw": "北大橋", "En": "Bei-Da Bridge"},
                        "StopStatus": 0,
                        "EstimateTime": 45,
                        "SrcUpdateTime": now.isoformat(),
                    },
                    {
                        "RouteUID": "HSZ0182",
                        "SubRouteUID": "HSZ018202",
                        "RouteName": {"Zh_tw": "182", "En": "182"},
                        "SubRouteName": {"Zh_tw": "182", "En": "182"},
                        "Direction": 1,
                        "StopName": {"Zh_tw": "清華大學"},
                        "DestinationStopName": {"Zh_tw": "高鐵新竹站"},
                        "StopStatus": 1,
                        "NextBusTime": (now + timedelta(minutes=25)).isoformat(),
                        "SrcUpdateTime": now.isoformat(),
                    },
                    {
                        "RouteUID": "HSZ0185",
                        "SubRouteUID": "HSZ018501",
                        "RouteName": {"Zh_tw": "先導公車", "En": "Pioneer Bus"},
                        "SubRouteName": {"Zh_tw": "先導公車", "En": "Pioneer Bus"},
                        "Direction": 0,
                        "StopName": {"Zh_tw": "清華大學"},
                        "StopStatus": 3,
                        "SrcUpdateTime": now.isoformat(),
                    },
                ],
            )
        return httpx.Response(404)

    mock_upstream(handler)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as rest:
        resp = await rest.get("/transport/city-buses")
        assert resp.status_code == 200
        fetched_at = resp.headers["X-TDX-Fetched-At"]
        assert datetime.fromisoformat(fetched_at.replace("Z", "+00:00")).tzinfo is not None
        payload = resp.json()
        assert len(payload) == len(CITY_STOPS)
        assert len(captured_filters) == 1
        for stop_name in ALL_CITY_TDX_STOP_NAMES:
            assert f"StopName/Zh_tw eq '{stop_name}'" in captured_filters[0]

        north = next(s for s in payload if s["stop_id"] == "北校門")
        assert len(north["arrivals"]) == 1
        a83 = north["arrivals"][0]
        assert a83["sub_route_name"] == "83A"
        assert a83["stop_name"] == "清大北校門"
        assert a83["destination"] == "成德高中"
        assert a83["headsign"] == "清華大學→成德高中(區)"
        assert a83["estimate_seconds"] == 130
        assert a83["estimate_minutes"] == 3
        assert a83["tracking_url"].endswith("507959224FCF2F028BB5E646DF28B6BB")

        nthu = next(s for s in payload if s["stop_id"] == "清華大學")
        assert [a["sub_route_name"] for a in nthu["arrivals"]] == ["182", "182", "先導公車"]
        assert nthu["arrivals"][0]["estimate_seconds"] == 45
        assert nthu["arrivals"][0]["estimate_minutes"] == 1
        assert nthu["arrivals"][1]["status"] == "not_departed"
        assert nthu["arrivals"][1]["next_bus_time"] is not None
        assert nthu["arrivals"][2]["status"] == "last_bus_passed"
        assert nthu["arrivals"][2]["tracking_url"] == CITY_SITE

        # 30 seconds later (cache hit, no extra TDX call): countdown ages dynamically
        tdx_env.return_value = 30.0
        transport_service._now = lambda: now + timedelta(seconds=30)
        aged_resp = await rest.get("/transport/city-buses?stop=北校門&route=83a")
        assert aged_resp.status_code == 200
        assert aged_resp.headers["X-TDX-Fetched-At"] == fetched_at
        assert len(captured_filters) == 1
        aged_north = aged_resp.json()[0]["arrivals"][0]
        assert aged_north["estimate_seconds"] == 100
        assert aged_north["estimate_minutes"] == 2


async def test_city_directory_outage_degrades_gracefully_while_coach_blocks(tdx_env, mock_upstream):
    def handler(request):
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 300})
        if "/Bus/Route/" in request.url.path:
            return httpx.Response(503)
        if "/Bus/StopOfRoute/" in request.url.path:
            return httpx.Response(200, json=[])
        return httpx.Response(
            200,
            json=[
                {
                    "RouteName": {"Zh_tw": "83"},
                    "SubRouteName": {"Zh_tw": "83"},
                    "StopName": {"Zh_tw": "北校門"},
                    "Direction": 0,
                    "StopStatus": 4,
                    "SrcUpdateTime": BASE_NOW.isoformat(),
                }
            ],
        )

    mock_upstream(handler)
    city = await transport_service.get_city_bus_arrivals(stop=CityBusStop.north)
    assert city[0].arrivals[0].status == BusArrivalStatus.no_service
    assert city[0].arrivals[0].destination is None

    with pytest.raises(UpstreamException):
        await transport_service.get_coach_arrivals(route=CoachRoute.route_2011)


async def test_arrival_edge_cases_next_bus_staleness_and_negative_remaining():
    now = BASE_NOW

    def make_row(**overrides):
        return {
            "RouteName": {"Zh_tw": "83"},
            "SubRouteName": {"Zh_tw": "83"},
            "StopName": {"Zh_tw": "北校門"},
            "Direction": 0,
            "StopStatus": 0,
            "SrcUpdateTime": now.isoformat(),
        } | overrides

    rows = [
        # Valid arriving soon (remaining = 20s -> estimate_seconds=20, estimate_minutes=1)
        make_row(SubRouteUID="S0", EstimateTime=20),
        # Negative remaining within -30s -> clamped to 0s, 0m
        make_row(
            SubRouteUID="S1",
            EstimateTime=10,
            SrcUpdateTime=(now - timedelta(seconds=30)).isoformat(),
        ),
        # Past -30s -> unavailable
        make_row(
            SubRouteUID="S2",
            EstimateTime=10,
            SrcUpdateTime=(now - timedelta(seconds=50)).isoformat(),
        ),
        # Stale > 5 min -> unavailable & is_fresh=False
        make_row(
            SubRouteUID="S3",
            EstimateTime=60,
            SrcUpdateTime=(now - timedelta(minutes=6)).isoformat(),
        ),
        # Not departed with past NextBusTime -> not_departed, next_bus_time=None
        make_row(
            SubRouteUID="S4",
            StopStatus=1,
            NextBusTime=(now - timedelta(minutes=1)).isoformat(),
        ),
        # Not departed with naive NextBusTime -> not_departed, next_bus_time=None
        make_row(SubRouteUID="S5", StopStatus=1, NextBusTime="2026-12-14T18:00:00"),
        # Does not stop here
        make_row(SubRouteUID="S6", StopStatus=2),
    ]

    client = make_client(lambda req: None)
    client.get_city_bus_rows = AsyncMock(return_value=rows)  # type: ignore[method-assign]
    svc = TransportService(tdx=client, enabled=True, now_fn=lambda: now)
    res = await svc.get_city_bus_arrivals(stop=CityBusStop.north)
    by_uid = {item.sub_route_uid: item for item in res[0].arrivals}
    assert by_uid["S0"].estimate_seconds == 20
    assert by_uid["S0"].estimate_minutes == 1
    assert by_uid["S1"].estimate_seconds == 0
    assert by_uid["S1"].estimate_minutes == 0
    assert by_uid["S2"].status == BusArrivalStatus.unavailable
    assert by_uid["S3"].status == BusArrivalStatus.unavailable
    assert by_uid["S3"].is_fresh is False
    assert by_uid["S4"].status == BusArrivalStatus.not_departed
    assert by_uid["S4"].next_bus_time is None
    assert by_uid["S5"].status == BusArrivalStatus.not_departed
    assert by_uid["S5"].next_bus_time is None
    assert by_uid["S6"].status == BusArrivalStatus.no_stop
    await client.client.aclose()


async def test_coach_mainline_filtering_stop_order_whitespace_and_routes(tdx_env, mock_upstream):
    queried_routes: set[str] = set()
    feed_paths: list[str] = []

    def handler(request):
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 300})
        if "/InterCity" in request.url.path:
            feed_paths.append(request.url.path)
            route_filter = request.url.params.get("$filter", "")
            queried_routes.update(
                route.value for route in CoachRoute if f"'{route.value}'" in route_filter
            )
        if request.url.path.endswith("/Bus/Route/InterCity") and (
            "'2011'" in request.url.params.get("$filter", "")
        ):
            return httpx.Response(
                200,
                json=[
                    {
                        "RouteUID": "THB2011",
                        "RouteName": {"Zh_tw": "2011", "En": "2011"},
                        "DepartureStopNameZh": "臺北轉運站",
                        "DepartureStopNameEn": "Taipei Bus Station",
                        "DestinationStopNameZh": "新竹轉運站",
                        "DestinationStopNameEn": "Hsinchu bus station",
                        "SubRoutes": [
                            {
                                "SubRouteUID": "THB201101",
                                "SubRouteName": {"Zh_tw": "2011", "En": "2011"},
                                "Direction": 0,
                                "Headsign": "臺北市→新竹轉運站",
                                "HeadsignEn": "Taipei -> Hsinchu",
                            },
                            {
                                "SubRouteUID": "THB201102",
                                "SubRouteName": {"Zh_tw": "2011", "En": "2011"},
                                "Direction": 1,
                                "Headsign": "新竹轉運站→臺北市",
                                "HeadsignEn": "Hsinchu -> Taipei",
                            },
                            {
                                "SubRouteUID": "THB2011B2",
                                "SubRouteName": {"Zh_tw": "2011B", "En": "2011B"},
                                "Direction": 1,
                                "Headsign": "香山牧場→臺北市",
                            },
                        ],
                    }
                ],
            )
        if request.url.path.endswith("/Bus/StopOfRoute/InterCity") and (
            "'2011'" in request.url.params.get("$filter", "")
        ):
            return httpx.Response(
                200,
                json=[
                    {
                        "RouteUID": "THB2011",
                        "SubRoutes": [
                            {
                                "SubRouteUID": "THB201102",
                                "Direction": 1,
                                "Stops": [
                                    {
                                        "StopUID": "S1",
                                        "StopSequence": 1,
                                        "StopName": {
                                            "Zh_tw": "新竹轉運站",
                                            "En": "Hsinchu bus station",
                                        },
                                    },
                                    {
                                        "StopUID": "S5",
                                        "StopSequence": 5,
                                        "StopName": {
                                            "Zh_tw": "清華大學",
                                            "En": "National Tsing Hua  University",
                                        },
                                    },
                                    {
                                        "StopUID": "S12",
                                        "StopSequence": 12,
                                        "StopName": {
                                            "Zh_tw": "臺北轉運站",
                                            "En": "Taipei Bus Station",
                                        },
                                    },
                                ],
                            },
                            {
                                "SubRouteUID": "THB2011B2",
                                "Direction": 1,
                                "Stops": [
                                    {
                                        "StopUID": "SB1",
                                        "StopSequence": 1,
                                        "StopName": {"Zh_tw": "新竹香山牧場"},
                                    }
                                ],
                            },
                        ],
                    }
                ],
            )
        if request.url.path.endswith("/Bus/EstimatedTimeOfArrival/InterCity") and (
            "'2011'" in request.url.params.get("$filter", "")
        ):
            return httpx.Response(
                200,
                json=[
                    {
                        "RouteUID": "THB2011",
                        "SubRouteUID": "THB2011B2",
                        "Direction": 1,
                        "StopName": {"Zh_tw": "新竹香山牧場"},
                        "StopStatus": 0,
                        "EstimateTime": 60,
                        "SrcUpdateTime": BASE_NOW.isoformat(),
                    },
                    {
                        "RouteUID": "THB2011",
                        "SubRouteUID": "THB201102",
                        "Direction": 1,
                        "StopUID": "S5",
                        "StopName": {"Zh_tw": "清華大學"},
                        "StopSequence": 5,
                        "StopStatus": 0,
                        "EstimateTime": 300,
                        "SrcUpdateTime": BASE_NOW.isoformat(),
                    },
                    {
                        "RouteUID": "THB2011",
                        "SubRouteUID": "THB201102",
                        "Direction": 1,
                        "StopUID": "S1",
                        "StopName": {"Zh_tw": "新竹轉運站"},
                        "StopSequence": 1,
                        "StopStatus": 0,
                        "EstimateTime": 120,
                        "SrcUpdateTime": (BASE_NOW - timedelta(seconds=60)).isoformat(),
                    },
                ],
            )
        if "/InterCity" in request.url.path:
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    mock_upstream(handler)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as rest:
        resp = await rest.get("/transport/coaches")
        assert resp.status_code == 200
        assert "X-TDX-Fetched-At" in resp.headers
        data = resp.json()
        assert [d["route_id"] for d in data] == ["2011", "2011"]
        assert [d["direction"] for d in data] == [0, 1]
        assert queried_routes == {route.value for route in CoachRoute}
        assert len(feed_paths) == 3
        d1 = data[1]
        assert d1["destination"] == "臺北轉運站"
        assert d1["headsign"] == "新竹轉運站→臺北市"
        assert [s["stop_name"] for s in d1["stops"]] == ["新竹轉運站", "清華大學", "臺北轉運站"]
        assert d1["stops"][1]["stop_name_en"] == "National Tsing Hua University"
        assert d1["stops"][1]["estimate_minutes"] == 5
        assert d1["stops"][2]["status"] == "unavailable"
        assert d1["source_updated_at"] == (BASE_NOW - timedelta(seconds=60)).isoformat()

        filtered = await rest.get("/transport/coaches?route=2011&direction=1&stop=tsing%20hua")
        assert filtered.status_code == 200
        assert len(filtered.json()) == 1
        assert [s["stop_name"] for s in filtered.json()[0]["stops"]] == ["清華大學"]

        # Alternate curated coach route is accepted
        alt = await rest.get("/transport/coaches?route=1822")
        assert alt.status_code == 200
        assert alt.json() == []
        assert len(feed_paths) == 3

        # Unsupported route returns 422
        assert (await rest.get("/transport/coaches?route=9999")).status_code == 422


async def test_youbike_7_stations_zero_counts_details_offline_stale_and_unavailable(
    tdx_env, mock_upstream
):
    now = BASE_NOW

    def handler(request):
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 300})
        if request.url.path.endswith("/Bike/Station/City/Hsinchu"):
            return httpx.Response(
                200,
                json=[
                    {
                        "StationUID": "HSZ1",
                        "StationName": {
                            "Zh_tw": "YouBike2.0_清華大學(北校門)",
                            "En": "YouBike2.0_NTHU (North Gate)",
                        },
                        "StationAddress": {"Zh_tw": "光復路二段101號", "En": "No.101"},
                        "StationPosition": {"PositionLat": 24.79684, "PositionLon": 120.99669},
                        "BikesCapacity": 80,
                    },
                    {
                        "StationUID": "HSZ2",
                        "StationName": {"Zh_tw": "YouBike2.0_清華大學(小吃部)"},
                        "BikesCapacity": 50,
                    },
                    {
                        "StationUID": "HSZ3",
                        "StationName": {"Zh_tw": "YouBike2.0_清華大學(台達館)"},
                        "BikesCapacity": 40,
                    },
                    {
                        "StationUID": "HSZ5",
                        "StationName": {"Zh_tw": "YouBike2.0_清大夜市"},
                        "BikesCapacity": 18,
                    },
                ],
            )
        if request.url.path.endswith("/Bike/Availability/City/Hsinchu"):
            return httpx.Response(
                200,
                json=[
                    {
                        "StationUID": "HSZ1",
                        "ServiceStatus": 1,
                        "AvailableRentBikes": 0,
                        "AvailableReturnBikes": 80,
                        "AvailableRentBikesDetail": {"GeneralBikes": 0, "ElectricBikes": 0},
                        "SrcUpdateTime": now.isoformat(),
                    },
                    {
                        "StationUID": "HSZ2",
                        "ServiceStatus": 2,
                        "UpdateTime": (now - timedelta(seconds=20)).isoformat(),
                    },
                    {
                        "StationUID": "HSZ3",
                        "ServiceStatus": 1,
                        "AvailableRentBikes": 5,
                        "AvailableReturnBikes": 35,
                        "UpdateTime": (now - timedelta(minutes=8)).isoformat(),
                    },
                    {
                        "StationUID": "HSZ5",
                        "ServiceStatus": 1,
                        "AvailableRentBikes": 7,
                        "AvailableReturnBikes": 11,
                        "AvailableRentBikesDetail": {"GeneralBikes": 4, "ElectricBikes": 3},
                        "SrcUpdateTime": (now - timedelta(seconds=10)).isoformat(),
                    },
                ],
            )
        return httpx.Response(404)

    mock_upstream(handler)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as rest:
        resp = await rest.get("/transport/youbike")
        assert resp.status_code == 200
        assert "X-TDX-Fetched-At" in resp.headers
        body = resp.json()
        assert len(body) == 7
        by_id = {s["station_id"]: s for s in body}

        assert by_id["清華大學(北校門)"]["status"] == YouBikeServiceStatus.live
        assert by_id["清華大學(北校門)"]["available_rent_bikes"] == 0
        assert by_id["清華大學(北校門)"]["general_bikes"] == 0
        assert by_id["清華大學(北校門)"]["electric_bikes"] == 0
        assert by_id["清華大學(北校門)"]["capacity"] == 80
        assert by_id["清華大學(小吃部)"]["status"] == YouBikeServiceStatus.offline
        assert by_id["清華大學(台達館)"]["status"] == YouBikeServiceStatus.stale
        assert by_id["清華大學(南大校區)"]["status"] == YouBikeServiceStatus.unavailable
        assert by_id["清大夜市"]["general_bikes"] == 4
        assert by_id["清大夜市"]["electric_bikes"] == 3

        single = await rest.get("/transport/youbike?station=清大夜市")
        assert single.status_code == 200
        assert [s["station_id"] for s in single.json()] == ["清大夜市"]


async def test_mcp_transport_tools_success_and_validation(tdx_env, mock_upstream):
    def handler(request):
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 300})
        if "/Bike/Station/" in request.url.path:
            return httpx.Response(
                200,
                json=[{"StationUID": "U1", "StationName": {"Zh_tw": "YouBike2.0_赤土崎公園"}}],
            )
        if "/Bike/Availability/" in request.url.path:
            return httpx.Response(
                200,
                json=[
                    {
                        "StationUID": "U1",
                        "ServiceStatus": 1,
                        "AvailableRentBikes": 3,
                        "AvailableReturnBikes": 96,
                        "SrcUpdateTime": BASE_NOW.isoformat(),
                    }
                ],
            )
        return httpx.Response(200, json=[])

    mock_upstream(handler)
    city_res = await _get_public_transit(mode="city_bus", stop=CityBusStop.north)
    assert [s["stop_id"] for s in city_res] == ["北校門"]

    coach_res = await _get_public_transit(mode="coach", route="1250")
    assert coach_res == []

    tdx_env.return_value = 60.0
    bike_res = await _get_youbike_status(station=YouBikeStation.chituqi)
    assert bike_res[0]["available_rent_bikes"] == 3

    with pytest.raises(ToolError, match="Unsupported coach route"):
        await _get_public_transit(mode="coach", route="9999")

    async with Client(mcp) as client:
        call = await client.call_tool("get_youbike_status", {"station": "赤土崎公園"})
        assert not call.is_error
        assert call.data[0]["station_id"] == "赤土崎公園"

        bad = await client.call_tool(
            "get_public_transit",
            {"mode": "coach", "route": "9999"},
            raise_on_error=False,
        )
        assert bad.is_error
        assert "Unsupported coach route" in bad.content[0].text


@pytest.mark.parametrize(
    "failure,expected_status,expected_detail",
    [
        (httpx.ReadTimeout, 504, "Upstream request timed out"),
        (httpx.ConnectError, 502, "Upstream service unavailable"),
        (429, 503, "伺服器忙碌中，請稍後再試"),
        (503, 502, "Upstream service unavailable"),
        ("invalid_json", 502, "Invalid response from upstream service"),
        ("invalid_shape", 502, "Invalid response from upstream service"),
        ("invalid_nested_shape", 502, "Invalid response from upstream service"),
    ],
)
async def test_transport_live_errors_and_headers(
    tdx_env, mock_upstream, failure, expected_status, expected_detail
):
    def handler(request):
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 300})
        if failure == "invalid_json":
            return httpx.Response(200, content=b"not-json")
        if failure == "invalid_shape":
            return httpx.Response(200, json={"unexpected": "dict"})
        if failure == "invalid_nested_shape":
            return httpx.Response(200, json=[{"StationName": "not-an-object"}])
        if isinstance(failure, int):
            return httpx.Response(failure, text="Private upstream text")
        raise failure("Private upstream exception", request=request)

    mock_upstream(handler)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as rest:
        resp = await rest.get("/transport/youbike", headers={"Origin": "https://example.com"})
    assert resp.status_code == expected_status
    assert resp.json() == {"detail": expected_detail}
    assert resp.headers["Access-Control-Allow-Origin"] == "*"
    assert float(resp.headers["X-Process-Time"]) >= 0

    async with Client(mcp) as client:
        res = await client.call_tool("get_youbike_status", {}, raise_on_error=False)
    assert res.is_error
    assert res.content[0].text == expected_detail


async def test_transport_unexpected_internal_error_is_safe(tdx_env, monkeypatch):
    async def fail(*args, **kwargs):
        raise RuntimeError("secret-token-value")

    monkeypatch.setattr(transport_service, "get_youbike_stations", fail)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as rest:
        resp = await rest.get("/transport/youbike")
    assert resp.status_code == 500
    assert resp.json() == {"detail": "Internal server error"}

    async with Client(mcp) as client:
        res = await client.call_tool("get_youbike_status", {}, raise_on_error=False)
    assert res.is_error
    assert res.content[0].text == "Internal server error"


async def test_two_runtimes_do_not_share_tdx_cache(monkeypatch, mock_upstream):
    monkeypatch.setattr(settings, "tdx_enabled", True)
    monkeypatch.setattr(settings, "tdx_client_id", SecretStr("cid"))
    monkeypatch.setattr(settings, "tdx_client_secret", SecretStr("csecret"))

    calls = 0

    def handler(request):
        nonlocal calls
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 300})
        calls += 1
        return httpx.Response(200, json=[])

    mock_upstream(handler)
    first = Runtime.create()
    second = Runtime.create()
    assert first.transport is not second.transport
    assert first.transport.tdx is not second.transport.tdx

    with bind_runtime(first):
        await first.transport.get_youbike_stations()
    assert calls == 2
    with bind_runtime(second):
        await second.transport.get_youbike_stations()
    assert calls == 4


async def test_direction_validation(tdx_env):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as rest:
        assert (await rest.get("/transport/coaches?direction=2")).status_code == 422

    async with Client(mcp) as client:
        bad = await client.call_tool(
            "get_public_transit",
            {"mode": "coach", "direction": 2},
            raise_on_error=False,
        )
        assert bad.is_error
