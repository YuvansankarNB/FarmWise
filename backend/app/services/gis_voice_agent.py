import json
import re
import requests
from typing import Dict, Any, List, Optional, Literal
from pydantic import BaseModel, Field
from app.config import settings
from app.services.crop_monitoring_service import crop_monitoring_service, VILLAGE_CODE_MAP
from app.services.tn_districts_registry import TN_38_DISTRICTS, resolve_tn_district
from app.services.district_data_service import district_data_service


VALID_FILTER_KEYS = {
    "district", "taluk", "village", "village_code",
    "crop", "season", "stage", "health",
    "verification", "disease", "priority", "search"
}


TN_DISTRICT_TAMIL_MAP = {
    "அரியலூர்": "Ariyalur",
    "செங்கல்பட்டு": "Chengalpattu",
    "சென்னை": "Chennai",
    "கோயம்புத்தூர்": "Coimbatore",
    "கோவை": "Coimbatore",
    "கடலூர்": "Cuddalore",
    "தர்மபுரி": "Dharmapuri",
    "திண்டுக்கல்": "Dindigul",
    "ஈரோடு": "Erode",
    "கள்ளக்குறிச்சி": "Kallakurichi",
    "காஞ்சிபுரம்": "Kancheepuram",
    "கன்னியாகுமரி": "Kanniyakumari",
    "கரூர்": "Karur",
    "கிருஷ்ணகிரி": "Krishnagiri",
    "மதுரை": "Madurai",
    "மயிலாடுதுறை": "Mayiladuthurai",
    "நாகப்பட்டினம்": "Nagapattinam",
    "நாமக்கல்": "Namakkal",
    "நீலகிரி": "Nilgiris",
    "பெரம்பலூர்": "Perambalur",
    "புதுக்கோட்டை": "Pudukkottai",
    "ராமநாதபுரம்": "Ramanathapuram",
    "ராணிப்பேட்டை": "Ranipet",
    "சேலம்": "Salem",
    "சிவகங்கை": "Sivaganga",
    "தென்காசி": "Tenkasi",
    "தஞ்சாவூர்": "Thanjavur",
    "தஞ்சை": "Thanjavur",
    "தேனி": "Theni",
    "தூத்துக்குடி": "Thoothukudi",
    "திருச்சி": "Tiruchirappalli",
    "திருச்சிராப்பள்ளி": "Tiruchirappalli",
    "திருநெல்வேலி": "Tirunelveli",
    "நெல்லை": "Tirunelveli",
    "திருப்பத்தூர்": "Tirupathur",
    "திருப்பூர்": "Tiruppur",
    "திருவள்ளூர்": "Tiruvallur",
    "திருவண்ணாமலை": "Tiruvannamalai",
    "திருவாரூர்": "Tiruvarur",
    "வேலூர்": "Vellore",
    "விழுப்புரம்": "Viluppuram",
    "விருதுநகர்": "Virudhunagar",
}

CROP_ALIASES = {
    "paddy": "Rice (Paddy)",
    "rice": "Rice (Paddy)",
    "நெல்": "Rice (Paddy)",
    "நெல்லு": "Rice (Paddy)",
    "சம்பா": "Rice (Paddy)",
    "குறுவை": "Rice (Paddy)",
    "coconut": "Coconut",
    "தென்னை": "Coconut",
    "தேங்காய்": "Coconut",
    "maize": "Maize",
    "corn": "Maize",
    "மக்காச்சோளம்": "Maize",
    "banana": "Banana",
    "வாழை": "Banana",
    "groundnut": "Groundnut",
    "peanut": "Groundnut",
    "நிலக்கடலை": "Groundnut",
    "வேர்க்கடலை": "Groundnut",
    "cotton": "Diploid Cotton (Paruththi)",
    "பருத்தி": "Diploid Cotton (Paruththi)",
    "sugarcane": "Sugarcane",
    "கரும்பு": "Sugarcane",
    "sorghum": "Sorghum",
    "சோளம்": "Sorghum",
    "mango": "Mango",
    "மா": "Mango",
    "மாம்பழம்": "Mango",
    "cassava": "Cassava",
    "மரவள்ளி": "Cassava",
    "marigold": "Marigold",
    "சாமந்தி": "Marigold",
}

