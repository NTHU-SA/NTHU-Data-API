"""Validate and join TDX bus feeds without mutating cached rows."""

from typing import Any

from data_api.core.exceptions import UpstreamResponseException

type Row = dict[str, Any]
type RouteKey = tuple[str | None, str | None, int | None]
type RouteMetadata = dict[RouteKey, Row]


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


def validate_row(row: Any) -> None:
    if not isinstance(row, dict):
        raise UpstreamResponseException("Invalid TDX response payload")

    for field in ("Direction", "StopStatus"):
        if row.get(field) is not None and type(row[field]) is not int:
            raise UpstreamResponseException("Invalid TDX response payload")

    for field in NESTED_OBJECT_FIELDS & row.keys():
        value = row[field]
        if value is not None:
            validate_row(value)

    for field in NESTED_LIST_FIELDS & row.keys():
        value = row[field]
        if value is not None:
            if not isinstance(value, list):
                raise UpstreamResponseException("Invalid TDX response payload")
            for item in value:
                validate_row(item)

    for field in TEXT_FIELDS & row.keys():
        value = row[field]
        if value is not None and not isinstance(value, str):
            raise UpstreamResponseException("Invalid TDX response payload")


def _route_metadata(routes: list[Row], route_codes: tuple[str, ...] = ()) -> RouteMetadata:
    metadata: RouteMetadata = {}
    for route in routes:
        route_name = route.get("RouteName") or {}
        if route_codes and route_name.get("Zh_tw") not in route_codes:
            continue
        for sub in route.get("SubRoutes") or []:
            key = route.get("RouteUID"), sub.get("SubRouteUID"), sub.get("Direction")
            if None in key:
                continue
            sub_name = sub.get("SubRouteName") or {}
            if route_codes and sub_name.get("Zh_tw") != route_name.get("Zh_tw"):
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


def coach_arrivals(
    eta: list[Row], directory: list[Row], stops: list[Row], route_codes: tuple[str, ...]
) -> tuple[dict[str, list[Row]], dict[str, RouteMetadata]]:
    """Join mainline ETAs to the full stop order, including stops without a live ETA."""
    all_routes = _route_metadata(directory, route_codes)
    stop_list = _stops_of_route(stops)
    rows_by_route: dict[str, list[Row]] = {code: [] for code in route_codes}
    routes_by_code: dict[str, RouteMetadata] = {}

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
