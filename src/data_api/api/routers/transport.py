"""Off-campus TDX transport router."""

from datetime import UTC, datetime

from fastapi import APIRouter, Query, Response

from data_api.api.errors import service_errors
from data_api.api.schemas import transport as schemas
from data_api.api.schemas.errors import OPTIONAL_LIVE_ERROR_RESPONSES
from data_api.api.schemas.responses import TDX_FETCH_HEADERS
from data_api.runtime import get_runtime

router = APIRouter()
TRANSPORT_RESPONSES = {
    200: {"headers": TDX_FETCH_HEADERS},
    **OPTIONAL_LIVE_ERROR_RESPONSES,
}


def _set_tdx_fetched_at(response: Response, fetched_at: datetime | None) -> None:
    if fetched_at is not None:
        response.headers["X-TDX-Fetched-At"] = (
            fetched_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
        )


@router.get(
    "/city-buses",
    response_model=list[schemas.CityBusStopArrivals],
    operation_id="getCityBusArrivals",
    responses=TRANSPORT_RESPONSES,
)
async def get_city_bus_arrivals(
    response: Response,
    stop: schemas.CityBusStop | None = Query(
        None,
        description="清大周邊市公車站點中文名稱（未指定時回傳全部站點）",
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
        service = get_runtime().transport
        result = await service.get_city_bus_arrivals(stop=stop, route=route)
        _set_tdx_fetched_at(response, service.city_bus_fetched_at())
        return result


@router.get(
    "/coaches",
    response_model=list[schemas.CoachDirectionArrivals],
    operation_id="getCoachArrivals",
    responses=TRANSPORT_RESPONSES,
)
async def get_coach_arrivals(
    response: Response,
    route: schemas.CoachRoute | None = Query(
        None,
        description="行經清大的國道客運路線代碼（未指定時回傳全部路線）",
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
    取得行經清華大學的國道客運主線即時動態（支援 2011、1822、9003、1728、1250）。
    - 資料來源：交通部 [TDX 運輸資料流通服務平臺](https://tdx.transportdata.tw)（依查詢參數快取 60 秒）。
    - 需設定環境變數 `TDX_ENABLED=true` 並提供 TDX 憑證；停用或未設定時回傳 HTTP 503。
    """
    with service_errors():
        service = get_runtime().transport
        result = await service.get_coach_arrivals(
            route=route,
            direction=direction,
            stop=stop,
        )
        _set_tdx_fetched_at(response, service.coach_fetched_at(route))
        return result


@router.get(
    "/youbike",
    response_model=list[schemas.YouBikeStationStatus],
    operation_id="getYouBikeStations",
    responses=TRANSPORT_RESPONSES,
)
async def get_youbike_stations(
    response: Response,
    station: schemas.YouBikeStation | None = Query(
        None,
        description="清大校內與周邊 YouBike 場站中文名稱（未指定時回傳全部站點）",
    ),
):
    """
    取得清華大學校內及鄰近站點 YouBike 2.0 / 2.0E 即時車位資訊。
    - 資料來源：交通部 [TDX 運輸資料流通服務平臺](https://tdx.transportdata.tw)（依查詢參數快取 60 秒）。
    - 需設定環境變數 `TDX_ENABLED=true` 並提供 TDX 憑證；停用或未設定時回傳 HTTP 503。
    """
    with service_errors():
        service = get_runtime().transport
        result = await service.get_youbike_stations(station=station)
        _set_tdx_fetched_at(response, service.youbike_fetched_at())
        return result
