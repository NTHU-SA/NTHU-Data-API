"""Internal payload shapes for MCP tool helpers (not public tool schemas)."""

from typing import NotRequired, TypedDict


class LocationResult(TypedDict):
    name: str
    latitude: str
    longitude: str


class CampusPersonResult(TypedDict):
    name: str
    title: NotRequired[str | None]
    extension: NotRequired[str | None]
    email: NotRequired[str | None]
    note: NotRequired[str | None]


class CampusDepartmentDetailsResult(TypedDict):
    contact: NotRequired[dict[str, object]]
    departments: NotRequired[list[dict[str, object]]]
    people: NotRequired[list[CampusPersonResult]]


class CampusDepartmentResult(TypedDict):
    index: str
    name: str
    parent_name: NotRequired[str | None]
    url: NotRequired[str | None]
    details: NotRequired[CampusDepartmentDetailsResult]


class LocationsResult(TypedDict):
    locations: list[LocationResult]


class DirectoryResult(TypedDict):
    departments: list[CampusDepartmentResult]
    people: list[CampusPersonResult]


class BusDepartureResult(TypedDict):
    time: str
    description: str
    dep_stop: str
    line: str
    bus_type: str
    arrive_time: NotRequired[str]


class BusArrivalResult(TypedDict):
    stop: str
    arrive_time: str


class BusDetailedResult(TypedDict):
    dep_info: BusDepartureResult
    stops_time: list[BusArrivalResult]
    arrive_time: NotRequired[str]


class BusStopResult(TypedDict):
    name: str
    name_en: str
    latitude: str
    longitude: str


class BusRouteInfoResult(TypedDict, total=False):
    direction: str
    duration: str
    route: str
    routeEN: str


class BusResult(TypedDict):
    current_time: str
    day_type: str
    buses: list[BusDepartureResult | BusDetailedResult]
    route_info: list[BusRouteInfoResult]
    stop_name: NotRequired[str]
    stop_info: NotRequired[list[BusStopResult]]


class CoursesResult(TypedDict):
    count: int
    courses: list[dict[str, object]]


class AnnouncementArticleResult(TypedDict):
    title: str | None
    link: str | None
    date: str | None


class AnnouncementSourceResult(TypedDict):
    department: str | None
    language: str | None
    articles: list[AnnouncementArticleResult]


class AnnouncementsResult(TypedDict):
    count: int
    sources: list[AnnouncementSourceResult]


class DiningRestaurantResult(TypedDict):
    name: str | None
    phone: str | None
    schedule: dict[str, object] | None
    note: str | None


class DiningBuildingResult(TypedDict):
    building: str | None
    restaurants: list[DiningRestaurantResult]


class DiningBuildingsResult(TypedDict):
    buildings: list[DiningBuildingResult]


class LibrarySpaceResult(TypedDict):
    zone: str | None
    type: str | None
    available: str | int | None


class LibrarySpacesResult(TypedDict):
    spaces: list[LibrarySpaceResult]


class LibraryItemsResult(TypedDict):
    items: list[dict[str, str]]


class NewsletterArticleResult(TypedDict):
    title: str | None
    date: str | None


class NewsletterResult(TypedDict):
    name: str | None
    link: str | None
    latest_articles: list[NewsletterArticleResult]


class NewslettersResult(TypedDict):
    count: int
    newsletters: list[NewsletterResult]


class EnergyZoneResult(TypedDict):
    name: str | None
    usage_kw: float
    capacity_kw: float | None
    usage_percent: float
    last_updated: str | None


class EnergyResult(TypedDict):
    zones: list[EnergyZoneResult]


class CityBusArrivalResult(TypedDict):
    route_uid: str | None
    sub_route_uid: str | None
    route_name: str
    route_name_en: str | None
    sub_route_name: str
    sub_route_name_en: str | None
    direction: int | None
    destination: str | None
    destination_en: str | None
    headsign: str | None
    headsign_en: str | None
    stop_name: str
    stop_name_en: str | None
    status: str
    estimate_seconds: int | None
    estimate_minutes: int | None
    next_bus_time: str | None
    is_last_bus: bool | None
    tracking_url: str
    source_updated_at: str | None
    is_fresh: bool


class CityBusStopArrivalsResult(TypedDict):
    stop_id: str
    stop_name: str
    stop_name_en: str
    source_updated_at: str | None
    arrivals: list[CityBusArrivalResult]


class CityBusResult(TypedDict):
    source: str
    note: str
    stops: list[CityBusStopArrivalsResult]


class CoachStopArrivalResult(TypedDict):
    stop_uid: str | None
    stop_sequence: int | None
    stop_name: str
    stop_name_en: str | None
    status: str
    estimate_seconds: int | None
    estimate_minutes: int | None
    next_bus_time: str | None
    is_last_bus: bool | None
    source_updated_at: str | None
    is_fresh: bool


class CoachDirectionArrivalsResult(TypedDict):
    route_id: str
    route_name: str
    route_name_en: str | None
    direction: int
    destination: str | None
    destination_en: str | None
    headsign: str | None
    headsign_en: str | None
    source_updated_at: str | None
    stops: list[CoachStopArrivalResult]


class CoachResult(TypedDict):
    source: str
    note: str
    route: str
    directions: list[CoachDirectionArrivalsResult]


PublicTransitResult = CityBusResult | CoachResult


class YouBikeStationResult(TypedDict):
    station_id: str
    station_uid: str | None
    name: str
    short_name: str
    name_en: str
    address: str | None
    address_en: str | None
    latitude: float | None
    longitude: float | None
    capacity: int | None
    status: str
    service_status: int | None
    available_rent_bikes: int | None
    available_return_bikes: int | None
    general_bikes: int | None
    electric_bikes: int | None
    source_updated_at: str | None
    is_fresh: bool


class YouBikeResult(TypedDict):
    source: str
    note: str
    updated_at: str | None
    stations: list[YouBikeStationResult]
