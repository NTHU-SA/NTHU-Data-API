"""Curated NTHU off-campus transport stops, stations, and official links."""

from dataclasses import dataclass
from datetime import timedelta, timezone

from data_api.models.transport import CityBusStop, YouBikeStation

TZ = timezone(timedelta(hours=8))

CITY_SITE = "https://id.hccg.gov.tw/BusStatus"
CITY_ROUTE_SITE = f"{CITY_SITE}/LiveBusMap"

# Hsinchu City Bus dynamic tracker tokens (from NTHU-Chatbot)
CITY_ROUTE_PAGES: dict[str, tuple[str, ...]] = {
    "2": ("D263B78EABF2B7896792BE1B9651B312", "E4ADBFCD7FBD59D1EFD7D487AB2D9CFE"),
    "2支A": ("97C3A97D146E672CC6152D05C3C65825", "F3F4E7EEF14FCDF4C025F49E0542976C"),
    "10": ("C0FF58E2E4213E96E0B611D9DBE3D645", "3815BA6DCB8BE86B6420443AA2198230"),
    "11": ("D65D999A5B1526AF7D3BF3BB432B631D", "02BC09452284903400FD73E07B2BAC2B"),
    "11甲": ("86BDE8958FC00F4FAC35DD032A36FD28", "0637C690A8628AF9E4437F9C2F50F962"),
    "12": ("33A4D24067BB7142D0847152DBF5A5BC", "08E583BF83BA2469A319046C3610AC76"),
    "16": ("4130EF41010D7786499575274A6074B8", "8928E21490FECAD3005B23A244CE2964"),
    "20": ("A21F1A3111B701051B7AAB02446E188F", "2048414654294F67FFCEB3BD00C07A36"),
    "20支A": ("14FD1DEECA5741D765F92AD1E67ECCAF",),
    "23": ("9B923BC887183E6180F21CE7F0B0F8FA", "EAB659352DAD09123A2EC49866834352"),
    "23支A": ("20391AC4641258165E291630AB87EE3B", "A108F726ACBBA68221B1B872E9A94665"),
    "27": ("C757180D0A97BAA59C96DC148BA8528C",),
    "31": ("1BF800A1316059A90DA66019355728ED",),
    "50A": ("2C6B1E907C767E37CC44725DD13DCB43",),
    "51A": ("14181065679F26A094B45FBD9A8AD250",),
    "52": ("B2A2BECDB12298DB0D8A4D0D4EE5BCFB",),
    "52支A": ("B4908D2E17AD54F3925CF5CCC41FA924",),
    "53": ("B477E5E05992A0ACC505186511B6BF53",),
    "71A": ("F1A7A5A7B01AD991962CA029D9BAA59D",),
    "72": ("C370F7F45B5AF3D6EE07438AC22401D8", "7AB7C30D21DCBE372F0E2BE789131F2C"),
    "73": ("3D4D083D7BD1B4D91B093FDD8D7B3BEB", "01C834CF1D69BB189C42C0E4726DEFEC"),
    "81": ("FA0F0489331C8403B0D8A334C9D86B2E", "0FB2B1CDB069E05B7CB6B729E44A393B"),
    "83": ("C0CA137216D31EB99577F67C616C1C00", "9E435E5DE982F98EABC8C8FE98AEC102"),
    "83A": ("6A750B42032B2AEC987084E5CA5A3A7F", "507959224FCF2F028BB5E646DF28B6BB"),
    "83B": ("9519479AAB22DD3B4FFFB52614DC7088", "FF7401D5B86BEDD38CF5A2B834531CB5"),
    "182": ("4BBEC1A479D60567BB60F8CAAE0715DC", "8357DE4849B3B6CC65039008C2432ABD"),
}


def city_route_url(sub_route_name: str, route_name: str, direction: int | None) -> str:
    """Return Hsinchu City Bus dynamic tracker URL, falling back to the route overview."""
    tokens = CITY_ROUTE_PAGES.get(sub_route_name) or CITY_ROUTE_PAGES.get(route_name)
    if not tokens:
        return CITY_SITE
    token = tokens[0] if len(tokens) == 1 or direction != 1 else tokens[1]
    return f"{CITY_ROUTE_SITE}/{token}"


@dataclass(frozen=True)
class CityStopDef:
    stop_id: CityBusStop
    tdx_names: tuple[str, ...]
    name: str
    name_en: str


CITY_STOPS: tuple[CityStopDef, ...] = (
    CityStopDef(CityBusStop.north, ("北校門", "清大北校門"), "北校門", "NTHU North Gate"),
    CityStopDef(CityBusStop.general2, ("第二綜合大樓",), "第二綜合大樓", "General Building II"),
    CityStopDef(
        CityBusStop.humanities,
        ("生科館(人社院)",),
        "生科館(人社院)",
        "Life Science Building (Humanities)",
    ),
    CityStopDef(CityBusStop.tsmc, ("台積館",), "台積館", "TSMC Building"),
    CityStopDef(CityBusStop.nthu, ("清華大學",), "清華大學", "NTHU"),
    CityStopDef(CityBusStop.nanda, ("清大南大校區",), "清大南大校區", "Nanda Campus"),
    CityStopDef(CityBusStop.station, ("新竹轉運站",), "新竹轉運站", "Hsinchu Bus Station"),
)
CITY_STOP_MAP: dict[CityBusStop, CityStopDef] = {item.stop_id: item for item in CITY_STOPS}
ALL_CITY_TDX_STOP_NAMES: tuple[str, ...] = tuple(
    dict.fromkeys(name for item in CITY_STOPS for name in item.tdx_names)
)


@dataclass(frozen=True)
class YouBikeStopDef:
    station_id: YouBikeStation
    tdx_name: str
    name: str
    short_name: str
    name_en: str


YOUBIKE_STOPS: tuple[YouBikeStopDef, ...] = (
    YouBikeStopDef(
        YouBikeStation.north,
        "清華大學(北校門)",
        "清華大學(北校門)",
        "北校門",
        "NTHU (North Gate)",
    ),
    YouBikeStopDef(
        YouBikeStation.snackbar,
        "清華大學(小吃部)",
        "清華大學(小吃部)",
        "小吃部",
        "NTHU (Snack Bar)",
    ),
    YouBikeStopDef(
        YouBikeStation.delta,
        "清華大學(台達館)",
        "清華大學(台達館)",
        "台達館",
        "NTHU (Delta Building)",
    ),
    YouBikeStopDef(
        YouBikeStation.nanda,
        "清華大學(南大校區)",
        "清華大學(南大校區)",
        "南大校區",
        "NTHU (Nanda Campus)",
    ),
    YouBikeStopDef(
        YouBikeStation.night_market,
        "清大夜市",
        "清大夜市",
        "清大夜市",
        "NTHU Night Market",
    ),
    YouBikeStopDef(
        YouBikeStation.chituqi,
        "赤土崎公園",
        "赤土崎公園",
        "赤土崎公園",
        "Chi Tu Qi Park",
    ),
    YouBikeStopDef(
        YouBikeStation.xiangong,
        "仙宮公園",
        "仙宮公園",
        "仙宮公園",
        "Xiangong Park",
    ),
)
YOUBIKE_STOP_MAP: dict[YouBikeStation, YouBikeStopDef] = {
    item.station_id: item for item in YOUBIKE_STOPS
}
