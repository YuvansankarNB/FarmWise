from typing import Any, Dict


class IrrigationAdvisoryService:
    """
    Generates explainable, parcel-specific irrigation advisories in English & Tamil.
    Never prescribes exact litre/mm quantities without field soil moisture & irrigation efficiency data.
    """

    @staticmethod
    def generate_advisory(water_assessment: Dict[str, Any]) -> Dict[str, Any]:
        risk = water_assessment.get("risk_classification", "Insufficient Data")
        weather = water_assessment.get("weather", {})
        rain_7d = weather.get("recent_7d_rainfall_mm", 0)
        forecast_7d = weather.get("forecast_7d_rainfall_mm", 0)
        crop = water_assessment.get("crop_name") or "standing crop"
        stage = water_assessment.get("crop_stage") or "current stage"

        if risk == "Insufficient Data":
            return {
                "recommendation_en": "Insufficient weather or parcel data to assess water stress. Inspect field soil moisture manually.",
                "recommendation_ta": "நீர் அழுத்தத்தை மதிப்பிட போதுமான தரவு இல்லை. வயலின் மண் ஈரப்பதத்தை நேரடியாக ஆய்வு செய்யவும்.",
                "action_level": "manual_check",
            }

        if risk == "High Water Stress Risk":
            en = (
                f"Water stress indicators are elevated for {crop} ({stage}): recent 7-day rainfall is low ({rain_7d} mm) "
                f"with limited forecast rain ({forecast_7d} mm). Verify field soil moisture and inspect irrigation availability; "
                f"schedule irrigation based on crop stage and field conditions."
            )
            ta = (
                f"{crop} ({stage}) பயிருக்கு நீர் அழுத்த அறிகுறிகள் அதிகமாக உள்ளன (கடந்த 7 நாள் மழை {rain_7d} மி.மீ, "
                f"எதிர்வரும் மழை {forecast_7d} மி.மீ). வயலின் மண் ஈரப்பதத்தைச் சரிபார்த்து பயிர் நிலைக்கு ஏற்ப பாசனம் திட்டமிடவும்."
            )
            action = "inspect_and_irrigate"
        elif risk == "Moderate Water Stress Risk":
            en = (
                f"Moderate water stress risk detected for {crop} ({stage}). Recent rainfall ({rain_7d} mm) is below crop "
                f"evapotranspiration demand. Check root-zone moisture before scheduling supplemental irrigation."
            )
            ta = (
                f"{crop} ({stage}) பயிருக்கு மிதமான நீர் அழுத்தம் உள்ளது. வேர்ப் பகுதி மண் ஈரப்பதத்தைச் சரிபார்த்து "
                f"தேவைக்கேற்ப பாசனம் வழங்கவும்."
            )
            action = "monitor_closely"
        else:
            en = (
                f"Water stress risk is {risk.lower()} for {crop}. Recent rainfall ({rain_7d} mm) and forecast ({forecast_7d} mm) "
                f"are adequate; monitor upcoming rainfall before planning additional irrigation."
            )
            ta = (
                f"{crop} பயிருக்கு நீர் அழுத்த ஆபத்து குறைவாக உள்ளது. சமீபத்திய மழை ({rain_7d} மி.மீ) மற்றும் வானிலை "
                f"முன்னறிவிப்பைக் கண்காணித்து தேவையற்ற பாசனத்தைத் தவிர்க்கவும்."
            )
            action = "monitor"

        return {
            "recommendation_en": en,
            "recommendation_ta": ta,
            "action_level": action,
        }


irrigation_advisory_service = IrrigationAdvisoryService()
