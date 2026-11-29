from typing import Dict, Any, List
import os

# Honest registry of external government & research data sources,
# their official URLs, access requirements, and live availability.
EXTERNAL_SOURCE_REGISTRY: List[Dict[str, Any]] = [
    {
        "id": "farmwise_internal_db",
        "name": "FarmWise AI Internal Parcel & Crop DB (DynamoDB + Cadastral/FMB)",
        "url": "internal://farmwise/dynamodb",
        "categories": ["parcel", "crop_monitoring", "soil", "land_records", "gis_boundaries"],
        "access_type": "internal",
        "requires_api_key": False,
        "coverage": "Tenkasi & Thoothukudi (14,643 verified ground-truth points + Cadastral/FMB GeoJSON)"
    },
    {
        "id": "open_meteo",
        "name": "Open-Meteo Agro-Met API (Live Fallback for Weather)",
        "url": "https://api.open-meteo.com/v1/forecast",
        "categories": ["weather"],
        "access_type": "public_rest_api",
        "requires_api_key": False,
        "coverage": "All 38 Tamil Nadu districts (live temperature, humidity, wind, 7-day rainfall)"
    },
    {
        "id": "data_gov_in",
        "name": "data.gov.in (OGD India Agricultural & Agmarknet APIs)",
        "url": "https://data.gov.in/",
        "categories": ["crop_statistics", "market_prices"],
        "access_type": "api_key_required",
        "requires_api_key": True,
        "env_var": "DATA_GOV_IN_API_KEY",
        "configured": bool(os.getenv("DATA_GOV_IN_API_KEY", "")),
        "coverage": "All-India / Tamil Nadu district-wise crop production & Agmarknet mandi prices"
    },
    {
        "id": "imd",
        "name": "India Meteorological Department (IMD Mausam)",
        "url": "https://mausam.imd.gov.in/",
        "categories": ["weather"],
        "access_type": "authorized_api_required",
        "requires_api_key": True,
        "env_var": "IMD_API_KEY",
        "configured": bool(os.getenv("IMD_API_KEY", "")),
        "coverage": "District-wise rainfall & weather alerts (official JSON API requires IMD authorization; falls back to Open-Meteo)"
    },
    {
        "id": "agmarknet",
        "name": "Agmarknet (Directorate of Marketing & Inspection)",
        "url": "https://agmarknet.gov.in/",
        "categories": ["market_prices"],
        "access_type": "via_data_gov_or_rag",
        "requires_api_key": True,
        "env_var": "DATA_GOV_IN_API_KEY",
        "configured": bool(os.getenv("DATA_GOV_IN_API_KEY", "")),
        "coverage": "Live mandi rates via data.gov.in resource 9ef84268-d588-465a-a308-a864a43d0070; historical APMC RAG fallback"
    },
    {
        "id": "isro_bhuvan",
        "name": "ISRO Bhuvan Geospatial Portal",
        "url": "https://bhuvan.nrsc.gov.in/",
        "categories": ["gis_layers", "lulc", "watershed"],
        "access_type": "wms_or_token_required",
        "requires_api_key": True,
        "env_var": "BHUVAN_API_TOKEN",
        "configured": bool(os.getenv("BHUVAN_API_TOKEN", "")),
        "coverage": "LULC & watershed layers; bhuvan-vec1 WMS timed out in unauthenticated probe"
    },
    {
        "id": "tngis",
        "name": "Tamil Nadu Geographical Information System (TNGIS)",
        "url": "https://tngis.tn.gov.in/",
        "categories": ["gis_boundaries", "administrative_layers"],
        "access_type": "downloadable_datasets_portal",
        "requires_api_key": False,
        "coverage": "Downloadable Tamil Nadu district/taluk/village GIS datasets (no open unauthenticated REST query API)"
    },
    {
        "id": "tamil_nilam_collabland",
        "name": "Tamil Nilam / CollabLand (e-Services Tamil Nadu)",
        "url": "https://eservices.tn.gov.in/",
        "categories": ["land_records", "patta_chitta", "fmb"],
        "access_type": "restricted_government_portal",
        "requires_api_key": True,
        "coverage": "Protected portal requiring official authorization & CAPTCHA; not scraped or bypassed"
    },
    {
        "id": "soil_health_card",
        "name": "National Soil Health Card Portal (DAC)",
        "url": "https://soilhealth.dac.gov.in/",
        "categories": ["soil"],
        "access_type": "authorized_api_required",
        "requires_api_key": True,
        "env_var": "SOIL_HEALTH_API_KEY",
        "configured": bool(os.getenv("SOIL_HEALTH_API_KEY", "")),
        "coverage": "Requires official Soil Health Card API access; internal SHC records available for Tenkasi/Thoothukudi"
    },
    {
        "id": "icar_tnau",
        "name": "ICAR & TNAU Agronomic Knowledge Corpus",
        "url": "https://icar.org.in/",
        "categories": ["crop_management", "pest_disease_reference"],
        "access_type": "local_verified_rag_corpus",
        "requires_api_key": False,
        "coverage": "Verified TNAU/ICAR crop management, NPK & IPM guidelines via local RAG engine"
    },
    {
        "id": "krishi_dss",
        "name": "Krishi-DSS (MoA&FW Decision Support System)",
        "url": "https://krishi-dss.gov.in/",
        "categories": ["satellite_crop", "water_resources"],
        "access_type": "institutional_access_only",
        "requires_api_key": True,
        "coverage": "Institutional government access only; no public unauthenticated API"
    },
    {
        "id": "plantvillage",
        "name": "PlantVillage / ICAR Disease Reference Datasets",
        "url": "https://plantvillage.psu.edu/",
        "categories": ["disease_reference"],
        "access_type": "reference_training_dataset",
        "requires_api_key": False,
        "coverage": "Reference/training dataset only — never presented as real-time district disease reports"
    }
]


def get_source_registry() -> List[Dict[str, Any]]:
    return EXTERNAL_SOURCE_REGISTRY