CROP_TAMIL_NAMES = {
    "Rice (Paddy)": "நெல்",
    "Coconut": "தென்னை",
    "Maize": "மக்காச்சோளம்",
    "Banana": "வாழை",
    "Groundnut": "நிலக்கடலை",
    "Diploid Cotton (Paruththi)": "பருத்தி",
    "Sugarcane": "கரும்பு",
    "Sorghum": "சோளம்",
    "Mango": "மாம்பழம்",
    "Cassava": "மரவள்ளி",
    "Marigold": "சாமந்தி",
}

DISTRICT_EN_TO_TA = {
    "Tenkasi": "தென்காசி",
    "Thoothukudi": "தூத்துக்குடி",
    "Coimbatore": "கோயம்புத்தூர்",
    "Thanjavur": "தஞ்சாவூர்",
    "Madurai": "மதுரை",
    "Salem": "சேலம்",
    "Tirunelveli": "திருநெல்வேலி",
    "Erode": "ஈரோடு",
    "Tiruvarur": "திருவாரூர்",
    "Tiruchirappalli": "திருச்சிராப்பள்ளி",
}

VILLAGE_EN_TO_TA = {
    "Sivagiri": "சிவகிரி",
    "Sivagiri Town": "சிவகிரி நகரம்",
    "Vasudevanallur": "வாசுதேவநல்லூர்",
    "Rayagiri": "ராயகிரி",
    "Thenmalai": "தேன்மலை",
    "Viswanathaperi": "விஸ்வநாதபேரி",
    "Thalavaipuram": "தளவாய்புரம்",
    "Keelathattaparai": "கீழத்தட்டப்பாறை",
    "Melathattaparai": "மேலத்தட்டப்பாறை",
    "Peroorani": "பேரூரணி",
    "Allikulam": "அல்லிக்குளம்",
    "Mullakadu": "முள்ளக்காடு",
}

VALUE_EN_TO_TA = {
    "Disease Detected": "நோய் கண்டறியப்பட்டது",
    "Pest Detected": "பூச்சி தாக்குதல்",
    "No Disease Detected": "நோய் இல்லை",
    "Diagnosis Pending": "ஆய்வு நிலுவையில்",
    "Healthy": "ஆரோக்கியமானவை",
    "Moderate": "நடுத்தர நிலை",
    "Critical": "நெருக்கடி நிலை",
    "Verified": "சரிபார்க்கப்பட்டவை",
    "Not Verified": "சரிபார்க்கப்படாதவை",
    "Verification Required": "சரிபார்ப்பு தேவை",
    "Rejected": "நிராகரிக்கப்பட்டவை",
    "HIGH": "அதிக அபாயம்",
    "MEDIUM": "நடுத்தர அபாயம்",
    "LOW": "குறைந்த அபாயம்",
}

FILTER_KEY_TA = {
    "district": "மாவட்டம்",
    "taluk": "வட்டம்",
    "village": "கிராமம்",
    "village_code": "கிராம குறியீடு",
    "crop": "பயிர்",
    "season": "பருவம்",
    "stage": "வளர்ச்சி நிலை",
    "health": "ஆரோக்கியம்",
    "verification": "சரிபார்ப்பு",
    "disease": "நோய் நிலை",
    "priority": "முன்னுரிமை",
    "search": "தேடல்",
}


def _to_tamil_filter_summary(merged_filters: Dict[str, str]) -> str:
    parts = []
    for k, v in merged_filters.items():
        if not v or v == "ALL":
            continue
        k_ta = FILTER_KEY_TA.get(k, k)
        v_ta = (
            DISTRICT_EN_TO_TA.get(v)
            or VILLAGE_EN_TO_TA.get(v)
            or CROP_TAMIL_NAMES.get(v)
            or VALUE_EN_TO_TA.get(v)
            or v
        )
        parts.append(f"{k_ta} {v_ta}")
    return ", ".join(parts) if parts else "அனைத்து நிலங்களும்"


class GISCommandIntent(BaseModel):
    action: Literal["apply_filters", "reset_filters", "zoom_village", "summarize", "toggle_heatmap"] = "apply_filters"
    filters: Dict[str, str] = Field(default_factory=dict)
    heatmap_enabled: Optional[bool] = None
    explanation: str = ""


