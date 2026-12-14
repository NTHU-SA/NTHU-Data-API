"""TDX OAuth2 and v2 API client with 60-second monotonic raw-row caching."""

import asyncio
import json
import logging
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
from time import monotonic
from typing import Any, Literal

import httpx

from data_api.core.exceptions import (
    FeatureDisabledException,
    UpstreamException,
    UpstreamResponseException,
    UpstreamTimeoutException,
)
from data_api.core.settings import settings
from data_api.core.upstream import live_client

logger = logging.getLogger(__name__)

HOST = "https://tdx.transportdata.tw"
TOKEN_URL = f"{HOST}/auth/realms/TDXConnect/protocol/openid-connect/token"
API_URL = f"{HOST}/api/basic/v2"
CITY = "Hsinchu"
FETCH_TIMEOUT_SECONDS = 5.0
HTTP_TIMEOUT_SECONDS = 3.0
TOKEN_REFRESH_MARGIN_SECONDS = 30
DATA_CACHE_MAXSIZE = 128
REQUEST_INTERVAL_SECONDS = 13.0
NESTED_OBJECT_FIELDS = {
    "AvailableRentBikesDetail",
    "DestinationStopName",
    "RouteName",
    "StationAddress",
    "StationName",
    "StationPosition",
    "StopName",
    "SubRouteName",
}
NESTED_LIST_FIELDS = {"Stops", "SubRoutes"}
LOCALIZED_TEXT_FIELDS = {"En", "Zh_tw"}


def _route_key(row: dict[str, Any]) -> tuple[Any, Any, Any]:
    return row.get("RouteUID"), row.get("SubRouteUID"), row.get("Direction")


def _stop_name(row: dict[str, Any]) -> str | None:
    stop = row.get("StopName")
    if isinstance(stop, dict):
        return stop.get("Zh_tw")
    return None


def _stop_key(row: dict[str, Any]) -> tuple[tuple[Any, Any, Any], str | None]:
    return _route_key(row), _stop_name(row)


def _validate_tdx_row(row: Any) -> None:
    if not isinstance(row, dict):
        raise UpstreamResponseException("Invalid TDX response payload")

    for field in NESTED_OBJECT_FIELDS & row.keys():
        value = row[field]
        if value is not None and not isinstance(value, dict):
            raise UpstreamResponseException("Invalid TDX response payload")
        if isinstance(value, dict):
            _validate_tdx_row(value)

    for field in NESTED_LIST_FIELDS & row.keys():
        value = row[field]
        if value is not None:
            if not isinstance(value, list):
                raise UpstreamResponseException("Invalid TDX response payload")
            for item in value:
                _validate_tdx_row(item)

    for field in LOCALIZED_TEXT_FIELDS & row.keys():
        value = row[field]
        if value is not None and not isinstance(value, str):
            raise UpstreamResponseException("Invalid TDX response payload")


