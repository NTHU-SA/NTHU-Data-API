"""Off-campus TDX transport MCP tools."""

from typing import Annotated, Literal

from fastmcp.exceptions import ToolError
from pydantic import Field, validate_call

from data_api.mcp.errors import live_tool_errors
from data_api.mcp.server import mcp
from data_api.mcp.tools.result_types import PublicTransitResult, YouBikeResult
from data_api.models.transport import CityBusStop, CoachRoute, YouBikeStation
from data_api.runtime import get_runtime


@validate_call
async def _get_public_transit(
    mode: Literal["city_bus", "coach"] = "city_bus",
    stop: CityBusStop | None = None,
    route: str | None = None,
    direction: Annotated[int, Field(ge=0, le=1)] | None = None,
    coach_stop: str | None = None,
) -> PublicTransitResult:
    """Query off-campus Hsinchu city bus or InterCity coach arrivals from TDX."""
    if mode == "coach":
        if route is None or not route.strip():
            coach_route = CoachRoute.route_2011
        else:
            try:
                coach_route = CoachRoute(route.strip())
            except ValueError as exc:
                supported = ", ".join(item.value for item in CoachRoute)
                raise ToolError(
                    f"Unsupported coach route '{route}'. Supported routes: {supported}."
                ) from exc

    with live_tool_errors():
        service = get_runtime().transport
        if mode == "city_bus":
            response = await service.get_city_bus_arrivals(stop=stop, route=route)
        else:
            response = await service.get_coach_arrivals(
                route=coach_route,
                direction=direction,
                stop=coach_stop,
            )
        return response.model_dump(mode="json")


@validate_call
async def _get_youbike_status(
    station: YouBikeStation | None = None,
) -> YouBikeResult:
    """Query real-time YouBike 2.0 / 2.0E availability near NTHU from TDX."""
    with live_tool_errors():
        response = await get_runtime().transport.get_youbike_stations(station=station)
        return response.model_dump(mode="json")


@mcp.tool(
    name="get_public_transit",
    title="查詢校外公車客運",
    description="Get live off-campus Hsinchu City Bus and InterCity coach arrival estimates near NTHU "
    "from Taiwan MOTC TDX (cached for 60 seconds). "
    "Use get_bus_schedule instead for NTHU on-campus shuttle bus timetables. "
    "Set mode='city_bus' for Hsinchu city buses (e.g. 83, 83A, 182, 72, 73, 先導公車) at NTHU stops "
    "(north, general2, humanities, tsmc, nthu, nanda, station). "
    "Set mode='coach' for InterCity coaches serving NTHU (2011, 1822, 9003, 1728, 1250; defaults to 2011).",
)
async def get_public_transit(
    mode: Annotated[
        Literal["city_bus", "coach"],
        Field(
            description="Transit mode: 'city_bus' for Hsinchu City Bus or 'coach' for InterCity coach"
        ),
    ] = "city_bus",
    stop: Annotated[
        CityBusStop | None,
        Field(description="Curated city bus stop ID when mode='city_bus' (omit for all stops)"),
    ] = None,
    route: Annotated[
        str | None,
        Field(
            description="Route filter: city bus route such as '83', '83A', '182' when mode='city_bus'; "
            "or coach route ('2011', '1822', '9003', '1728', '1250') when mode='coach'"
        ),
    ] = None,
    direction: Annotated[
        int | None,
        Field(
            ge=0,
            le=1,
            description="Coach direction code (0 or 1) when mode='coach' (omit for both directions)",
        ),
    ] = None,
    coach_stop: Annotated[
        str | None,
        Field(description="Coach stop name substring filter when mode='coach'"),
    ] = None,
) -> dict:
    """Get live off-campus city bus and InterCity coach arrivals from TDX."""
    return await _get_public_transit(
        mode=mode,
        stop=stop,
        route=route,
        direction=direction,
        coach_stop=coach_stop,
    )


@mcp.tool(
    name="get_youbike_status",
    title="查詢清大 YouBike",
    description="Get live YouBike 2.0 and 2.0E bike and dock availability for stations on and "
    "adjacent to NTHU (north, snackbar, delta, nanda, night_market, chituqi, xiangong) "
    "from Taiwan MOTC TDX (cached for 60 seconds).",
)
async def get_youbike_status(
    station: Annotated[
        YouBikeStation | None,
        Field(description="Curated YouBike station ID (omit for all NTHU and adjacent stations)"),
    ] = None,
) -> dict:
    """Get live YouBike availability for NTHU stations from TDX."""
    return await _get_youbike_status(station=station)