class GISVoiceAgent:
    """
    Converts natural-language officer voice/text commands into validated,
    structured GIS filter parameters using Groq LLM with deterministic fallback.
    Never executes arbitrary DB queries or mutates GIS records.
    """

    @staticmethod
    def _default_filters() -> Dict[str, str]:
        return {k: "ALL" for k in VALID_FILTER_KEYS if k != "search"} | {"search": ""}

    @staticmethod
    def _sanitize_filters(raw_filters: Dict[str, Any], options: Dict[str, Any]) -> Dict[str, str]:
        """Validates extracted filter values against actual dataset filter options."""
        sanitized: Dict[str, str] = {}
        districts = {d.lower(): d for d in options.get("districts", [])}
        crops = {c.lower(): c for c in options.get("crops", [])}
        stages = {s.lower(): s for s in options.get("stages", [])}
        seasons = {s.lower(): s for s in options.get("seasons", [])}
        villages = {}
        for v_list in options.get("villages_by_taluk", {}).values():
            for v in v_list:
                villages[v.lower()] = v
        taluks = {}
        for t_list in options.get("taluks_by_district", {}).values():
            for t in t_list:
                taluks[t.lower()] = t

        for k, v in (raw_filters or {}).items():
            if k not in VALID_FILTER_KEYS or v is None:
                continue
            val = str(v).strip()
            if not val or val.upper() == "ALL":
                sanitized[k] = "" if k == "search" else "ALL"
                continue

            low = val.lower()
            if k == "district" and low in districts:
                sanitized[k] = districts[low]
            elif k == "taluk" and low in taluks:
                sanitized[k] = taluks[low]
            elif k == "village":
                if low in villages:
                    sanitized[k] = villages[low]
                else:
                    # Partial match fallback
                    match = next((orig for kl, orig in villages.items() if low in kl or kl in low), None)
                    if match:
                        sanitized[k] = match
            elif k == "village_code":
                digits = re.sub(r"\D", "", val)
                if digits:
                    sanitized[k] = digits
            elif k == "crop":
                if "paddy" in low or "rice" in low:
                    sanitized[k] = "Rice (Paddy)"
                elif "cotton" in low:
                    sanitized[k] = crops.get("diploid cotton (paruththi)", "Diploid Cotton (Paruththi)")
                elif low in crops:
                    sanitized[k] = crops[low]
                else:
                    match = next((orig for kl, orig in crops.items() if low in kl), None)
                    if match:
                        sanitized[k] = match
            elif k == "disease":
                if "pest" in low:
                    sanitized[k] = "Pest Detected"
                elif "no" in low or "none" in low or "healthy" in low:
                    sanitized[k] = "No Disease Detected"
                elif "pending" in low:
                    sanitized[k] = "Diagnosis Pending"
                elif "disease" in low or "blight" in low or "affected" in low:
                    sanitized[k] = "Disease Detected"
            elif k == "health":
                for opt in ["Healthy", "Moderate", "Critical", "Health Data Unavailable"]:
                    if low in opt.lower():
                        sanitized[k] = opt
                        break
            elif k == "verification":
                if "unverified" in low or "not verified" in low:
                    sanitized[k] = "Not Verified"
                elif "required" in low or "pending" in low:
                    sanitized[k] = "Verification Required"
                elif "rejected" in low:
                    sanitized[k] = "Rejected"
                elif "verified" in low:
                    sanitized[k] = "Verified"
            elif k == "priority":
                if low in ["high", "medium", "low"]:
                    sanitized[k] = low.upper()
            elif k == "stage" and low in stages:
                sanitized[k] = stages[low]
            elif k == "season" and low in seasons:
                sanitized[k] = seasons[low]
            elif k == "search":
                sanitized[k] = val[:64]

        return sanitized

    def _rule_based_parse(self, command: str, options: Dict[str, Any]) -> GISCommandIntent:
        """Deterministic fallback parser when Groq API key is unavailable or rate-limited."""
        q = command.lower().strip()
        filters: Dict[str, str] = {}
        action: Literal["apply_filters", "reset_filters", "zoom_village", "summarize", "toggle_heatmap"] = "apply_filters"
        heatmap_enabled = None

        if any(phrase in q for phrase in [
            "reset all", "reset filter", "clear filter", "show all parcels", "remove filter",
            "மீட்டமை", "நீக்கு", "அனைத்து நிலங்களும்", "வடிகட்டிகளை நீக்கு"
        ]):
            return GISCommandIntent(action="reset_filters", filters={}, explanation="Resetting all GIS filters.")

        if "heatmap" in q or "வெப்ப" in q:
            action = "toggle_heatmap"
            heatmap_enabled = not any(w in q for w in ["hide", "off", "disable", "remove", "மறை", "நிறுத்து"])

        if any(w in q for w in ["zoom", "focus", "locate", "go to", "அணுகு", "பெரிதாக்கு", "காண்பி"]):
            action = "zoom_village"

        if any(w in q for w in ["how many", "count", "number of", "summary", "statistics", "stats", "எத்தனை", "எண்ணிக்கை"]):
            action = "summarize"

        # Match village names (English + common Tamil names)
        tamil_village_aliases = {
            "சிவகிரி": "Sivagiri",
            "வாசுதேவநல்லூர்": "Vasudevanallur",
            "ராயகிரி": "Rayagiri",
            "தேன்மலை": "Thenmalai",
            "விஸ்வநாதபேரி": "Viswanathaperi",
            "தளவாய்புரம்": "Thalavaipuram",
            "கீழத்தட்டப்பாறை": "Keelathattaparai",
            "மேலத்தட்டப்பாறை": "Melathattaparai",
            "பேரூரணி": "Peroorani",
            "அல்லிக்குளம்": "Allikulam",
            "முள்ளக்காடு": "Mullakadu"
        }
        for ta_v, en_v in tamil_village_aliases.items():
            if ta_v in command:
                filters["village"] = en_v
                break

        if "village" not in filters:
            for v_list in options.get("villages_by_taluk", {}).values():
                for v in v_list:
                    if v.lower() in q:
                        filters["village"] = v
                        break

        # Match districts (English + all 38 Tamil names)
        for ta_d, en_d in TN_DISTRICT_TAMIL_MAP.items():
            if ta_d in command:
                filters["district"] = en_d
                break
        if "district" not in filters:
            for d in options.get("districts", []):
                if d.lower() in q:
                    filters["district"] = d

        # Match LGD code (6-digit number)
        lgd_match = re.search(r"\b(642\d{3}|933\d{3})\b", q)
        if lgd_match:
            filters["village_code"] = lgd_match.group(1)

        # Match survey number
        srv_match = re.search(r"(?:survey\s*(?:no\.?|number|#)?|புல\s*எண்|சர்வே\s*எண்)\s*(\d+)", q)
        if srv_match:
            filters["search"] = srv_match.group(1)

        # Match crops (English + Tamil for all crops)
        for alias, canonical in CROP_ALIASES.items():
            if alias in q or alias in command:
                filters["crop"] = canonical
                break

        # Match disease / pest / risk / health / verification (English + Tamil)
        if any(w in q or w in command for w in ["disease", "infected", "affected", "நோய்", "பாதித்த", "பாதிப்பு"]):
            filters["disease"] = "Disease Detected"
        elif any(w in q or w in command for w in ["pest", "பூச்சி"]):
            filters["disease"] = "Pest Detected"

        if any(w in q or w in command for w in ["high-risk", "high risk", "high priority", "அபாய", "ஆபத்தான", "அதிக ஆபத்து"]):
            filters["priority"] = "HIGH"
        elif any(w in q or w in command for w in ["critical", "மோசமான", "நெருக்கடி"]):
            filters["health"] = "Critical"
        elif any(w in q or w in command for w in ["healthy", "நல்ல நிலை", "ஆரோக்கியமான"]):
            filters["health"] = "Healthy"
        elif any(w in q or w in command for w in ["moderate", "நடுத்தர"]):
            filters["health"] = "Moderate"

        if any(w in q or w in command for w in ["unverified", "not verified", "சரிபார்க்கப்படாத"]):
            filters["verification"] = "Not Verified"
        elif any(w in q or w in command for w in ["verification required", "pending", "நிலுவை"]):
            filters["verification"] = "Verification Required"
        elif any(w in q or w in command for w in ["verified", "சரிபார்க்கப்பட்ட"]):
            filters["verification"] = "Verified"

        return GISCommandIntent(action=action, filters=filters, heatmap_enabled=heatmap_enabled)

    def _groq_parse(
        self,
        command: str,
        active_filters: Dict[str, str],
        options: Dict[str, Any]
    ) -> Optional[GISCommandIntent]:
        groq_api_key = settings.GROQ_API_KEY
        if not groq_api_key:
            return None

        villages_flat = sorted({v for vs in options.get("villages_by_taluk", {}).values() for v in vs})
        system_prompt = (
            "You are a GIS command parser for the FarmWise AI Tamil Nadu Agriculture Admin Dashboard. "
            "Convert the officer's natural-language request into a strict JSON object with keys:\n"
            '- "action": one of ["apply_filters", "reset_filters", "zoom_village", "summarize", "toggle_heatmap"]\n'
            '- "filters": object containing ONLY keys from [district, taluk, village, village_code, crop, season, stage, health, verification, disease, priority, search]. '
            "Only include keys that the user explicitly wants to set or change; omit unchanged keys so contextual follow-ups preserve previous filters.\n"
            '- "heatmap_enabled": boolean or null\n'
            f"Valid districts: {options.get('districts', [])}\n"
            f"Valid villages: {villages_flat}\n"
            f"Valid crops: {options.get('crops', [])}\n"
            "Valid health: ['Healthy', 'Moderate', 'Critical', 'Health Data Unavailable']\n"
            "Valid disease: ['Disease Detected', 'Pest Detected', 'No Disease Detected', 'Diagnosis Pending']\n"
            "Valid verification: ['Verified', 'Not Verified', 'Verification Required', 'Rejected']\n"
            "Valid priority: ['HIGH', 'MEDIUM', 'LOW']\n"
            f"Current active filters: {json.dumps(active_filters)}\n"
            "Return ONLY valid JSON."
        )

        try:
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {groq_api_key}",
                    "Content-Type": "application/json"
                },
                json={
                    "model": "llama-3.3-70b-versatile",
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": command}
                    ],
                    "temperature": 0.0,
                    "response_format": {"type": "json_object"}
                },
                timeout=8.0
            )
            if resp.status_code == 200:
                content = resp.json()["choices"][0]["message"]["content"]
                parsed = json.loads(content)
                return GISCommandIntent(**parsed)
        except Exception as e:
            print(f"[WARN] Groq GIS parser fallback triggered: {e}")
        return None

    def handle_command(
        self,
        command: str,
        active_filters: Optional[Dict[str, str]] = None,
        history: Optional[List[Dict[str, str]]] = None,
        language: str = "en"
    ) -> Dict[str, Any]:
        crop_monitoring_service.initialize()
        options = crop_monitoring_service.get_filter_options()
        current_filters = self._default_filters()
        if active_filters:
            for k, v in active_filters.items():
                if k in current_filters and v is not None:
                    current_filters[k] = str(v)

        is_tamil = (language == "ta") or bool(re.search(r"[\u0B80-\u0BFF]", command))

        # 0. Check if this is a 38-district external/hybrid agricultural intelligence query
        q_low = command.lower()
        mentioned_districts = []
        for ta_d, en_d in TN_DISTRICT_TAMIL_MAP.items():
            if ta_d in command and en_d not in mentioned_districts:
                mentioned_districts.append(en_d)
        for d in TN_38_DISTRICTS:
            if d["district"].lower() in q_low and d["district"] not in mentioned_districts:
                mentioned_districts.append(d["district"])
        for alias in ["trichy", "tuticorin", "kanyakumari", "villupuram", "sivagangai", "thiruvarur", "kovai", "nellai"]:
            if alias in q_low:
                resolved = resolve_tn_district(alias)
                if resolved and resolved["district"] not in mentioned_districts:
                    mentioned_districts.append(resolved["district"])

        category_triggers = {
            "weather": ["weather", "rain", "rainfall", "forecast", "temperature", "humidity", "imd", "வானிலை", "மழை", "வெப்பநிலை"],
            "market_prices": ["price", "market", "mandi", "agmarknet", "compare", "rate", "விலை", "சந்தை", "ஒப்பிடு"],
            "soil": ["soil", "ph", "npk", "nitrogen", "organic carbon", "மண்", "மண்வளம்"],
            "crop_statistics": ["statistics", "stats", "production", "cultivation area", "புள்ளிவிவரம்", "உற்பத்தி"],
            "gis_layers": ["gis", "layer", "bhuvan", "tngis", "boundary", "watershed", "வரைபட", "அடுக்கு"],
            "crop_management": ["management", "recommendation", "fertilizer", "icar", "tnau", "பரிந்துரை", "உரம்", "மேலாண்மை"],
            "disease_reports": ["disease report", "outbreak", "disease in", "நோய் அறிக்கை"]
        }

        detected_cats = []
        for cat, kws in category_triggers.items():
            if any(kw in q_low or kw in command for kw in kws):
                detected_cats.append(cat)

        is_compare = len(mentioned_districts) >= 2 and ("compare" in q_low or "between" in q_low or "vs" in q_low or "ஒப்பிடு" in command)
        is_non_internal_district = any(
            d.lower() not in {"tenkasi", "thoothukudi"} for d in mentioned_districts
        )
        is_hybrid_intel_query = bool(
            mentioned_districts and (
                is_compare
                or is_non_internal_district
                or any(c in detected_cats for c in ["weather", "market_prices", "soil", "gis_layers", "crop_management"])
            )
        )

        if is_hybrid_intel_query:
            primary_dist = mentioned_districts[0]
            compare_list = mentioned_districts[1:] if len(mentioned_districts) > 1 else None
            cats_to_query = detected_cats or ["crop_statistics", "weather", "soil", "market_prices", "gis_layers"]

            # Extract optional crop name (English + Tamil)
            crop_for_query = None
            for alias, canonical in CROP_ALIASES.items():
                if alias in q_low or alias in command:
                    crop_for_query = canonical
                    break

            intel = district_data_service.query_district_intelligence(
                district=primary_dist,
                categories=cats_to_query,
                crop=crop_for_query,
                compare_districts=compare_list,
            )
            if intel.get("status") == "success":
                d_info = intel["district_info"]
                if is_tamil:
                    cat_ta = {
                        "weather": "வானிலை",
                        "market_prices": "சந்தை விலை",
                        "crop_statistics": "பயிர் புள்ளிவிவரம்",
                        "soil": "மண்வளம்",
                        "gis_layers": "GIS வரைபட அடுக்குகள்",
                        "crop_management": "பயிர் மேலாண்மை",
                        "disease_reports": "நோய் அறிக்கை"
                    }
                    lines = [f"{d_info['district']} மாவட்டம் – வேளாண் தகவல் ({d_info['agro_zone']}):"]
                    for cat_key, rec in intel["categories"].items():
                        label = cat_ta.get(cat_key, cat_key)
                        src = rec.get("source", "")
                        fresh = rec.get("freshness", "unavailable")
                        d_payload = rec.get("data", {})
                        if fresh == "unavailable":
                            lines.append(f"• {label}: தற்போது கிடைக்கவில்லை ({src}).")
                        elif cat_key == "weather":
                            lines.append(
                                f"• {label}: வெப்பநிலை {d_payload.get('temperature_c')}°C, ஈரப்பதம் {d_payload.get('humidity_pct')}%, "
                                f"மழை {d_payload.get('precipitation_mm')} mm ({d_payload.get('condition')}). ஆதாரம்: {src}."
                            )
                        elif cat_key == "market_prices":
                            if "markets" in d_payload:
                                m0 = d_payload["markets"][0]
                                lines.append(f"• {label}: {m0.get('commodity')} ({m0.get('market')}) விலை ₹{m0.get('modal_price')}. ஆதாரம்: {src}.")
                            else:
                                c_ta = CROP_TAMIL_NAMES.get(d_payload.get("commodity", ""), d_payload.get("commodity", ""))
                                lines.append(f"• {label}: {c_ta} சராசரி விலை {d_payload.get('modal_price')} ({d_payload.get('reference_market')}).")
                        elif cat_key == "crop_statistics":
                            lines.append(
                                f"• {label}: {d_payload.get('total_crop_records', d_payload.get('records_count', 0))} பதிவுகள் உள்ளன. ஆதாரம்: {src}."
                            )
                        elif cat_key == "soil":
                            lines.append(
                                f"• {label}: {d_payload.get('soil_type')}, கார-அமில நிலை (pH) {d_payload.get('ph')}. ஆதாரம்: {src}."
                            )
                        elif cat_key == "gis_layers":
                            avail_layers = [l["name"] for l in d_payload.get("layers", []) if l.get("available")]
                            lines.append(f"• {label}: {len(avail_layers)} வரைபட அடுக்குகள் கிடைக்கின்றன.")
                        elif cat_key == "crop_management":
                            c_ta = CROP_TAMIL_NAMES.get(d_payload.get("crop", ""), d_payload.get("crop", ""))
                            lines.append(f"• {label} ({c_ta}): TNAU மற்றும் ICAR பரிந்துரைகள் கிடைக்கின்றன.")
                        else:
                            lines.append(f"• {label}: தகவல் கிடைத்தது ({src}).")
                else:
                    lines = [f"{d_info['district']} – Agricultural Overview ({d_info['agro_zone']}):"]
                    for cat_key, rec in intel["categories"].items():
                        src = rec.get("source", "Unknown")
                        fresh = rec.get("freshness", "unavailable")
                        period = rec.get("data_period") or "N/A"
                        d_payload = rec.get("data", {})
                        if fresh == "unavailable":
                            lines.append(f"• {cat_key}: Unavailable — {rec.get('error_reason') or d_payload.get('message')} [Source: {src}]")
                        elif cat_key == "weather":
                            lines.append(
                                f"• weather: {d_payload.get('temperature_c')}°C, {d_payload.get('condition')}, "
                                f"Humidity {d_payload.get('humidity_pct')}%, Rain {d_payload.get('precipitation_mm')}mm "
                                f"[Source: {src}, {fresh}, {period}]"
                            )
                        elif cat_key == "market_prices":
                            if "markets" in d_payload:
                                m0 = d_payload["markets"][0]
                                lines.append(f"• market_prices: {m0.get('commodity')} @ {m0.get('market')} modal ₹{m0.get('modal_price')} [Source: {src}, {period}]")
                            else:
                                lines.append(f"• market_prices: {d_payload.get('commodity')} modal {d_payload.get('modal_price')} ({d_payload.get('reference_market')}) [Source: {src}, {fresh}]")
                        elif cat_key == "crop_statistics":
                            lines.append(
                                f"• crop_statistics: {d_payload.get('total_crop_records', d_payload.get('records_count', 0))} records "
                                f"[Source: {src}, {fresh}, {period}]"
                            )
                        elif cat_key == "soil":
                            lines.append(
                                f"• soil: {d_payload.get('soil_type')}, pH {d_payload.get('ph')} ({d_payload.get('ph_status')}) "
                                f"[Source: {src}, {fresh}]"
                            )
                        elif cat_key == "gis_layers":
                            avail_layers = [l["name"] for l in d_payload.get("layers", []) if l.get("available")]
                            lines.append(f"• gis_layers: {', '.join(avail_layers)} [Source: {src}, {fresh}]")
                        elif cat_key == "crop_management":
                            g_list = d_payload.get("guidelines", [])
                            g_titles = "; ".join(g.get("title", "") for g in g_list)
                            lines.append(f"• crop_management ({d_payload.get('crop')}): {g_titles} [Source: {src}, {period}]")
                        else:
                            lines.append(f"• {cat_key}: {d_payload} [Source: {src}, {fresh}]")

                for comp_name, comp_cats in intel.get("comparisons", {}).items():
                    for c_key, c_rec in comp_cats.items():
                        c_data = c_rec.get("data", {})
                        if c_rec.get("freshness") == "unavailable":
                            lines.append(f"• {comp_name} ({c_key}): Unavailable — {c_rec.get('error_reason')}")
                        elif c_key == "market_prices":
                            lines.append(f"• {comp_name} (market_prices): {c_data.get('modal_price') or c_data.get('markets', [{}])[0].get('modal_price')} [Source: {c_rec.get('source')}, {c_rec.get('freshness')}]")

                return {
                    "status": "success",
                    "action": "district_intelligence",
                    "parser": "hybrid-district-router",
                    "applied_filters": {**current_filters, "district": d_info["district"]},
                    "heatmap_enabled": None,
                    "map_center": [d_info["lat"], d_info["lon"]],
                    "reply": "\n".join(lines),
                    "district_intelligence": intel,
                    "stats": {}
                }

        # 1. Parse intent via Groq LLM, fallback to deterministic NLU
        intent = self._groq_parse(command, current_filters, options)
        parser_source = "groq-llm"
        if intent is None:
            intent = self._rule_based_parse(command, options)
            parser_source = "deterministic-nlu"

        # 2. Merge filters (preserving context for follow-ups unless reset)
        if intent.action == "reset_filters":
            merged_filters = self._default_filters()
        else:
            sanitized_delta = self._sanitize_filters(intent.filters, options)
            merged_filters = {**current_filters, **sanitized_delta}

        # 3. Query real backend statistics & map center using validated filters
        overview = crop_monitoring_service.get_overview_statistics(
            district=merged_filters.get("district"),
            taluk=merged_filters.get("taluk"),
            village=merged_filters.get("village"),
            village_code=merged_filters.get("village_code"),
            crop=merged_filters.get("crop"),
            season=merged_filters.get("season"),
            stage=merged_filters.get("stage"),
            health=merged_filters.get("health"),
            verification=merged_filters.get("verification"),
            disease=merged_filters.get("disease"),
            priority=merged_filters.get("priority"),
            search=merged_filters.get("search")
        )
        markers_meta = crop_monitoring_service.get_map_markers(
            district=merged_filters.get("district"),
            taluk=merged_filters.get("taluk"),
            village=merged_filters.get("village"),
            village_code=merged_filters.get("village_code"),
            crop=merged_filters.get("crop"),
            season=merged_filters.get("season"),
            stage=merged_filters.get("stage"),
            health=merged_filters.get("health"),
            verification=merged_filters.get("verification"),
            disease=merged_filters.get("disease"),
            priority=merged_filters.get("priority"),
            search=merged_filters.get("search"),
            limit=50
        )

        summary = overview.get("summary", {})
        total_records = summary.get("total_crop_records", 0)
        villages_covered = summary.get("villages_covered", 0)
        disease_count = summary.get("total_disease_detected", 0)
        high_risk = summary.get("total_high_priority", 0)
        healthy = summary.get("total_healthy", 0)
        unverified = summary.get("total_pending_verification", 0)

        active_desc_parts = [
            f"{k}: {v}" for k, v in merged_filters.items()
            if v and v != "ALL"
        ]
        filter_summary = ", ".join(active_desc_parts) if active_desc_parts else "all monitored parcels"
        filter_summary_ta = _to_tamil_filter_summary(merged_filters)

        if is_tamil:
            if intent.action == "reset_filters":
                reply = (
                    f"அனைத்து வரைபட வடிகட்டிகளும் நீக்கப்பட்டுவிட்டன. {villages_covered} கிராமங்களில் உள்ள "
                    f"{total_records} பயிர் பதிவுகள் காட்டப்படுகின்றன. ஆரோக்கியமானவை {healthy}, நோய் பாதித்தவை {disease_count}."
                )
            elif intent.action == "toggle_heatmap":
                state_str = "இயக்கப்பட்டது" if intent.heatmap_enabled is not False else "நிறுத்தப்பட்டது"
                reply = (
                    f"நோய் மற்றும் அபாய வெப்ப வரைபடம் {state_str}. தற்போது {total_records} நிலங்கள், "
                    f"நோய் பாதிப்பு {disease_count}, அதிக ஆபத்து {high_risk} காட்டப்படுகின்றன."
                )
            elif intent.action == "zoom_village":
                reply = (
                    f"வரைபடம் {filter_summary_ta} பகுதிக்கு நகர்த்தப்படுகிறது. {villages_covered} கிராமங்களில் "
                    f"{total_records} நிலங்கள் உள்ளன. நோய் பாதிப்பு {disease_count}, அதிக ஆபத்து {high_risk}."
                )
            else:
                reply = (
                    f"{filter_summary_ta} அடிப்படையில் {villages_covered} கிராமங்களில் {total_records} நிலங்கள் கண்டறியப்பட்டன. "
                    f"ஆரோக்கியமானவை {healthy}, நோய் பாதித்தவை {disease_count}, அதிக ஆபத்து {high_risk}, சரிபார்ப்பு நிலுவை {unverified}."
                )
        elif intent.action == "reset_filters":
            reply = (
                f"All GIS filters have been reset. Showing {total_records:,} crop records across "
                f"{villages_covered} villages ({healthy:,} healthy, {disease_count:,} disease-affected)."
            )
        elif intent.action == "toggle_heatmap":
            state_str = "enabled" if intent.heatmap_enabled is not False else "disabled"
            reply = (
                f"Disease and risk heatmap overlay {state_str}. Currently viewing {total_records:,} parcels "
                f"({disease_count:,} disease-detected, {high_risk:,} high-risk)."
            )
        elif intent.action == "zoom_village":
            reply = (
                f"Zooming map to {filter_summary}. Found {total_records:,} parcels across "
                f"{villages_covered} village(s), with {disease_count:,} disease-affected and {high_risk:,} high-risk."
            )
        else:
            reply = (
                f"Filtered GIS view for {filter_summary}: {total_records:,} matching parcels across "
                f"{villages_covered} village(s). Healthy: {healthy:,}, Disease-affected: {disease_count:,}, "
                f"High-risk: {high_risk:,}, Pending verification: {unverified:,}."
            )

        return {
            "status": "success",
            "action": intent.action,
            "parser": parser_source,
            "applied_filters": merged_filters,
            "heatmap_enabled": intent.heatmap_enabled,
            "map_center": markers_meta.get("center", [9.2463, 77.3798]),
            "reply": reply,
            "stats": {
                "total_records": total_records,
                "villages_covered": villages_covered,
                "healthy": healthy,
                "disease_detected": disease_count,
                "high_risk": high_risk,
                "pending_verification": unverified
            }
        }


gis_voice_agent = GISVoiceAgent()
