"""Transport domain service converting TDX feeds into structured NTHU responses."""

import re
from collections.abc import Callable
from datetime import datetime, timedelta
from math import ceil
from typing import Any

import httpx

from data_api.core.exceptions import FeatureDisabledException
from data_api.core.settings import settings
from data_api.domain.transport.catalog import (
    ALL_CITY_TDX_STOP_NAMES,
    CITY_STOP_MAP,
    CITY_STOPS,
    TZ,
    YOUBIKE_STOP_MAP,
    YOUBIKE_STOPS,
    CityStopDef,
    city_route_url,
)
from data_api.domain.transport.tdx import TdxClient
from data_api.models.transport import (
    BusArrivalStatus,
    CityBusArrival,
    CityBusStop,
    CityBusStopArrivals,
    CoachDirectionArrivals,
    CoachRoute,
    CoachStopArrival,
    YouBikeServiceStatus,
    YouBikeStation,
    YouBikeStationStatus,
)

FRESHNESS = timedelta(minutes=5)
ONE_DAY_SECONDS = 86400.0
STATUS_MAP = {
    2: BusArrivalStatus.no_stop,
    3: BusArrivalStatus.last_bus_passed,
    4: BusArrivalStatus.no_service,
}


def _clean_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = re.sub(r"\s+", " ", value).strip()
    return cleaned or None


def _parse_source_timestamp(row: dict[str, Any]) -> datetime | None:
    raw = row.get("SrcUpdateTime") or row.get("UpdateTime")
    if not isinstance(raw, str):
        return None
    try:
        stamp = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if stamp.tzinfo is None:
        return None
    return stamp.astimezone(TZ)


def _is_fresh(stamp: datetime | None, now: datetime) -> bool:
    if stamp is None:
        return False
    return -timedelta(minutes=1) <= (now - stamp) <= FRESHNESS


def _parse_next_bus_time(row: dict[str, Any], now: datetime) -> datetime | None:
    raw = row.get("NextBusTime")
    if not isinstance(raw, str):
        return None
    try:
        stamp = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if stamp.tzinfo is None or stamp < now:
        return None
    return stamp.astimezone(TZ)


def _evaluate_arrival(row: dict[str, Any], now: datetime) -> dict[str, Any]:
    stamp = _parse_source_timestamp(row)
    fresh = _is_fresh(stamp, now)
    stop_status = row.get("StopStatus")
    seconds = row.get("EstimateTime")

    status = BusArrivalStatus.unavailable
    estimate_seconds: int | None = None
    estimate_minutes: int | None = None
    next_bus_time: datetime | None = None
    sort_key = float("inf")
    result_stamp: datetime | None = None
    has_known_status = False

    if fresh and stop_status == 0 and type(seconds) is int and seconds >= 0:
        assert stamp is not None
        remaining = seconds - max(0.0, (now - stamp).total_seconds())
        if remaining >= -30:
            status = BusArrivalStatus.normal
            estimate_seconds = max(0, int(remaining))
            estimate_minutes = 0 if estimate_seconds == 0 else ceil(estimate_seconds / 60)
            sort_key = max(0.0, remaining)
            result_stamp = stamp
    elif fresh and stop_status == 1:
        status = BusArrivalStatus.not_departed
        has_known_status = True
        result_stamp = stamp
        departure = _parse_next_bus_time(row, now)
        if departure is not None:
            next_bus_time = departure
            sort_key = ONE_DAY_SECONDS + (departure - now).total_seconds()
    elif fresh and stop_status in STATUS_MAP:
        status = STATUS_MAP[stop_status]
        has_known_status = True
        result_stamp = stamp

    return {
        "status": status,
        "estimate_seconds": estimate_seconds,
        "estimate_minutes": estimate_minutes,
        "next_bus_time": next_bus_time,
        "source_updated_at": stamp,
        "is_fresh": fresh,
        "result_stamp": result_stamp,
        "has_known_status": has_known_status,
        "sort_key": sort_key,
    }


