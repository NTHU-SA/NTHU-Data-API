"""
Dining domain service.

Handles business logic for dining data fetching and filtering.
"""

from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

from thefuzz import fuzz

from data_api.data.manager import nthudata
from data_api.data.nthudata import NTHUDataManager
from data_api.domain.dining import enums
from data_api.utils.search import fuzzy_matches

JSON_PATH = "dining.json"
FUZZY_SEARCH_THRESHOLD = 60


def normalize_building_name(name: str) -> str:
    """Remove scraper-added contact details from known dining building names."""
    for canonical in sorted(
        (building.value for building in enums.DiningBuildingName), key=len, reverse=True
    ):
        if name == canonical:
            return canonical
        suffix = name[len(canonical) :].lstrip() if name.startswith(canonical) else ""
        if suffix.startswith(("(", "（")):
            return canonical
    return name


def normalize_dining_data(dining_data: list[dict]) -> list[dict]:
    """Return a normalized copy so published snapshot data remains unchanged."""
    normalized = []
    for building in dining_data:
        normalized_building = building.copy()
        building_name = building.get("building")
        if isinstance(building_name, str):
            normalized_building["building"] = normalize_building_name(building_name)

        normalized_restaurants = []
        for restaurant in building.get("restaurants", []):
            normalized_restaurant = restaurant.copy()
            area = restaurant.get("area")
            if isinstance(area, str):
                normalized_restaurant["area"] = normalize_building_name(area)
            normalized_restaurants.append(normalized_restaurant)
        normalized_building["restaurants"] = normalized_restaurants
        normalized.append(normalized_building)
    return normalized


def is_restaurant_open(restaurant: dict, day: str) -> bool:
    """
    Check if restaurant is open on specified day.

    Args:
        restaurant: Restaurant data dict
        day: Day of week in English lowercase

    Returns:
        True if restaurant may be open, False if definitely closed
    """
    note = restaurant.get("note", "").lower()
    for keyword in enums.DiningScheduleKeyword.BREAK_KEYWORDS:
        for day_zh in enums.DiningScheduleKeyword.DAY_EN_TO_ZH.get(day, []):
            if keyword in note and day_zh in note:
                return False
    return True


def _filter_by_schedule(dining_data: list[dict], schedule: Optional[str]) -> list[dict]:
    if schedule is None:
        return dining_data

    day = schedule
    if schedule == "today":
        weekday = datetime.now(ZoneInfo("Asia/Taipei")).weekday()
        day = {5: "saturday", 6: "sunday"}.get(weekday, "weekday")

    filtered = []
    for building in dining_data:
        restaurants = [
            restaurant
            for restaurant in building["restaurants"]
            if is_restaurant_open(restaurant, day)
        ]
        if restaurants:
            filtered.append({**building, "restaurants": restaurants})
    return filtered


class DiningService:
    """Service for dining data operations."""

    def __init__(self, manager: NTHUDataManager = nthudata):
        self.manager = manager

    async def get_dining_data(
        self,
        building_name: Optional[str] = None,
        restaurant_name: Optional[str] = None,
        schedule: Optional[str] = None,
    ) -> tuple[Optional[str], list[dict]]:
        """Get grouped dining data with building, name, and opening-day filters."""
        commit_hash, dining_data = await self.manager.get(JSON_PATH)
        dining_data = normalize_dining_data(dining_data)

        filtered = []

        for b in dining_data:
            # 篩建築物
            if building_name and b["building"] != building_name:
                continue
            # 篩餐廳
            restaurants = b["restaurants"]
            if restaurant_name:
                restaurants = [r for r in restaurants if restaurant_name in r["name"]]

            # 沒餐廳就不要放進去，免得空殼 building 出現
            if restaurants:
                filtered.append(
                    {
                        **b,
                        "restaurants": restaurants,
                    }
                )

        return commit_hash, _filter_by_schedule(filtered, schedule)

    async def get_open_restaurants(
        self,
        schedule: str,
        building_name: Optional[str] = None,
        restaurant_name: Optional[str] = None,
    ) -> tuple[Optional[str], list[dict]]:
        """Get possibly open restaurants after fuzzy building and name filtering."""
        commit_hash, dining_data = await self.fuzzy_search_dining_data(
            building_name=building_name, restaurant_name=restaurant_name, schedule=schedule
        )

        return commit_hash, [
            restaurant for building in dining_data for restaurant in building["restaurants"]
        ]

    async def fuzzy_search_dining_data(
        self,
        building_name: Optional[str] = None,
        restaurant_name: Optional[str] = None,
        schedule: Optional[str] = None,
    ) -> tuple[Optional[str], list[dict]]:
        """
        Fuzzy search dining data while maintaining the nested structure.
        Returns: list[DiningBuilding]
        """
        commit_hash, raw_data = await self.manager.get(JSON_PATH)
        raw_data = normalize_dining_data(raw_data)
        filtered_results = []

        # 2. 遍歷每一棟建築
        for building in raw_data:
            # --- Level 1: 建築名稱篩選 ---
            # 如果有給 building_name，就先檢查建築名稱是否符合
            if building_name:
                b_score = fuzz.partial_ratio(building_name, building.get("building", ""))
                if b_score < FUZZY_SEARCH_THRESHOLD:
                    # 建築名稱不符合，直接跳過整棟
                    continue

            # 取得該建築內的所有餐廳
            original_restaurants = building.get("restaurants", [])
            matched_restaurants = []

            # --- Level 2: 餐廳名稱篩選 ---
            if restaurant_name:
                # 如果有搜餐廳名，則過濾內部的餐廳
                matched_restaurants = fuzzy_matches(
                    original_restaurants, restaurant_name, "name", FUZZY_SEARCH_THRESHOLD
                )

                # 如果這棟樓裡面，沒有任何一家餐廳符合搜尋，這棟樓就不用回傳了
                # (除非使用者只搜了建築名，沒搜餐廳名，那下面 else 會處理)
                if not matched_restaurants:
                    continue

            else:
                # 如果沒有搜餐廳名 (只搜建築)，則保留該建築內所有餐廳
                matched_restaurants = original_restaurants

            # 3. 重組資料結構
            # 複製一份建築資料，避免改到快取
            new_building = building.copy()
            new_building["restaurants"] = matched_restaurants

            filtered_results.append(new_building)

        return commit_hash, _filter_by_schedule(filtered_results, schedule)


# Global service instance
dining_service = DiningService()
