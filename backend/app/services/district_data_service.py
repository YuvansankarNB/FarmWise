from typing import Any, Dict, List, Optional
from app.services.tn_districts_registry import TN_38_DISTRICTS, resolve_tn_district
from app.services.crop_monitoring_service import crop_monitoring_service
from app.services.aws_service import aws_service
from app.services.soil_service import soil_service
from app.services.data_normalization_service import normalize_record
from app.external_data import (
    DataGovConnector,
    IMDWeatherConnector,
    AgmarknetConnector,
    BhuvanConnector,
    SoilHealthConnector,
    ICARConnector,
    LandRecordsConnector,
)


class DistrictDataService:
    """
    Mandatory Database-First, External-Fallback orchestrator across all 38 districts of Tamil Nadu.
    Never fabricates missing district statistics, soil cards, or parcel boundaries.
    """

    def __init__(self):
        self.data_gov = DataGovConnector()
        self.imd = IMDWeatherConnector()
        self.agmarknet = AgmarknetConnector()
        self.bhuvan = BhuvanConnector()
        self.soil_ext = SoilHealthConnector()
        self.icar = ICARConnector()
        self.land_ext = LandRecordsConnector()

    def list_all_districts(self) -> List[Dict[str, Any]]:
        crop_monitoring_service.initialize()
        enriched = []
        for d in TN_38_DISTRICTS:
            internal_count = len(crop_monitoring_service.by_district.get(d["district"].lower(), []))
            enriched.append({
                **d,
                "has_internal_dataset": internal_count > 0,
                "internal_record_count": internal_count,
            })
        return enriched

    def _check_internal_district_records(self, district: str) -> List[Dict[str, Any]]:
        """Step 1 & 2: Check DynamoDB indexed query first, then local indexed records."""
        ddb_res = aws_service.query_parcels_by_index(
            index_name="district-index",
            key_name="district",
            key_value=district,
            limit=500,
        )
        if ddb_res and ddb_res.get("items"):
            return ddb_res["items"]

        crop_monitoring_service.initialize()
        return crop_monitoring_service.by_district.get(district.lower(), [])

    def get_category_data(
        self,
        district: str,
        category: str,
        crop: Optional[str] = None,
    ) -> Dict[str, Any]:
        dist_info = resolve_tn_district(district)
        if not dist_info:
            return normalize_record(
                district=district,
                category=category,
                data={"available": False, "message": f"'{district}' is not a recognized Tamil Nadu district."},
                source="FarmWise TN Registry",
                freshness="unavailable",
                verification_status="unavailable",
                error_reason=f"Unknown district: {district}",
            )

        canonical_district = dist_info["district"]
        internal_records = self._check_internal_district_records(canonical_district)
        has_internal = len(internal_records) > 0

        # ── Category: crop_statistics ───────────────────────────────────
        if category == "crop_statistics":
            if has_internal:
                stats = crop_monitoring_service.get_overview_statistics(district=canonical_district, crop=crop)
                summary = stats.get("summary", {})
                return normalize_record(
                    district=canonical_district,
                    category="crop_statistics",
                    data={
                        "total_crop_records": summary.get("total_crop_records", 0),
                        "total_agricultural_parcels": summary.get("total_agricultural_parcels", 0),
                        "total_cultivated_area_acres": summary.get("total_cultivated_area_acres", 0),
                        "villages_covered": summary.get("villages_covered", 0),
                        "top_crops": stats.get("charts", {}).get("crop_cultivated_area", [])[:5],
                    },
                    source="FarmWise Internal DB (Ground Truth + DynamoDB Index)",
                    data_period="2024 Ground Truth Dataset",
                    geographic_coverage="district",
                    freshness="historical",
                    verification_status="internal_db_verified",
                )
            return self.data_gov.fetch_district_crop_stats(canonical_district, crop=crop)

        # ── Category: disease_reports ───────────────────────────────────
        if category == "disease_reports":
            if has_internal:
                stats = crop_monitoring_service.get_overview_statistics(district=canonical_district, crop=crop)
                summary = stats.get("summary", {})
                return normalize_record(
                    district=canonical_district,
                    category="disease_reports",
                    data={
                        "disease_detected_parcels": summary.get("total_disease_detected", 0),
                        "critical_health_parcels": summary.get("total_critical_crops", 0),
                        "high_risk_parcels": summary.get("total_high_priority", 0),
                        "disease_distribution": stats.get("charts", {}).get("disease_distribution", []),
                    },
                    source="FarmWise Internal DB (Crop Health & Disease Registry)",
                    data_period="2024 Ground Truth Dataset",
                    geographic_coverage="district",
                    freshness="historical",
                    verification_status="internal_db_verified",
                )
            return normalize_record(
                district=canonical_district,
                category="disease_reports",
                data={
                    "available": False,
                    "message": (
                        f"No real-time disease surveillance records exist in FarmWise DB for {canonical_district}. "
                        f"PlantVillage/ICAR datasets are training references only and are not reported as live district outbreaks."
                    ),
                },
                source="FarmWise Disease Surveillance Check",
                geographic_coverage="district",
                freshness="unavailable",
                verification_status="unavailable",
                error_reason="No internal or live external district disease surveillance feed available.",
            )

        # ── Category: weather ───────────────────────────────────────────
        if category == "weather":
            return self.imd.fetch_district_weather(canonical_district)

        # ── Category: market_prices ─────────────────────────────────────
        if category == "market_prices":
            return self.agmarknet.fetch_market_prices(canonical_district, crop=crop)

        # ── Category: soil ──────────────────────────────────────────────
        if category == "soil":
            if has_internal:
                sample_s_no = internal_records[0].get("survey_number", "1342")
                shc = soil_service.get_soil_profile(sample_s_no, district=canonical_district, crop_name=crop)
                return normalize_record(
                    district=canonical_district,
                    category="soil",
                    data={
                        "sample_survey_number": sample_s_no,
                        "soil_type": shc.soil_type,
                        "ph": shc.ph,
                        "ph_status": shc.ph_status,
                        "organic_carbon_percent": shc.organic_carbon_percent,
                        "nitrogen_kg_ha": shc.nitrogen_kg_ha,
                        "phosphorus_kg_ha": shc.phosphorus_kg_ha,
                        "potassium_kg_ha": shc.potassium_kg_ha,
                        "amendments_needed": shc.amendments_needed,
                    },
                    source="FarmWise Internal Soil Health Card Profile",
                    data_period="SHC Baseline",
                    geographic_coverage="parcel_sample",
                    freshness="historical",
                    verification_status="internal_db_verified",
                )
            return self.soil_ext.fetch_district_soil(canonical_district)

        # ── Category: gis_layers ────────────────────────────────────────
        if category == "gis_layers":
            return self.bhuvan.fetch_gis_layers(canonical_district)

        # ── Category: crop_management ───────────────────────────────────
        if category == "crop_management":
            return self.icar.fetch_crop_management(canonical_district, crop=crop or "Rice (Paddy)")

        # ── Category: land_records ──────────────────────────────────────
        if category == "land_records":
            if has_internal:
                return normalize_record(
                    district=canonical_district,
                    category="land_records",
                    data={
                        "cadastral_parcels_indexed": len(internal_records),
                        "fmb_supported": True,
                    },
                    source="FarmWise Internal Cadastral & FMB GeoJSON",
                    data_period="2024 Dataset",
                    geographic_coverage="parcel",
                    freshness="historical",
                    verification_status="internal_db_verified",
                )
            return self.land_ext.fetch_land_records(canonical_district)

        return normalize_record(
            district=canonical_district,
            category=category,
            data={"available": False, "message": f"Unsupported category: {category}"},
            source="FarmWise District Service",
            freshness="unavailable",
            verification_status="unavailable",
        )

    def query_district_intelligence(
        self,
        district: str,
        categories: Optional[List[str]] = None,
        crop: Optional[str] = None,
        compare_districts: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        dist_info = resolve_tn_district(district)
        if not dist_info:
            return {
                "status": "error",
                "message": f"District '{district}' not found in Tamil Nadu 38-district registry.",
            }

        canonical = dist_info["district"]
        cats = categories or ["crop_statistics", "weather", "soil", "market_prices", "gis_layers"]

        results: Dict[str, Any] = {}
        for c in cats:
            results[c] = self.get_category_data(canonical, c, crop=crop)

        comparisons: Dict[str, Any] = {}
        if compare_districts:
            for comp_d in compare_districts:
                comp_info = resolve_tn_district(comp_d)
                if comp_info:
                    cname = comp_info["district"]
                    comparisons[cname] = {
                        c: self.get_category_data(cname, c, crop=crop)
                        for c in cats
                    }

        return {
            "status": "success",
            "district_info": dist_info,
            "categories": results,
            "comparisons": comparisons,
        }


district_data_service = DistrictDataService()