def _best_entry(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return min(
        entries,
        key=lambda item: (
            item["sort_key"],
            not item["has_known_status"],
            not item["is_fresh"],
        ),
    )


class TransportService:
    """Service layer for TDX off-campus city buses, coaches, and YouBike."""

    def __init__(
        self,
        tdx: TdxClient | None = None,
        *,
        enabled: bool | None = None,
        now_fn: Callable[[], datetime] = lambda: datetime.now(TZ),
    ):
        self.tdx = tdx or TdxClient()
        self._enabled = enabled
        self._now = now_fn

    @property
    def enabled(self) -> bool:
        return settings.tdx_enabled if self._enabled is None else self._enabled

    @property
    def has_credentials(self) -> bool:
        return self.tdx.has_credentials

    @property
    def client(self) -> httpx.AsyncClient | None:
        return self.tdx.client

    @client.setter
    def client(self, value: httpx.AsyncClient | None) -> None:
        self.tdx.client = value

    def reset(self) -> None:
        self.tdx.reset()

    def city_bus_fetched_at(self) -> datetime | None:
        """Return the shared city-bus cache capture time."""
        return self.tdx.operation_fetched_at("city_eta")

    def coach_fetched_at(self) -> datetime | None:
        """Return the coach bulk ETA cache capture time."""
        return self.tdx.operation_fetched_at("coach_eta")

    def youbike_fetched_at(self) -> datetime | None:
        """Return the shared YouBike availability cache capture time."""
        return self.tdx.operation_fetched_at("bike_availability")

    def _require_enabled(self) -> None:
        if not self.enabled:
            raise FeatureDisabledException("TDX transport service is disabled")
        if not self.has_credentials:
            raise FeatureDisabledException("TDX transport service is not configured")

    async def get_city_bus_arrivals(
        self,
        stop: CityBusStop | None = None,
        route: str | None = None,
    ) -> list[CityBusStopArrivals]:
        """Get real-time Hsinchu City Bus arrivals at curated NTHU stops."""
        self._require_enabled()
        now = self._now()
        rows = await self.tdx.get_city_bus_rows(ALL_CITY_TDX_STOP_NAMES)
        selected_stops = (CITY_STOP_MAP[stop],) if stop is not None else CITY_STOPS
        route_filter = _clean_text(route).casefold() if _clean_text(route) else None

        stop_results: list[CityBusStopArrivals] = []
        for stop_def in selected_stops:
            candidates = self._build_city_stop_entries(rows, stop_def, route_filter, now)
            grouped: dict[tuple[Any, Any], list[dict[str, Any]]] = {}
            for entry in candidates:
                grouped.setdefault(entry["group_key"], []).append(entry)
            best = sorted(
                (_best_entry(group) for group in grouped.values()),
                key=lambda item: (item["sort_key"], item["model"].sub_route_name),
            )
            first_seen: dict[str, int] = {}
            for item in best:
                first_seen.setdefault(item["model"].sub_route_name, len(first_seen))
            best.sort(
                key=lambda item: (
                    first_seen[item["model"].sub_route_name],
                    item["sort_key"],
                    item["model"].direction if item["model"].direction is not None else 99,
                )
            )
            valid_stamps = [item["result_stamp"] for item in best if item["result_stamp"]]
            stop_results.append(
                CityBusStopArrivals(
                    stop_id=stop_def.stop_id,
                    stop_name=stop_def.name,
                    stop_name_en=stop_def.name_en,
                    source_updated_at=min(valid_stamps) if valid_stamps else None,
                    arrivals=[item["model"] for item in best],
                )
            )

        return stop_results

    def _build_city_stop_entries(
        self,
        rows: list[dict[str, Any]],
        stop_def: CityStopDef,
        route_filter: str | None,
        now: datetime,
    ) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for row in rows:
            stop_dict = row.get("StopName") or {}
            raw_stop_zh = stop_dict.get("Zh_tw") if isinstance(stop_dict, dict) else None
            if raw_stop_zh not in stop_def.tdx_names:
                continue

            route_obj = row.get("RouteName") or {}
            sub_obj = row.get("SubRouteName") or route_obj
            route_name = _clean_text(route_obj.get("Zh_tw")) or _clean_text(sub_obj.get("Zh_tw"))
            if not route_name:
                route_name = "—"
            sub_route_name = _clean_text(sub_obj.get("Zh_tw")) or route_name
            route_name_en = _clean_text(route_obj.get("En"))
            sub_route_name_en = _clean_text(sub_obj.get("En")) or route_name_en

            if route_filter and route_filter not in {
                route_name.casefold(),
                sub_route_name.casefold(),
            }:
                continue

            direction = row.get("Direction")
            dest_obj = row.get("DestinationStopName") or {}
            headsign_obj = row.get("_headsign") or {}
            evaluated = _evaluate_arrival(row, now)
            is_last = row.get("IsLastBus") if isinstance(row.get("IsLastBus"), bool) else None

            model = CityBusArrival(
                route_uid=_clean_text(row.get("RouteUID")),
                sub_route_uid=_clean_text(row.get("SubRouteUID")),
                route_name=route_name,
                route_name_en=route_name_en,
                sub_route_name=sub_route_name,
                sub_route_name_en=sub_route_name_en,
                direction=direction if type(direction) is int else None,
                destination=_clean_text(
                    dest_obj.get("Zh_tw") if isinstance(dest_obj, dict) else None
                ),
                destination_en=_clean_text(
                    dest_obj.get("En") if isinstance(dest_obj, dict) else None
                ),
                headsign=_clean_text(
                    headsign_obj.get("Zh_tw") if isinstance(headsign_obj, dict) else None
                ),
                headsign_en=_clean_text(
                    headsign_obj.get("En") if isinstance(headsign_obj, dict) else None
                ),
                stop_name=_clean_text(raw_stop_zh) or stop_def.name,
                stop_name_en=_clean_text(stop_dict.get("En")) or stop_def.name_en,
                status=evaluated["status"],
                estimate_seconds=evaluated["estimate_seconds"],
                estimate_minutes=evaluated["estimate_minutes"],
                next_bus_time=evaluated["next_bus_time"],
                is_last_bus=is_last,
                tracking_url=city_route_url(sub_route_name, route_name, direction),
                source_updated_at=evaluated["source_updated_at"],
                is_fresh=evaluated["is_fresh"],
            )
            entries.append(
                {
                    "group_key": (
                        model.sub_route_uid or model.sub_route_name,
                        model.direction,
                    ),
                    "model": model,
                    "sort_key": evaluated["sort_key"],
                    "has_known_status": evaluated["has_known_status"],
                    "is_fresh": evaluated["is_fresh"],
                    "result_stamp": evaluated["result_stamp"],
                }
            )
        return entries

    async def get_coach_arrivals(
        self,
        route: CoachRoute | None = None,
        direction: int | None = None,
        stop: str | None = None,
    ) -> list[CoachDirectionArrivals]:
        """Get real-time InterCity coach mainline arrivals in route stop order."""
        self._require_enabled()
        now = self._now()
        selected_routes = (route,) if route is not None else tuple(CoachRoute)
        rows_by_route, routes_by_code = await self.tdx.get_coach_rows_batch(
            tuple(item.value for item in selected_routes)
        )
        results: list[CoachDirectionArrivals] = []
        for selected_route in selected_routes:
            results.extend(
                self._build_coach_route_arrivals(
                    selected_route,
                    rows_by_route.get(selected_route.value, []),
                    routes_by_code.get(selected_route.value, {}),
                    direction=direction,
                    stop=stop,
                    now=now,
                )
            )
        return results

    def _build_coach_route_arrivals(
        self,
        route: CoachRoute,
        rows: list[dict[str, Any]],
        route_meta: dict[tuple[Any, Any, Any], dict[str, Any]],
        *,
        direction: int | None,
        stop: str | None,
        now: datetime,
    ) -> list[CoachDirectionArrivals]:
        """Build all direction results for one prefetched InterCity coach route."""
        stop_filter = _clean_text(stop).casefold() if _clean_text(stop) else None

        meta_by_dir: dict[int, dict[str, Any]] = {}
        for (_, _, dir_id), meta in route_meta.items():
            if type(dir_id) is int and dir_id not in meta_by_dir:
                meta_by_dir[dir_id] = meta

        rows_by_dir: dict[int, list[dict[str, Any]]] = {}
        for row in rows:
            dir_id = row.get("Direction")
            if type(dir_id) is int:
                rows_by_dir.setdefault(dir_id, []).append(row)

        available_dirs = sorted(set(meta_by_dir) | set(rows_by_dir))
        if direction is not None:
            available_dirs = [d for d in available_dirs if d == direction]

        direction_results: list[CoachDirectionArrivals] = []
        for dir_id in available_dirs:
            dir_rows = rows_by_dir.get(dir_id, [])
            meta = meta_by_dir.get(dir_id, {})
            stations: dict[Any, dict[str, Any]] = {}

            for index, row in enumerate(dir_rows):
                stop_obj = row.get("StopName") or {}
                zh_name = _clean_text(stop_obj.get("Zh_tw") if isinstance(stop_obj, dict) else None)
                if not zh_name:
                    continue
                en_name = _clean_text(stop_obj.get("En") if isinstance(stop_obj, dict) else None)
                seq = row.get("StopSequence")
                stop_seq = seq if type(seq) is int else None
                station_key = _clean_text(row.get("StopUID")) or (stop_seq, zh_name)

                evaluated = _evaluate_arrival(row, now)
                is_last = row.get("IsLastBus") if isinstance(row.get("IsLastBus"), bool) else None
                model = CoachStopArrival(
                    stop_uid=_clean_text(row.get("StopUID")),
                    stop_sequence=stop_seq,
                    stop_name=zh_name,
                    stop_name_en=en_name,
                    status=evaluated["status"],
                    estimate_seconds=evaluated["estimate_seconds"],
                    estimate_minutes=evaluated["estimate_minutes"],
                    next_bus_time=evaluated["next_bus_time"],
                    is_last_bus=is_last,
                    source_updated_at=evaluated["source_updated_at"],
                    is_fresh=evaluated["is_fresh"],
                )
                bucket = stations.setdefault(
                    station_key,
                    {
                        "order": stop_seq if stop_seq is not None else 10000 + index,
                        "entries": [],
                    },
                )
                bucket["entries"].append(
                    {
                        "model": model,
                        "sort_key": evaluated["sort_key"],
                        "has_known_status": evaluated["has_known_status"],
                        "is_fresh": evaluated["is_fresh"],
                        "result_stamp": evaluated["result_stamp"],
                    }
                )

            ordered_entries = [
                _best_entry(bucket["entries"])
                for bucket in sorted(stations.values(), key=lambda item: item["order"])
            ]
            if stop_filter:
                ordered_entries = [
                    item
                    for item in ordered_entries
                    if stop_filter in item["model"].stop_name.casefold()
                    or (
                        item["model"].stop_name_en is not None
                        and stop_filter in item["model"].stop_name_en.casefold()
                    )
                ]

            valid_stamps = [
                item["result_stamp"] for item in ordered_entries if item["result_stamp"]
            ]
            route_name_obj = meta.get("route_name") or {}
            dest_obj = meta.get("destination") or {}
            headsign_obj = meta.get("headsign") or {}

            direction_results.append(
                CoachDirectionArrivals(
                    route_id=route.value,
                    route_name=_clean_text(route_name_obj.get("Zh_tw")) or route.value,
                    route_name_en=_clean_text(route_name_obj.get("En")) or route.value,
                    direction=dir_id,
                    destination=_clean_text(dest_obj.get("Zh_tw")),
                    destination_en=_clean_text(dest_obj.get("En")),
                    headsign=_clean_text(headsign_obj.get("Zh_tw")),
                    headsign_en=_clean_text(headsign_obj.get("En")),
                    source_updated_at=min(valid_stamps) if valid_stamps else None,
                    stops=[item["model"] for item in ordered_entries],
                )
            )

        return direction_results

    async def get_youbike_stations(
        self,
        station: YouBikeStation | None = None,
    ) -> list[YouBikeStationStatus]:
        """Get real-time YouBike 2.0 / 2.0E availability at curated NTHU stations."""
        self._require_enabled()
        now = self._now()
        stations_raw, availability_raw = await self.tdx.get_youbike_feeds()

        station_by_name: dict[str, dict[str, Any]] = {}
        for row in stations_raw:
            name_obj = row.get("StationName") or {}
            zh_raw = name_obj.get("Zh_tw") if isinstance(name_obj, dict) else None
            if isinstance(zh_raw, str):
                station_by_name[zh_raw.removeprefix("YouBike2.0_").strip()] = row

        avail_by_uid = {
            row["StationUID"]: row
            for row in availability_raw
            if isinstance(row.get("StationUID"), str)
        }

        selected = (YOUBIKE_STOP_MAP[station],) if station is not None else YOUBIKE_STOPS
        items: list[YouBikeStationStatus] = []

        for stop_def in selected:
            st_row = station_by_name.get(stop_def.tdx_name, {})
            uid = _clean_text(st_row.get("StationUID"))
            av_row = avail_by_uid.get(uid, {}) if uid else {}

            name_obj = st_row.get("StationName") or {}
            raw_en = _clean_text(name_obj.get("En") if isinstance(name_obj, dict) else None)
            clean_en = raw_en.removeprefix("YouBike2.0_").strip() if raw_en else stop_def.name_en
            addr_obj = st_row.get("StationAddress") or {}
            pos = st_row.get("StationPosition") or {}
            lat = pos.get("PositionLat") if isinstance(pos, dict) else None
            lon = pos.get("PositionLon") if isinstance(pos, dict) else None
            capacity = st_row.get("BikesCapacity")

            stamp = _parse_source_timestamp(av_row)
            fresh = _is_fresh(stamp, now)
            raw_service_status = av_row.get("ServiceStatus")
            service_status = raw_service_status if type(raw_service_status) is int else None

            status = YouBikeServiceStatus.unavailable
            rent_bikes: int | None = None
            return_bikes: int | None = None
            general_bikes: int | None = None
            electric_bikes: int | None = None

            if av_row and not fresh and (av_row.get("UpdateTime") or av_row.get("SrcUpdateTime")):
                status = YouBikeServiceStatus.stale
            elif fresh and service_status in {0, 2}:
                status = YouBikeServiceStatus.offline
            elif fresh and service_status == 1:
                raw_rent = av_row.get("AvailableRentBikes")
                raw_ret = av_row.get("AvailableReturnBikes")
                if (
                    type(raw_rent) is int
                    and raw_rent >= 0
                    and type(raw_ret) is int
                    and raw_ret >= 0
                ):
                    status = YouBikeServiceStatus.live
                    rent_bikes = raw_rent
                    return_bikes = raw_ret
                    detail = av_row.get("AvailableRentBikesDetail")
                    if isinstance(detail, dict):
                        gen = detail.get("GeneralBikes")
                        elec = detail.get("ElectricBikes")
                        if type(gen) is int and gen >= 0:
                            general_bikes = gen
                        if type(elec) is int and elec >= 0:
                            electric_bikes = elec

            items.append(
                YouBikeStationStatus(
                    station_id=stop_def.station_id,
                    station_uid=uid,
                    name=stop_def.name,
                    short_name=stop_def.short_name,
                    name_en=clean_en or stop_def.name_en,
                    address=_clean_text(
                        addr_obj.get("Zh_tw") if isinstance(addr_obj, dict) else None
                    ),
                    address_en=_clean_text(
                        addr_obj.get("En") if isinstance(addr_obj, dict) else None
                    ),
                    latitude=float(lat) if isinstance(lat, (int, float)) else None,
                    longitude=float(lon) if isinstance(lon, (int, float)) else None,
                    capacity=capacity if type(capacity) is int else None,
                    status=status,
                    service_status=service_status,
                    available_rent_bikes=rent_bikes,
                    available_return_bikes=return_bikes,
                    general_bikes=general_bikes,
                    electric_bikes=electric_bikes,
                    source_updated_at=stamp,
                    is_fresh=fresh,
                )
            )

        return items


transport_service = TransportService()
