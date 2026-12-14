"""TDX OAuth2 client and shared, quota-limited transport feeds."""

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from time import monotonic

import httpx

from data_api.core.exceptions import (
    FeatureDisabledException,
    UpstreamBusyException,
    UpstreamException,
    UpstreamResponseException,
    UpstreamTimeoutException,
)
from data_api.core.settings import settings
from data_api.core.upstream import live_client
from data_api.domain.transport.catalog import ALL_CITY_TDX_STOP_NAMES
from data_api.domain.transport.rows import (
    RouteMetadata,
    Row,
    city_arrivals,
    coach_arrivals,
    validate_row,
)
from data_api.models.transport import CoachRoute

logger = logging.getLogger(__name__)

HOST = "https://tdx.transportdata.tw"
TOKEN_URL = f"{HOST}/auth/realms/TDXConnect/protocol/openid-connect/token"
API_URL = f"{HOST}/api/basic/v2"
FETCH_TIMEOUT_SECONDS = 5.0
HTTP_TIMEOUT_SECONDS = 3.0
TOKEN_REFRESH_MARGIN_SECONDS = 30
DIRECTORY_TTL_SECONDS = 3600
REQUEST_LIMIT = 5
WINDOW_SECONDS = 60

CITY_FILTER = " or ".join(f"StopName/Zh_tw eq '{name}'" for name in ALL_CITY_TDX_STOP_NAMES)
COACH_FILTER = " or ".join(f"RouteName/Zh_tw eq '{route.value}'" for route in CoachRoute)


class Feed(Enum):
    """Only these seven bulk queries can populate the cache."""

    CITY_ETA = ("Bus/EstimatedTimeOfArrival/City/Hsinchu", CITY_FILTER)
    CITY_ROUTES = ("Bus/Route/City/Hsinchu", None, True)
    COACH_ETA = ("Bus/EstimatedTimeOfArrival/InterCity", COACH_FILTER)
    COACH_ROUTES = ("Bus/Route/InterCity", COACH_FILTER, True)
    COACH_STOPS = ("Bus/StopOfRoute/InterCity", COACH_FILTER, True)
    BIKE_STATIONS = ("Bike/Station/City/Hsinchu", None, True)
    BIKE_AVAILABILITY = ("Bike/Availability/City/Hsinchu",)

    def __init__(self, path: str, filter_: str | None = None, directory: bool = False):
        self.path = path
        self.filter = filter_
        self.directory = directory


@dataclass(frozen=True)
class _CachedFeed:
    rows: list[Row]
    fetched_at: datetime
    expires_at: float


