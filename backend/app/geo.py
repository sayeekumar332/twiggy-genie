"""Distance and delivery-time helpers.

ETA = prep minutes + travel minutes, where travel is straight-line distance at an
assumed average city speed. Everything is O(1).
"""
import math

EARTH_RADIUS_KM = 6371.0
AVG_SPEED_KMH = 30.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p = math.pi / 180
    a = (
        math.sin((lat2 - lat1) * p / 2) ** 2
        + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lng2 - lng1) * p / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def travel_minutes(distance_km: float) -> int:
    return max(1, math.ceil(distance_km / AVG_SPEED_KMH * 60))
