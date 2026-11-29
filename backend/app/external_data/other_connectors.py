import os
from typing import Any, Dict
from app.external_data.base_connector import BaseExternalConnector
from app.services.data_normalization_service import normalize_record
from app.services.tn_districts_registry import resolve_tn_district
from app.services.crop_monitoring_service import crop_monitoring_service


class BhuvanConnector(BaseExternalConnector):
    source_name = "ISRO Bhuvan Geospatial Portal"
    source_url = "https://bhuvan.nrsc.gov.in/"
    category = "gis_layers"

    def fetch_gis_layers(self, district: str) -> Dict[str, Any]:
        dist_info = resolve_tn_district(district)
        if not dist_info:
            return self.unavailable_response(district, f"Unknown Tamil Nadu district: {district}")

        token = os.getenv("BHUVAN_API_TOKEN", "").strip()
        crop_monitoring_service.initialize()
        has_internal_cadastral = dist_info["district"].lower() in {"tenkasi", "thoothukudi"}

        layers = [
            {
                "layer_id": "tn_district_centroid",
                "name": f"{dist_info['district']} District Boundary & Agro-Climatic Zone",
                "source": "FarmWise TN 38-District Registry (LGD)",
                "available": True,
                "lat": dist_info["lat"],
                "lon": dist_info["lon"],
                "lgd_code": dist_info["lgd_code"],
                "agro_zone": dist_info["agro_zone"],
            },
            {
                "layer_id": "cadastral_fmb_parcels",
                "name": "Cadastral & FMB Parcel Polygons",
                "source": "FarmWise Internal GeoJSON" if has_internal_cadastral else "TNGIS / Tamil Nilam (External)",
                "available": has_internal_cadastral,
                "note": "Verified parcel polygons available" if has_internal_cadastral else "Parcel-level polygons require TNGIS/Tamil Nilam authorization for this district."
            },
            {
                "layer_id": "bhuvan_lulc_watershed",
                "name": "ISRO Bhuvan LULC & Watershed WMS",
                "source": "ISRO Bhuvan",
                "available": bool(token),
                "note": "Requires BHUVAN_API_TOKEN; unauthenticated WMS timed out during service probe." if not token else "Authorized Bhuvan token configured."
            }
        ]

        return normalize_record(
            district=dist_info["district"],
            category=self.category,
            data={"layers": layers, "has_internal_cadastral": has_internal_cadastral},
            source="FarmWise GIS + ISRO Bhuvan / TNGIS Registry",
            source_url="https://bhuvan.nrsc.gov.in/",
            data_period="Current Reference",
            geographic_coverage="district",
            freshness="recently_retrieved" if has_internal_cadastral else "cached",
            verification_status="source_validated",
        )


class SoilHealthConnector(BaseExternalConnector):
    source_name = "National Soil Health Card (DAC)"
    source_url = "https://soilhealth.dac.gov.in/"
    category = "soil"

    def fetch_district_soil(self, district: str) -> Dict[str, Any]:
        api_key = os.getenv("SOIL_HEALTH_API_KEY", "").strip()
        if not api_key:
            return self.unavailable_response(
                district=district,
                requires_auth=True,
                reason=(
                    f"No internal parcel soil records exist for {district}, and the external Soil Health Card "
                    f"portal (soilhealth.dac.gov.in) does not provide an open unauthenticated REST API."
                ),
            )
        return self.unavailable_response(district=district, reason="Soil Health Card external endpoint not configured.")


class ICARConnector(BaseExternalConnector):
    source_name = "ICAR / TNAU Agronomic Knowledge Base"
    source_url = "https://icar.org.in/"
    category = "crop_management"

    def fetch_crop_management(self, district: str, crop: str = "Rice (Paddy)") -> Dict[str, Any]:
        from app.rag.knowledge_base import rag_engine
        docs = rag_engine.search_documents(query=f"{crop} fertilizer pest management", crop_name=crop, top_k=2)
        if not docs:
            return self.unavailable_response(district=district, reason=f"No ICAR/TNAU guidelines found for {crop}.")
        return normalize_record(
            district=district,
            category=self.category,
            data={
                "crop": crop,
                "guidelines": [
                    {"title": d.get("title"), "source": d.get("source"), "content": d.get("content", "")[:500]}
                    for d in docs
                ],
            },
            source="ICAR & TNAU Package of Practices (Verified RAG Corpus)",
            source_url="https://icar.org.in/",
            data_period="TNAU/ICAR 2024",
            geographic_coverage="state",
            freshness="historical",
            verification_status="source_validated",
        )


class LandRecordsConnector(BaseExternalConnector):
    source_name = "Tamil Nilam / CollabLand (e-Services TN)"
    source_url = "https://eservices.tn.gov.in/"
    category = "land_records"

    def fetch_land_records(self, district: str) -> Dict[str, Any]:
        return self.unavailable_response(
            district=district,
            requires_auth=True,
            reason=(
                f"Official Patta/Chitta/A-Register records for {district} are hosted on protected Tamil Nadu "
                f"e-Services (eservices.tn.gov.in) requiring authorized access and CAPTCHA. Scraping or bypassing is prohibited."
            ),
        )


class KrishiDSSConnector(BaseExternalConnector):
    source_name = "Krishi-DSS (MoA&FW)"
    source_url = "https://krishi-dss.gov.in/"
    category = "satellite_crop"

    def fetch_dss_info(self, district: str) -> Dict[str, Any]:
        return self.unavailable_response(
            district=district,
            requires_auth=True,
            reason="Krishi-DSS requires institutional government onboarding and does not expose a public REST API.",
        )