class TdxClient:
    """One runtime shares its token, quota and feed cache across REST and MCP."""

    def __init__(
        self,
        *,
        client: httpx.AsyncClient | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        cache_ttl: float | None = None,
        clock: Callable[[], float] = monotonic,
        timestamp_fn: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self.client = client
        self._client_id = client_id
        self._client_secret = client_secret
        self._cache_ttl = cache_ttl
        self._clock = clock
        self._timestamp_fn = timestamp_fn
        self._token_entry: tuple[str, float] | None = None
        self._token_lock = asyncio.Lock()
        self._data: dict[Feed, _CachedFeed] = {}
        self._pending: dict[Feed, asyncio.Task[list[Row]]] = {}
        self._requests: deque[float] = deque()
        self._blocked_until: float | None = None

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

    async def _token(self, http: httpx.AsyncClient) -> str:
        async with self._token_lock:
            if self._token_entry is not None and self._clock() < self._token_entry[1]:
                return self._token_entry[0]
            client_id = self._get_client_id()
            client_secret = self._get_client_secret()
            if not client_id or not client_secret:
                raise FeatureDisabledException("TDX transport service is not configured")
            # Another request may have received a 429 while we waited for the token lock.
            self._check_quota()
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

    def reset(self) -> None:
        """Clear runtime state and cancel outstanding requests on shutdown."""
        self._token_entry = None
        self._data.clear()
        self._requests.clear()
        self._blocked_until = None
        for task in self._pending.values():
            task.cancel()
        self._pending.clear()

    def fetched_at(self, feed: Feed) -> datetime | None:
        entry = self._data.get(feed)
        return entry.fetched_at if entry is not None else None

    async def _get(self, feed: Feed) -> list[Row]:
        cached = self._data.get(feed)
        if cached is not None and self._clock() < cached.expires_at:
            return cached.rows

        def completed(task: asyncio.Task[list[Row]]) -> None:
            if self._pending.get(feed) is not task:
                return
            del self._pending[feed]
            if task.cancelled() or task.exception() is not None:
                return
            ttl = DIRECTORY_TTL_SECONDS if feed.directory else self._get_cache_ttl()
            self._data[feed] = _CachedFeed(task.result(), self._timestamp_fn(), self._clock() + ttl)

        task = self._pending.get(feed)
        if task is None:
            self._check_quota()
            task = asyncio.create_task(self._fetch(feed))
            self._pending[feed] = task
            task.add_done_callback(completed)
        return await asyncio.shield(task)

    def _check_quota(self, *, charge: bool = False) -> None:
        """Reject immediately. Only a data GET consumes a slot, even if it fails."""
        now = self._clock()
        while self._requests and self._requests[0] <= now - WINDOW_SECONDS:
            self._requests.popleft()
        if len(self._requests) >= REQUEST_LIMIT or (
            self._blocked_until is not None and now < self._blocked_until
        ):
            raise UpstreamBusyException
        if charge:
            self._requests.append(now)

    async def _fetch(self, feed: Feed) -> list[Row]:
        params = {"$format": "JSON"}
        if feed.filter:
            params["$filter"] = feed.filter
        started = self._clock()
        status = None
        try:
            async with asyncio.timeout(FETCH_TIMEOUT_SECONDS), live_client(self.client) as http:
                token = await self._token(http)
                # Token acquisition may yield. Recheck and charge atomically before each GET.
                self._check_quota(charge=True)
                response = await http.get(
                    f"{API_URL}/{feed.path}",
                    params=params,
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=HTTP_TIMEOUT_SECONDS,
                )
                status = response.status_code
                if status == 401 and self._token_entry and self._token_entry[0] == token:
                    self._token_entry = None
                response.raise_for_status()
                rows = response.json()
                if not isinstance(rows, list):
                    raise UpstreamResponseException("Invalid TDX response payload")
                for row in rows:
                    validate_row(row)
                return rows
        except (TimeoutError, httpx.TimeoutException) as error:
            raise UpstreamTimeoutException("Live upstream request timed out") from error
        except ValueError as error:
            raise UpstreamResponseException("Live upstream response could not be parsed") from error
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            if status == 429:
                retry = error.response.headers.get("Retry-After", "").strip()
                delay = (
                    int(retry)
                    if retry.isascii() and retry.isdigit() and len(retry) <= 9
                    else WINDOW_SECONDS
                )
                now = self._clock()
                self._blocked_until = max(self._blocked_until or now, now + delay)
                raise UpstreamBusyException from error
            raise UpstreamException("Live upstream request failed") from error
        except httpx.RequestError as error:
            raise UpstreamException("Live upstream request failed") from error
        finally:
            logger.info(
                "TDX feed=%s status=%s duration_ms=%.0f",
                feed.name,
                status,
                (self._clock() - started) * 1000,
            )

    async def get_city_bus_rows(self, stops: tuple[str, ...]) -> list[Row]:
        eta = await self._get(Feed.CITY_ETA)
        try:
            directory = await self._get(Feed.CITY_ROUTES)
        except UpstreamException:
            # Destinations and headsigns are optional when live ETAs are available.
            directory = []
        return city_arrivals(eta, directory, stops)

    async def get_coach_rows(self, route_code: str) -> tuple[list[Row], RouteMetadata]:
        rows, routes = await self.get_coach_rows_batch((route_code,))
        return rows[route_code], routes[route_code]

    async def get_coach_rows_batch(
        self, route_codes: tuple[str, ...]
    ) -> tuple[dict[str, list[Row]], dict[str, RouteMetadata]]:
        # Fill long-lived directories first so a partial cold start survives the quota window.
        directory = await self._get(Feed.COACH_ROUTES)
        stops = await self._get(Feed.COACH_STOPS)
        eta = await self._get(Feed.COACH_ETA)
        return coach_arrivals(eta, directory, stops, route_codes)

    async def get_youbike_feeds(self) -> tuple[list[Row], list[Row]]:
        stations = await self._get(Feed.BIKE_STATIONS)
        counts = await self._get(Feed.BIKE_AVAILABILITY)
        return stations, counts