class _MonotonicTTLCache:
    """Bounded TTL cache keyed by immutable tuples using an injectable clock."""

    def __init__(
        self,
        *,
        maxsize: int = DATA_CACHE_MAXSIZE,
        ttl_fn: Callable[[], float],
        clock: Callable[[], float] = monotonic,
        timestamp_fn: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self._maxsize = maxsize
        self._ttl_fn = ttl_fn
        self._clock = clock
        self._timestamp_fn = timestamp_fn
        self._entries: OrderedDict[Any, tuple[float, datetime, Any]] = OrderedDict()

    def get(self, key: Any) -> Any | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        expires_at, _, value = entry
        if self._clock() >= expires_at:
            del self._entries[key]
            return None
        self._entries.move_to_end(key)
        return value

    def set(self, key: Any, value: Any) -> datetime:
        now = self._clock()
        fetched_at = self._timestamp_fn()
        expired = [k for k, (exp, _, _) in self._entries.items() if now >= exp]
        for k in expired:
            del self._entries[k]
        if key in self._entries:
            del self._entries[key]
        while len(self._entries) >= self._maxsize:
            self._entries.popitem(last=False)
        self._entries[key] = (now + self._ttl_fn(), fetched_at, value)
        return fetched_at

    def fetched_at(self, key: Any) -> datetime | None:
        """Return the cache insertion timestamp when the entry is still usable."""
        entry = self._entries.get(key)
        if entry is None or self._clock() >= entry[0]:
            return None
        return entry[1]

    def clear(self) -> None:
        self._entries.clear()


class TdxClient:
    """Async TDX v2 client with shared token, TTL cache, and single-flight coalescing."""

    def __init__(
        self,
        *,
        client: httpx.AsyncClient | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        cache_ttl: float | None = None,
        clock: Callable[[], float] = monotonic,
        timestamp_fn: Callable[[], datetime] = lambda: datetime.now(UTC),
        request_interval: float = REQUEST_INTERVAL_SECONDS,
    ):
        self.client = client
        self._client_id = client_id
        self._client_secret = client_secret
        self._cache_ttl = cache_ttl
        self._clock = clock
        self._timestamp_fn = timestamp_fn
        self._request_interval = request_interval
        self._token_entry: tuple[str, float] | None = None
        self._token_lock = asyncio.Lock()
        self._data = _MonotonicTTLCache(
            maxsize=DATA_CACHE_MAXSIZE,
            ttl_fn=self._get_cache_ttl,
            clock=clock,
            timestamp_fn=timestamp_fn,
        )
        self._pending: dict[tuple[Any, ...], asyncio.Task[list[dict[str, Any]]]] = {}
        self._operation_fetched_at: dict[str, datetime] = {}
        self._request_lock = asyncio.Lock()
        self._last_request_at: float | None = None

    def _get_client_id(self) -> str:
        raw = (
            self._client_id
            if self._client_id is not None
            else settings.tdx_client_id.get_secret_value()
        )
        return raw.strip()

    def _get_client_secret(self) -> str:
        raw = (
            self._client_secret
            if self._client_secret is not None
            else settings.tdx_client_secret.get_secret_value()
        )
        return raw.strip()

    def _get_cache_ttl(self) -> float:
        return float(self._cache_ttl if self._cache_ttl is not None else settings.tdx_cache_ttl)

    @property
    def has_credentials(self) -> bool:
        return bool(self._get_client_id() and self._get_client_secret())

    def reset(self) -> None:
        """Clear cached tokens, responses, and in-flight task tracking."""
        self._token_entry = None
        self._data.clear()
        self._operation_fetched_at.clear()
        self._last_request_at = None
        for task in self._pending.values():
            task.cancel()
        self._pending.clear()

    async def _token(self, http: httpx.AsyncClient) -> str:
        async with self._token_lock:
            if self._token_entry is not None and self._clock() < self._token_entry[1]:
                return self._token_entry[0]
            client_id = self._get_client_id()
            client_secret = self._get_client_secret()
            if not client_id or not client_secret:
                raise FeatureDisabledException("TDX transport service is not configured")
            response = await http.post(
                TOKEN_URL,
                data={
                    "grant_type": "client_credentials",
                    "client_id": client_id,
                    "client_secret": client_secret,
                },
                timeout=HTTP_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise UpstreamResponseException("Invalid TDX token response")
            token = data.get("access_token")
            ttl = data.get("expires_in")
            if not isinstance(token, str) or not token or type(ttl) is not int or ttl <= 0:
                raise UpstreamResponseException("Invalid TDX token response")
            expires_at = self._clock() + max(0, ttl - TOKEN_REFRESH_MARGIN_SECONDS)
            self._token_entry = (token, expires_at)
            return token

    async def _get(
        self,
        operation: str,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        key = (path, tuple(sorted((params or {}).items())))
        cached = self._data.get(key)
        if cached is not None:
            self._remember_fetched_at(operation, key)
            return cached

        def completed(done_task: asyncio.Task[list[dict[str, Any]]]) -> None:
            if self._pending.get(key) is not done_task:
                return
            self._pending.pop(key, None)
            if not done_task.cancelled() and done_task.exception() is None:
                fetched_at = self._data.set(key, done_task.result())
                self._operation_fetched_at[operation] = fetched_at

        task = self._pending.get(key)
        if task is None:
            task = asyncio.create_task(self._fetch(operation, path, params))
            self._pending[key] = task
            task.add_done_callback(completed)
        result = await asyncio.shield(task)
        if self._data.fetched_at(key) is None:
            self._operation_fetched_at[operation] = self._data.set(key, result)
        else:
            self._remember_fetched_at(operation, key)
        return result

    def _remember_fetched_at(self, operation: str, key: tuple[Any, ...]) -> None:
        fetched_at = self._data.fetched_at(key)
        if fetched_at is not None:
            self._operation_fetched_at[operation] = fetched_at

    def operation_fetched_at(self, *operations: str) -> datetime | None:
        """Return the oldest active capture time for the requested live feeds."""
        timestamps = [
            self._operation_fetched_at[operation]
            for operation in operations
            if operation in self._operation_fetched_at
        ]
        return min(timestamps) if timestamps else None

    async def _wait_for_request_slot(self) -> None:
        """Pace TDX data calls without retrying rate-limited requests."""
        async with self._request_lock:
            if self._last_request_at is not None:
                delay = self._request_interval - (self._clock() - self._last_request_at)
                if delay > 0:
                    await asyncio.sleep(delay)
            self._last_request_at = self._clock()

    async def _fetch(
        self,
        operation: str,
        path: str,
        params: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        started = self._clock()
        status: int | None = None
        try:
            async with live_client(self.client) as http:
                token = await self._token(http)
                await self._wait_for_request_slot()
                async with asyncio.timeout(FETCH_TIMEOUT_SECONDS):
                    response = await http.get(
                        f"{API_URL}/{path}",
                        params={"$format": "JSON", **(params or {})},
                        headers={"Authorization": f"Bearer {token}"},
                        timeout=HTTP_TIMEOUT_SECONDS,
                    )
                    status = response.status_code
                    if (
                        status == 401
                        and self._token_entry is not None
                        and self._token_entry[0] == token
                    ):
                        self._token_entry = None
                    response.raise_for_status()
                    rows = response.json()
                    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                        raise UpstreamResponseException("Invalid TDX response payload")
                    for row in rows:
                        _validate_tdx_row(row)
        except FeatureDisabledException:
            raise
        except (TimeoutError, httpx.TimeoutException) as error:
            logger.warning(
                "TDX operation=%s status=%s error=%s duration_ms=%.0f",
                operation,
                status,
                type(error).__name__,
                (self._clock() - started) * 1000,
            )
            raise UpstreamTimeoutException("Live upstream request timed out") from error
        except UpstreamResponseException as error:
            logger.warning(
                "TDX operation=%s status=%s error=%s duration_ms=%.0f",
                operation,
                status,
                type(error).__name__,
                (self._clock() - started) * 1000,
            )
            raise
        except (json.JSONDecodeError, UnicodeDecodeError, KeyError, ValueError, TypeError) as error:
            logger.warning(
                "TDX operation=%s status=%s error=%s duration_ms=%.0f",
                operation,
                status,
                type(error).__name__,
                (self._clock() - started) * 1000,
            )
            raise UpstreamResponseException("Live upstream response could not be parsed") from error
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            logger.warning(
                "TDX operation=%s status=%s error=%s duration_ms=%.0f",
                operation,
                status,
                type(error).__name__,
                (self._clock() - started) * 1000,
            )
            raise UpstreamException("Live upstream request failed") from error
        except httpx.RequestError as error:
            logger.warning(
                "TDX operation=%s status=%s error=%s duration_ms=%.0f",
                operation,
                status,
                type(error).__name__,
                (self._clock() - started) * 1000,
            )
            raise UpstreamException("Live upstream request failed") from error

        logger.info(
            "TDX operation=%s status=%s duration_ms=%.0f",
            operation,
            status,
            (self._clock() - started) * 1000,
        )
        return rows

    async def _route_metadata(
        self,
        kind: Literal["city", "coach"],
        route_code: str = "",
        route_codes: tuple[str, ...] = (),
    ) -> dict[tuple[Any, Any, Any], dict[str, Any]]:
        path = f"Bus/Route/City/{CITY}" if kind == "city" else f"Bus/Route/InterCity/{route_code}"
        params = None
        if route_codes:
            path = "Bus/Route/InterCity"
            params = {
                "$filter": " or ".join(f"RouteName/Zh_tw eq '{code}'" for code in route_codes)
            }
        try:
            routes = await self._get(f"route_metadata_{kind}", path, params)
        except FeatureDisabledException:
            raise
        except UpstreamException:
            if kind == "city":
                return {}
            raise

        metadata: dict[tuple[Any, Any, Any], dict[str, Any]] = {}
        for route in routes:
            route_name = route.get("RouteName") or {}
            selected_routes = route_codes or ((route_code,) if route_code else ())
            if kind == "coach" and route_name.get("Zh_tw") not in selected_routes:
                continue
            for sub in route.get("SubRoutes") or []:
                key = route.get("RouteUID"), sub.get("SubRouteUID"), sub.get("Direction")
                if None in key:
                    continue
                sub_name = sub.get("SubRouteName") or {}
                if kind == "coach" and sub_name.get("Zh_tw") not in selected_routes:
                    continue
                destination = {
                    "Zh_tw": sub.get("DestinationStopNameZh"),
                    "En": sub.get("DestinationStopNameEn"),
                }
                if (
                    not destination["Zh_tw"]
                    and not destination["En"]
                    and sub_name == route_name
                    and key[2] in (0, 1)
                ):
                    prefix = "Destination" if key[2] == 0 else "Departure"
                    destination = {
                        "Zh_tw": route.get(f"{prefix}StopNameZh"),
                        "En": route.get(f"{prefix}StopNameEn"),
                    }
                metadata[key] = {
                    "route_name": route_name,
                    "sub_route_name": sub_name or route_name,
                    "destination": {k: v for k, v in destination.items() if v},
                    "headsign": {
                        k: v
                        for k, v in (
                            ("Zh_tw", sub.get("Headsign")),
                            ("En", sub.get("HeadsignEn")),
                        )
                        if v
                    },
                }
        return metadata

    async def _stops_of_route(
        self, path: str, route_codes: tuple[str, ...] = ()
    ) -> list[dict[str, Any]]:
        params = None
        if route_codes:
            params = {
                "$filter": " or ".join(f"RouteName/Zh_tw eq '{code}'" for code in route_codes)
            }
        routes = await self._get("route_stops", f"Bus/StopOfRoute/{path}", params)
        stops: list[dict[str, Any]] = []
        for route in routes:
            for sub in route.get("SubRoutes") or [route]:
                key = route.get("RouteUID"), sub.get("SubRouteUID"), sub.get("Direction")
                if None in key:
                    continue
                for stop in sub.get("Stops") or []:
                    stops.append(
                        stop
                        | {
                            "RouteUID": key[0],
                            "SubRouteUID": key[1],
                            "Direction": key[2],
                        }
                    )
        return stops

    async def get_city_bus_rows(self, stops: tuple[str, ...]) -> list[dict[str, Any]]:
        """Fetch city bus ETA rows enriched with route metadata."""
        filter_ = " or ".join(f"StopName/Zh_tw eq '{stop}'" for stop in stops)
        eta = await self._get(
            "city_eta",
            f"Bus/EstimatedTimeOfArrival/City/{CITY}",
            {"$filter": filter_} if stops else None,
        )
        routes = await self._route_metadata("city")
        result: list[dict[str, Any]] = []
        for row in eta:
            if stops and _stop_name(row) not in stops:
                continue
            meta = routes.get(_route_key(row), {})
            arrival = dict(row)
            if not arrival.get("DestinationStopName") and meta.get("destination"):
                arrival["DestinationStopName"] = meta["destination"]
            if meta.get("headsign"):
                arrival["_headsign"] = meta["headsign"]
            result.append(arrival)
        return result

    async def get_coach_rows(
        self, route_code: str
    ) -> tuple[list[dict[str, Any]], dict[tuple[Any, Any, Any], dict[str, Any]]]:
        """Fetch mainline coach ETA rows merged with full StopOfRoute stop order."""
        rows_by_route, routes_by_code = await self.get_coach_rows_batch((route_code,))
        return rows_by_route.get(route_code, []), routes_by_code.get(route_code, {})

    async def get_coach_rows_batch(
        self, route_codes: tuple[str, ...]
    ) -> tuple[
        dict[str, list[dict[str, Any]]],
        dict[str, dict[tuple[Any, Any, Any], dict[str, Any]]],
    ]:
        """Fetch all requested coach routes in three shared bulk requests."""
        filter_ = " or ".join(f"RouteName/Zh_tw eq '{code}'" for code in route_codes)
        eta = await self._get(
            "coach_eta",
            "Bus/EstimatedTimeOfArrival/InterCity",
            {"$filter": filter_},
        )
        all_routes = await self._route_metadata("coach", route_codes=route_codes)
        stop_list = await self._stops_of_route("InterCity", route_codes)
        rows_by_route: dict[str, list[dict[str, Any]]] = {code: [] for code in route_codes}
        routes_by_code: dict[str, dict[tuple[Any, Any, Any], dict[str, Any]]] = {}

        for route_code in route_codes:
            routes = {
                key: meta
                for key, meta in all_routes.items()
                if meta["route_name"].get("Zh_tw") == route_code
            }
            routes_by_code[route_code] = routes
            route_stops = [stop for stop in stop_list if _route_key(stop) in routes]
            stop_metadata = {_stop_key(stop): stop for stop in route_stops}
            result = rows_by_route[route_code]
            for row in eta:
                key = _route_key(row)
                if key not in routes:
                    continue
                meta = stop_metadata.get(_stop_key(row), {})
                arrival = meta | row
                if meta:
                    arrival["StopName"] = (meta.get("StopName") or {}) | (row.get("StopName") or {})
                meta_entry = routes[key]
                arrival["DestinationStopName"] = row.get("DestinationStopName") or meta_entry.get(
                    "destination", {}
                )
                arrival["_headsign"] = meta_entry.get("headsign", {})
                arrival["RouteName"] = row.get("RouteName") or meta_entry.get("route_name", {})
                arrival["SubRouteName"] = row.get("SubRouteName") or meta_entry.get(
                    "sub_route_name", {}
                )
                result.append(arrival)

            live_stops = {_stop_key(row) for row in result}
            for stop in route_stops:
                if _stop_key(stop) in live_stops:
                    continue
                meta_entry = routes[_route_key(stop)]
                result.append(
                    stop
                    | {
                        "RouteName": meta_entry.get("route_name", {}),
                        "SubRouteName": meta_entry.get("sub_route_name", {}),
                        "DestinationStopName": meta_entry.get("destination", {}),
                        "_headsign": meta_entry.get("headsign", {}),
                    }
                )
        return rows_by_route, routes_by_code

    async def get_youbike_feeds(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Fetch Hsinchu YouBike station definitions and live availability."""
        stations = await self._get("bike_stations", f"Bike/Station/City/{CITY}")
        counts = await self._get("bike_availability", f"Bike/Availability/City/{CITY}")
        return stations, counts
