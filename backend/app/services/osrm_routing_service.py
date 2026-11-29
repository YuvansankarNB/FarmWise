"""
OSRM Road Routing Service.
Calculates real road distance, driving duration, and GeoJSON route geometry
using a configurable OSRM provider (default: https://router.project-osrm.org).
Never silently replaces missing road distance with straight-line distance.
"""
import math
import os
import requests
from typing import Dict, Any, Optional, List, Tuple


class OSRMRoutingService:
    def __init__(self):
        self.base_url = os.getenv("OSRM_BASE_URL", "https://router.project-osrm.org").rstrip("/")

    @staticmethod
    def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        r = 6371.0
        p1, p2 = math.radians(lat1), math.radians(lat2)
        dp = math.radians(lat2 - lat1)
        dl = math.radians(lon2 - lon1)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return round(2 * r * math.asin(math.sqrt(a)), 2)

    @staticmethod
    def _format_duration(seconds: float) -> str:
        mins = int(round(seconds / 60.0))
        if mins < 60:
            return f"{mins} min"
        hrs = mins // 60
        rem = mins % 60
        return f"{hrs} hr {rem} min" if rem else f"{hrs} hr"

    def get_driving_route(
        self,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
        include_geometry: bool = True,
        privacy_round_decimals: int = 4,
    ) -> Dict[str, Any]:
        """
        Queries OSRM /route/v1/driving/{lon1},{lat1};{lon2},{lat2}.
        Rounds coordinates to 4 decimals (~11m) before external transmission for farmer privacy.
        """
        o_lat = round(float(origin_lat), privacy_round_decimals)
        o_lon = round(float(origin_lon), privacy_round_decimals)
        d_lat = round(float(dest_lat), privacy_round_decimals)
        d_lon = round(float(dest_lon), privacy_round_decimals)

        overview = "full" if include_geometry else "false"
        url = f"{self.base_url}/route/v1/driving/{o_lon},{o_lat};{d_lon},{d_lat}"
        params = {
            "overview": overview,
            "geometries": "geojson",
        }
        try:
            resp = requests.get(
                url,
                params=params,
                headers={"User-Agent": "FarmWise-AI-Platform/1.0 (Smart-Mandi-Router)"},
                timeout=10.0,
            )
            if resp.status_code != 200:
                return {
                    "route_status": "unavailable",
                    "routing_provider": f"OSRM ({self.base_url})",
                    "road_distance_km": None,
                    "duration_minutes": None,
                    "duration_text": None,
                    "straight_line_km": self._haversine_km(origin_lat, origin_lon, dest_lat, dest_lon),
                    "distance_note": "Road routing unavailable (HTTP error); straight-line reference only.",
                    "geometry_latlng": [],
                }
            data = resp.json()
            if data.get("code") != "Ok" or not data.get("routes"):
                return {
                    "route_status": "unavailable",
                    "routing_provider": f"OSRM ({self.base_url})",
                    "road_distance_km": None,
                    "duration_minutes": None,
                    "duration_text": None,
                    "straight_line_km": self._haversine_km(origin_lat, origin_lon, dest_lat, dest_lon),
                    "distance_note": "No drivable road route returned by OSRM; straight-line reference only.",
                    "geometry_latlng": [],
                }

            route = data["routes"][0]
            dist_km = round(float(route["distance"]) / 1000.0, 2)
            dur_sec = float(route["duration"])
            dur_min = round(dur_sec / 60.0, 1)

            latlng_coords: List[Tuple[float, float]] = []
            if include_geometry and route.get("geometry", {}).get("coordinates"):
                # GeoJSON is [lon, lat]; Leaflet expects [lat, lon]
                latlng_coords = [
                    (round(pt[1], 5), round(pt[0], 5))
                    for pt in route["geometry"]["coordinates"]
                ]

            return {
                "route_status": "ok",
                "routing_provider": f"OSRM ({self.base_url})",
                "road_distance_km": dist_km,
                "duration_minutes": dur_min,
                "duration_text": self._format_duration(dur_sec),
                "straight_line_km": self._haversine_km(origin_lat, origin_lon, dest_lat, dest_lon),
                "distance_note": "Actual driving road route via OSRM",
                "geometry_latlng": latlng_coords,
            }
        except Exception as e:
            return {
                "route_status": "unavailable",
                "routing_provider": f"OSRM ({self.base_url})",
                "road_distance_km": None,
                "duration_minutes": None,
                "duration_text": None,
                "straight_line_km": self._haversine_km(origin_lat, origin_lon, dest_lat, dest_lon),
                "distance_note": f"OSRM routing error ({str(e)}); straight-line reference only.",
                "geometry_latlng": [],
            }


osrm_routing_service = OSRMRoutingService()
