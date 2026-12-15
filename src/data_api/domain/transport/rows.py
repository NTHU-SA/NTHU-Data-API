"""Validate and join TDX bus feeds without mutating cached rows."""

from typing import Any

from data_api.core.exceptions import UpstreamResponseException

type Row = dict[str, Any]
type RouteKey = tuple[str | None, str | None, int | None]
type RouteMetadata = dict[RouteKey, Row]


INVALID_PAYLOAD = "Invalid TDX response payload"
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
TEXT_FIELDS = {"En", "Zh_tw", "RouteUID", "SubRouteUID"}


def _route_key(row: Row) -> RouteKey:
    return row.get("RouteUID"), row.get("SubRouteUID"), row.get("Direction")


def _stop_name(row: Row) -> str | None:
    stop = row.get("StopName")
    if isinstance(stop, dict):
        return stop.get("Zh_tw")
    return None


def _stop_key(row: Row) -> tuple[RouteKey, str | None]:
    return _route_key(row), _stop_name(row)


def validate_rows(rows: Any) -> list[Row]:
    """Validate an entire feed or nested stop/subroute list before caching it."""
    if not isinstance(rows, list):
        raise UpstreamResponseException(INVALID_PAYLOAD)
    for row in rows:
        _validate_row(row)
    return rows


def _validate_row(row: Any) -> None:
    if not isinstance(row, dict):
        raise UpstreamResponseException(INVALID_PAYLOAD)

    for field, value in row.items():
        if value is None:
            continue
        if field in NESTED_OBJECT_FIELDS:
            _validate_row(value)
        elif field in NESTED_LIST_FIELDS:
            validate_rows(value)
        elif field in TEXT_FIELDS and not isinstance(value, str):
            raise UpstreamResponseException(INVALID_PAYLOAD)
        elif field in ("Direction", "StopStatus") and type(value) is not int:
            raise UpstreamResponseException(INVALID_PAYLOAD)


def _localized(zh: str | None, en: str | None) -> dict[str, str]:
    return {k: v for k, v in (("Zh_tw", zh), ("En", en)) if v}


def _subroute_metadata(route: Row, sub: Row) -> Row:
    route_name = route.get("RouteName") or {}
    sub_name = sub.get("SubRouteName") or {}
    destination = _localized(sub.get("DestinationStopNameZh"), sub.get("DestinationStopNameEn"))
    direction = sub.get("Direction")
    if not destination and sub_name == route_name and direction in (0, 1):
        prefix = "Destination" if direction == 0 else "Departure"
        destination = _localized(route.get(f"{prefix}StopNameZh"), route.get(f"{prefix}StopNameEn"))
    return {
        "route_name": route_name,
        "sub_route_name": sub_name or route_name,
        "destination": destination,
        "headsign": _localized(sub.get("Headsign"), sub.get("HeadsignEn")),
    }


def _is_mainline(route: Row, sub: Row, route_codes: tuple[str, ...]) -> bool:
    code = (route.get("RouteName") or {}).get("Zh_tw")
    sub_code = (sub.get("SubRouteName") or {}).get("Zh_tw")
    return code in route_codes and sub_code == code


def _route_metadata(routes: list[Row], route_codes: tuple[str, ...] | None = None) -> RouteMetadata:
    metadata: RouteMetadata = {}
    for route in routes:
        for sub in route.get("SubRoutes") or []:
            key = route.get("RouteUID"), sub.get("SubRouteUID"), sub.get("Direction")
            if None in key:
                continue
            if route_codes is not None and not _is_mainline(route, sub, route_codes):
                continue
            metadata[key] = _subroute_metadata(route, sub)
    return metadata


def _stops_of_route(routes: list[Row]) -> list[Row]:
    stops: list[Row] = []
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


def city_arrivals(eta: list[Row], directory: list[Row], stops: tuple[str, ...]) -> list[Row]:
    routes = _route_metadata(directory)
    result: list[Row] = []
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


def _coach_stop(stop: Row, route: Row, live: Row | None = None) -> Row:
    """Use the directory for missing live fields and stops with no ETA."""
    live = live or {}
    arrival = stop | live
    if stop and live:
        arrival["StopName"] = (stop.get("StopName") or {}) | (live.get("StopName") or {})
    arrival["RouteName"] = live.get("RouteName") or route["route_name"]
    arrival["SubRouteName"] = live.get("SubRouteName") or route["sub_route_name"]
    arrival["DestinationStopName"] = live.get("DestinationStopName") or route["destination"]
    arrival["_headsign"] = route["headsign"]
    return arrival


def coach_arrivals(
    eta: list[Row], directory: list[Row], stops: list[Row], route_codes: tuple[str, ...]
) -> tuple[dict[str, list[Row]], dict[str, RouteMetadata]]:
    """Join mainline ETAs to the full stop order, including stops without a live ETA."""
    routes = _route_metadata(directory, route_codes)
    rows_by_route: dict[str, list[Row]] = {code: [] for code in route_codes}
    routes_by_code: dict[str, RouteMetadata] = {code: {} for code in route_codes}
    for key, route in routes.items():
        routes_by_code[route["route_name"]["Zh_tw"]][key] = route

    route_stops = [stop for stop in _stops_of_route(stops) if _route_key(stop) in routes]
    stop_metadata = {_stop_key(stop): stop for stop in route_stops}
    live_stops: set[tuple[RouteKey, str | None]] = set()
    for row in eta:
        route = routes.get(_route_key(row))
        if route is None:
            continue
        key = _stop_key(row)
        live_stops.add(key)
        arrival = _coach_stop(stop_metadata.get(key, {}), route, row)
        rows_by_route[route["route_name"]["Zh_tw"]].append(arrival)

    for stop in route_stops:
        if _stop_key(stop) not in live_stops:
            route = routes[_route_key(stop)]
            rows_by_route[route["route_name"]["Zh_tw"]].append(_coach_stop(stop, route))
    return rows_by_route, routes_by_code
