"""Shared transport response models and enums for REST and MCP."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field

TDX_SOURCE = "TDX"
TDX_ATTRIBUTION_NOTE = "資料來源：交通部 TDX 運輸資料流通服務平臺（快取 60 秒）。"


class CityBusStop(str, Enum):
    """Curated Hsinchu city bus stops around NTHU."""

    north = "north"
    general2 = "general2"
    humanities = "humanities"
    tsmc = "tsmc"
    nthu = "nthu"
    nanda = "nanda"
    station = "station"


class CoachRoute(str, Enum):
    """Curated InterCity coach routes serving NTHU."""

    route_2011 = "2011"
    route_1822 = "1822"
    route_9003 = "9003"
    route_1728 = "1728"
    route_1250 = "1250"


class YouBikeStation(str, Enum):
    """Curated YouBike 2.0 stations on and adjacent to NTHU."""

    north = "north"
    snackbar = "snackbar"
    delta = "delta"
    nanda = "nanda"
    night_market = "night_market"
    chituqi = "chituqi"
    xiangong = "xiangong"


class BusArrivalStatus(str, Enum):
    """Normalized TDX bus stop arrival status."""

    normal = "normal"
    not_departed = "not_departed"
    no_stop = "no_stop"
    last_bus_passed = "last_bus_passed"
    no_service = "no_service"
    unavailable = "unavailable"


class YouBikeServiceStatus(str, Enum):
    """Normalized TDX YouBike station status."""

    live = "live"
    offline = "offline"
    stale = "stale"
    unavailable = "unavailable"


class CityBusArrival(BaseModel):
    """Real-time city bus arrival estimate for one route direction at a stop."""

    route_uid: str | None = Field(None, description="TDX 路線唯一識別碼")
    sub_route_uid: str | None = Field(None, description="TDX 子路線唯一識別碼")
    route_name: str = Field(..., description="路線名稱")
    route_name_en: str | None = Field(None, description="路線英文名稱")
    sub_route_name: str = Field(..., description="子路線名稱")
    sub_route_name_en: str | None = Field(None, description="子路線英文名稱")
    direction: int | None = Field(None, description="去返程代碼（0: 去程, 1: 返程, 2: 循環）")
    destination: str | None = Field(None, description="目的地中文名稱")
    destination_en: str | None = Field(None, description="目的地英文名稱")
    headsign: str | None = Field(None, description="車頭行先牌中文")
    headsign_en: str | None = Field(None, description="車頭行先牌英文")
    stop_name: str = Field(..., description="站牌中文名稱")
    stop_name_en: str | None = Field(None, description="站牌英文名稱")
    status: BusArrivalStatus = Field(..., description="到站狀態")
    estimate_seconds: int | None = Field(None, description="預估到站剩餘秒數")
    estimate_minutes: int | None = Field(None, description="預估到站剩餘分鐘數（無條件進位）")
    next_bus_time: datetime | None = Field(None, description="下一班發車時間（尚未發車時提供）")
    is_last_bus: bool | None = Field(None, description="是否為末班車")
    tracking_url: str = Field(..., description="新竹市公車動態頁面連結")
    source_updated_at: datetime | None = Field(None, description="TDX 來源更新時間")
    is_fresh: bool = Field(False, description="來源資料是否在 5 分鐘有效時效內")


class CityBusStopArrivals(BaseModel):
    """Grouped city bus arrivals for a curated NTHU stop."""

    stop_id: CityBusStop = Field(..., description="站點代碼")
    stop_name: str = Field(..., description="站點中文名稱")
    stop_name_en: str = Field(..., description="站點英文名稱")
    source_updated_at: datetime | None = Field(None, description="此站有效資料中最早的來源更新時間")
    arrivals: list[CityBusArrival] = Field(default_factory=list, description="即時到站列表")


class CityBusArrivalsResponse(BaseModel):
    """Response payload for Hsinchu city bus arrivals."""

    source: str = Field(TDX_SOURCE, description="資料來源識別")
    note: str = Field(TDX_ATTRIBUTION_NOTE, description="資料來源與快取說明")
    stops: list[CityBusStopArrivals] = Field(default_factory=list, description="各站點即時到站資訊")


class CoachStopArrival(BaseModel):
    """Real-time arrival estimate for a stop along an InterCity coach direction."""

    stop_uid: str | None = Field(None, description="TDX 站位唯一識別碼")
    stop_sequence: int | None = Field(None, description="沿線站序")
    stop_name: str = Field(..., description="站牌中文名稱")
    stop_name_en: str | None = Field(None, description="站牌英文名稱")
    status: BusArrivalStatus = Field(..., description="到站狀態")
    estimate_seconds: int | None = Field(None, description="預估到站剩餘秒數")
    estimate_minutes: int | None = Field(None, description="預估到站剩餘分鐘數（無條件進位）")
    next_bus_time: datetime | None = Field(None, description="下一班發車時間（尚未發車時提供）")
    is_last_bus: bool | None = Field(None, description="是否為末班車")
    source_updated_at: datetime | None = Field(None, description="TDX 來源更新時間")
    is_fresh: bool = Field(False, description="來源資料是否在 5 分鐘有效時效內")


class CoachDirectionArrivals(BaseModel):
    """Ordered stop arrivals for one direction of a coach mainline."""

    route_id: str = Field(..., description="客運路線代碼")
    route_name: str = Field(..., description="客運路線中文名稱")
    route_name_en: str | None = Field(None, description="客運路線英文名稱")
    direction: int = Field(..., description="行駛方向（0/1）")
    destination: str | None = Field(None, description="目的地中文名稱")
    destination_en: str | None = Field(None, description="目的地英文名稱")
    headsign: str | None = Field(None, description="路線方向中文標示")
    headsign_en: str | None = Field(None, description="路線方向英文標示")
    source_updated_at: datetime | None = Field(
        None, description="此方向有效資料中最早的來源更新時間"
    )
    stops: list[CoachStopArrival] = Field(
        default_factory=list, description="依站序排列的站點到站資訊"
    )


class CoachArrivalsResponse(BaseModel):
    """Response payload for InterCity coach arrivals."""

    source: str = Field(TDX_SOURCE, description="資料來源識別")
    note: str = Field(TDX_ATTRIBUTION_NOTE, description="資料來源與快取說明")
    route: CoachRoute = Field(..., description="查詢的客運路線代碼")
    directions: list[CoachDirectionArrivals] = Field(
        default_factory=list, description="各行駛方向站點到站資訊"
    )


class YouBikeStationStatus(BaseModel):
    """Real-time YouBike 2.0 / 2.0E availability at an NTHU station."""

    station_id: YouBikeStation = Field(..., description="站點代碼")
    station_uid: str | None = Field(None, description="TDX 場站唯一識別碼")
    name: str = Field(..., description="場站中文名稱")
    short_name: str = Field(..., description="場站簡稱")
    name_en: str = Field(..., description="場站英文名稱")
    address: str | None = Field(None, description="場站中文地址")
    address_en: str | None = Field(None, description="場站英文地址")
    latitude: float | None = Field(None, description="場站緯度")
    longitude: float | None = Field(None, description="場站經度")
    capacity: int | None = Field(None, description="總車柱數")
    status: YouBikeServiceStatus = Field(..., description="資料狀態")
    service_status: int | None = Field(None, description="TDX 營運狀態代碼（1: 正常, 0/2: 暫停）")
    available_rent_bikes: int | None = Field(None, description="可借車輛總數")
    available_return_bikes: int | None = Field(None, description="可還空位數")
    general_bikes: int | None = Field(None, description="可借 YouBike 2.0 一般車數量")
    electric_bikes: int | None = Field(None, description="可借 YouBike 2.0E 電輔車數量")
    source_updated_at: datetime | None = Field(None, description="TDX 來源更新時間")
    is_fresh: bool = Field(False, description="來源資料是否在 5 分鐘有效時效內")


class YouBikeStationsResponse(BaseModel):
    """Response payload for NTHU YouBike station availability."""

    source: str = Field(TDX_SOURCE, description="資料來源識別")
    note: str = Field(TDX_ATTRIBUTION_NOTE, description="資料來源與快取說明")
    updated_at: datetime | None = Field(None, description="有效場站中最早的來源更新時間")
    stations: list[YouBikeStationStatus] = Field(
        default_factory=list, description="各場站即時車位資訊"
    )
