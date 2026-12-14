"""Off-campus TDX transport router."""

from fastapi import APIRouter, Query

from data_api.api.errors import service_errors
from data_api.api.schemas import transport as schemas
from data_api.api.schemas.errors import OPTIONAL_LIVE_ERROR_RESPONSES
from data_api.runtime import get_runtime

router = APIRouter()


@router.get(
    "/city-buses",
    response_model=schemas.CityBusArrivalsResponse,
    operation_id="getCityBusArrivals",
    responses=OPTIONAL_LIVE_ERROR_RESPONSES,
)
async def get_city_bus_arrivals(
    stop: schemas.CityBusStop | None = Query(
        None,
        description="清大周邊市公車站點代碼（未指定時回傳全部站點）",
    ),
    route: str | None = Query(
        None,
        description="市公車路線代碼或名稱篩選，例如 83、83A、182、先導公車",
    ),
):
    """
    取得清華大學周邊新竹市公車即時到站資訊。
    - 資料來源：交通部 [TDX 運輸資料流通服務平臺](https://tdx.transportdata.tw)（依查詢參數快取 60 秒）。
    - 需設定環境變數 `TDX_ENABLED=true` 並提供 TDX 憑證；停用或未設定時回傳 HTTP 503。
    """
    with service_errors():
        return await get_runtime().transport.get_city_bus_arrivals(stop=stop, route=route)


@router.get(
    "/coaches",
    response_model=schemas.CoachArrivalsResponse,
    operation_id="getCoachArrivals",
    responses=OPTIONAL_LIVE_ERROR_RESPONSES,
)
async def get_coach_arrivals(
    route: schemas.CoachRoute = Query(
        schemas.CoachRoute.route_2011,
        description="行經清大的國道客運路線代碼（預設為豪泰 2011）",
    ),
    direction: int | None = Query(
        None,
        ge=0,
        le=1,
        description="行駛方向代碼（0/1，未指定時回傳雙向）",
    ),
    stop: str | None = Query(
        None,
        description="站牌名稱關鍵字篩選（不區分大小寫比對中英文站名）",
    ),
):
    """
    取得行經清華大學的國道客運主線即時動態（預設豪泰 2011，亦支援 1822、9003、1728、1250）。
    - 資料來源：交通部 [TDX 運輸資料流通服務平臺](https://tdx.transportdata.tw)（依查詢參數快取 60 秒）。
    - 需設定環境變數 `TDX_ENABLED=true` 並提供 TDX 憑證；停用或未設定時回傳 HTTP 503。
    """
    with service_errors():
        return await get_runtime().transport.get_coach_arrivals(
            route=route,
            direction=direction,
            stop=stop,
        )


@router.get(
    "/youbike",
    response_model=schemas.YouBikeStationsResponse,
    operation_id="getYouBikeStations",
    responses=OPTIONAL_LIVE_ERROR_RESPONSES,
)
async def get_youbike_stations(
    station: schemas.YouBikeStation | None = Query(
        None,
        description="清大校內與周邊 YouBike 場站代碼（未指定時回傳全部站點）",
    ),
):
    """
    取得清華大學校內及鄰近站點 YouBike 2.0 / 2.0E 即時車位資訊。
    - 資料來源：交通部 [TDX 運輸資料流通服務平臺](https://tdx.transportdata.tw)（依查詢參數快取 60 秒）。
    - 需設定環境變數 `TDX_ENABLED=true` 並提供 TDX 憑證；停用或未設定時回傳 HTTP 503。
    """
    with service_errors():
        return await get_runtime().transport.get_youbike_stations(station=station)
