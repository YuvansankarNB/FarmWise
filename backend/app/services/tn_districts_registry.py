from typing import Dict, Any, List, Optional

# Centralized geographic reference for all 38 districts of Tamil Nadu.
# Contains only official administrative names, LGD codes, centroids, and agro-climatic zones.
TN_38_DISTRICTS: List[Dict[str, Any]] = [
    {"district": "Ariyalur", "lgd_code": "610", "lat": 11.1401, "lon": 79.0786, "agro_zone": "Cauvery Delta Zone"},
    {"district": "Chengalpattu", "lgd_code": "730", "lat": 12.6918, "lon": 79.9766, "agro_zone": "North Eastern Zone"},
    {"district": "Chennai", "lgd_code": "603", "lat": 13.0827, "lon": 80.2707, "agro_zone": "North Eastern Zone"},
    {"district": "Coimbatore", "lgd_code": "604", "lat": 11.0168, "lon": 76.9558, "agro_zone": "Western Zone"},
    {"district": "Cuddalore", "lgd_code": "605", "lat": 11.7480, "lon": 79.7714, "agro_zone": "North Eastern Zone"},
    {"district": "Dharmapuri", "lgd_code": "606", "lat": 12.1211, "lon": 78.1582, "agro_zone": "North Western Zone"},
    {"district": "Dindigul", "lgd_code": "607", "lat": 10.3673, "lon": 77.9803, "agro_zone": "Southern Zone"},
    {"district": "Erode", "lgd_code": "608", "lat": 11.3410, "lon": 77.7172, "agro_zone": "Western Zone"},
    {"district": "Kallakurichi", "lgd_code": "731", "lat": 11.7384, "lon": 78.9639, "agro_zone": "North Eastern Zone"},
    {"district": "Kancheepuram", "lgd_code": "609", "lat": 12.8342, "lon": 79.7036, "agro_zone": "North Eastern Zone"},
    {"district": "Kanniyakumari", "lgd_code": "611", "lat": 8.0883, "lon": 77.5385, "agro_zone": "High Rainfall Zone"},
    {"district": "Karur", "lgd_code": "612", "lat": 10.9601, "lon": 78.0766, "agro_zone": "Western Zone"},
    {"district": "Krishnagiri", "lgd_code": "613", "lat": 12.5186, "lon": 78.2137, "agro_zone": "North Western Zone"},
    {"district": "Madurai", "lgd_code": "614", "lat": 9.9252, "lon": 78.1198, "agro_zone": "Southern Zone"},
    {"district": "Mayiladuthurai", "lgd_code": "735", "lat": 11.1025, "lon": 79.6550, "agro_zone": "Cauvery Delta Zone"},
    {"district": "Nagapattinam", "lgd_code": "615", "lat": 10.7672, "lon": 79.8449, "agro_zone": "Cauvery Delta Zone"},
    {"district": "Namakkal", "lgd_code": "616", "lat": 11.2189, "lon": 78.1674, "agro_zone": "North Western Zone"},
    {"district": "Nilgiris", "lgd_code": "617", "lat": 11.4916, "lon": 76.7337, "agro_zone": "Hilly Zone"},
    {"district": "Perambalur", "lgd_code": "618", "lat": 11.2342, "lon": 78.8807, "agro_zone": "Cauvery Delta Zone"},
    {"district": "Pudukkottai", "lgd_code": "619", "lat": 10.3833, "lon": 78.8001, "agro_zone": "Southern Zone"},
    {"district": "Ramanathapuram", "lgd_code": "620", "lat": 9.3639, "lon": 78.8395, "agro_zone": "Southern Zone"},
    {"district": "Ranipet", "lgd_code": "732", "lat": 12.9272, "lon": 79.3330, "agro_zone": "North Eastern Zone"},
    {"district": "Salem", "lgd_code": "621", "lat": 11.6643, "lon": 78.1460, "agro_zone": "North Western Zone"},
    {"district": "Sivaganga", "lgd_code": "622", "lat": 9.8433, "lon": 78.4809, "agro_zone": "Southern Zone"},
    {"district": "Tenkasi", "lgd_code": "733", "lat": 8.9594, "lon": 77.3161, "agro_zone": "Southern Zone"},
    {"district": "Thanjavur", "lgd_code": "623", "lat": 10.7870, "lon": 79.1378, "agro_zone": "Cauvery Delta Zone"},
    {"district": "Theni", "lgd_code": "624", "lat": 10.0104, "lon": 77.4768, "agro_zone": "Southern Zone"},
    {"district": "Thoothukudi", "lgd_code": "625", "lat": 8.7642, "lon": 78.1348, "agro_zone": "Southern Zone"},
    {"district": "Tiruchirappalli", "lgd_code": "626", "lat": 10.7905, "lon": 78.7047, "agro_zone": "Cauvery Delta Zone"},
    {"district": "Tirunelveli", "lgd_code": "627", "lat": 8.7139, "lon": 77.7567, "agro_zone": "Southern Zone"},
    {"district": "Tirupathur", "lgd_code": "734", "lat": 12.4966, "lon": 78.5729, "agro_zone": "North Eastern Zone"},
    {"district": "Tiruppur", "lgd_code": "628", "lat": 11.1085, "lon": 77.3411, "agro_zone": "Western Zone"},
    {"district": "Tiruvallur", "lgd_code": "629", "lat": 13.1439, "lon": 79.9089, "agro_zone": "North Eastern Zone"},
    {"district": "Tiruvannamalai", "lgd_code": "630", "lat": 12.2253, "lon": 79.0747, "agro_zone": "North Eastern Zone"},
    {"district": "Tiruvarur", "lgd_code": "631", "lat": 10.7727, "lon": 79.6368, "agro_zone": "Cauvery Delta Zone"},
    {"district": "Vellore", "lgd_code": "632", "lat": 12.9165, "lon": 79.1325, "agro_zone": "North Eastern Zone"},
    {"district": "Viluppuram", "lgd_code": "633", "lat": 11.9401, "lon": 79.4861, "agro_zone": "North Eastern Zone"},
    {"district": "Virudhunagar", "lgd_code": "634", "lat": 9.5680, "lon": 77.9624, "agro_zone": "Southern Zone"}
]

DISTRICT_BY_NAME: Dict[str, Dict[str, Any]] = {
    d["district"].lower(): d for d in TN_38_DISTRICTS
}

ALIASES: Dict[str, str] = {
    "trichy": "Tiruchirappalli",
    "tiruchy": "Tiruchirappalli",
    "tuticorin": "Thoothukudi",
    "kanyakumari": "Kanniyakumari",
    "villupuram": "Viluppuram",
    "sivagangai": "Sivaganga",
    "kanchipuram": "Kancheepuram",
    "thiruvarur": "Tiruvarur",
    "tirupattur": "Tirupathur",
    "ooty": "Nilgiris",
    "kovai": "Coimbatore",
    "nellai": "Tirunelveli"
}


def resolve_tn_district(name: Optional[str]) -> Optional[Dict[str, Any]]:
    if not name:
        return None
    low = name.strip().lower()
    if low in DISTRICT_BY_NAME:
        return DISTRICT_BY_NAME[low]
    if low in ALIASES:
        return DISTRICT_BY_NAME[ALIASES[low].lower()]
    for k, v in DISTRICT_BY_NAME.items():
        if low in k or k in low:
            return v
    return None
