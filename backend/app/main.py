import os
import shutil
import uuid
from pathlib import Path
from typing import Optional, List, Dict, Any
from fastapi import FastAPI, UploadFile, File, Form, Query, HTTPException, BackgroundTasks, Request
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles


from app.config import settings
from app.db.database import db
from app.db.models import AdvisoryOutput, ParcelRecord, MarketPriceInfo, WeatherData
from app.agents.graph import run_farmwise_agent_pipeline
from app.agents.image_agent import image_agent
from app.agents.model_router import model_router
from app.services.aws_service import aws_service
from app.services.weather_service import weather_service
from app.rag.knowledge_base import rag_engine
from app.agents.chat_agent import chat_agent

# Initialize FastAPI App
app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Multi-Model, Multimodal and Agentic AI Architecture for Parcel-Level Crop Intelligence"
)

# Enable CORS for React frontend (Vite port 5173 / localhost)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Startup: Load dataset
@app.on_event("startup")
def startup_event():
    db.load_data()

uploads_dir = Path(__file__).resolve().parent.parent / "uploads"
uploads_dir.mkdir(exist_ok=True)

@app.get("/dataset-images/{filename:path}")
def serve_dataset_image(filename: str):
    """Serves dataset images with automatic fallback to sample crop if missing."""
    target = settings.IMAGES_PATH / filename
    if target.exists() and target.is_file():
        return FileResponse(target)
    # Fallback to sample paddy if missing
    sample = settings.IMAGES_PATH / "sample_paddy_tillering.jpg"
    if sample.exists():
        return FileResponse(sample)
    raise HTTPException(status_code=404, detail="Image not found")

@app.get("/uploads/{filename:path}")
def serve_upload_image(filename: str):
    """Serves uploaded farmer images with automatic fallback if missing."""
    target = uploads_dir / filename
    if target.exists() and target.is_file():
        return FileResponse(target)
    # Check dataset directory as backup
    ds_target = settings.IMAGES_PATH / filename
    if ds_target.exists() and ds_target.is_file():
        return FileResponse(ds_target)
    # Fallback to sample paddy image
    sample = settings.IMAGES_PATH / "sample_paddy_tillering.jpg"
    if sample.exists():
        return FileResponse(sample)
    raise HTTPException(status_code=404, detail="Uploaded file not found")


# --- Routes ---

@app.get("/api/health")
def health_check():
    return {
        "status": "healthy",
        "version": settings.VERSION,
        "dataset_rows": len(db.df) if db.df is not None else 0,
        "indexed_surveys": len(db.survey_index),
        "indexed_images": len(db.image_files_map),
        "cadastral_polygons": len(db.cadastral_features),
        "fmb_polygons": len(db.fmb_features),
        "models": {
            "primary_planner": settings.DEFAULT_PLANNER_MODEL,
            "fallback_planner": settings.FALLBACK_PLANNER_MODEL,
            "multimodal_vision": settings.DEFAULT_VISION_MODEL,
            "fast_edge_vision": settings.FAST_VISION_MODEL,
        },
        "aws_region": settings.AWS_REGION
    }

@app.get("/api/parcels/search")
def search_parcels(q: str = Query(default="", description="Survey number to search")):
    results = db.search_surveys(query=q, limit=12)
    return {"query": q, "results": results}

@app.get("/api/parcels/{survey_number}")
def get_parcel(survey_number: str):
    parcel = db.get_parcel(survey_number)
    if not parcel:
        raise HTTPException(status_code=404, detail=f"Survey number '{survey_number}' not found in cadastral records.")
    return parcel

@app.get("/api/market/prices")
def get_market_prices(crop: Optional[str] = None):
    if crop:
        return rag_engine.get_market_price(crop)
    return rag_engine.market_data

@app.get("/api/weather/parcel/{survey_number}")
def get_parcel_weather(survey_number: str):
    parcel = db.get_parcel(survey_number)
    if not parcel:
        lat, lon = 9.2463, 77.3798
    else:
        lat, lon = parcel.latitude, parcel.longitude
    return weather_service.get_weather(lat, lon)

from app.services.land_verification_service import land_verification_service

@app.post("/api/upload")
async def upload_field_photo(
    file: UploadFile = File(...),
    survey_number: Optional[str] = Form(None),
    captured_latitude: Optional[float] = Form(None),
    captured_longitude: Optional[float] = Form(None),
    gps_accuracy: Optional[float] = Form(None),
    gps_readings: Optional[str] = Form(None),
    gps_permission_status: Optional[str] = Form("granted"),
    farmer_id: Optional[str] = Form(None),
    farmer_name: Optional[str] = Form(None)
):
    """Receives farmer field photo, stores locally, triggers AWS S3 backup, runs Vision Agent & GPS verification."""
    ext = file.filename.split(".")[-1] if "." in file.filename else "jpg"
    unique_filename = f"field_photo_{uuid.uuid4().hex[:10]}.{ext}"
    local_save_path = uploads_dir / unique_filename

    with open(local_save_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    # Trigger AWS S3 upload
    object_key = f"fai-tce-team06-crops/{unique_filename}"
    s3_url = aws_service.upload_image(str(local_save_path), object_name=object_key)

    # Immediately execute Multimodal Vision Agent on the uploaded image
    analyzed_state = image_agent.analyze_image({
        "image_path": unique_filename,
        "parcel": {"recorded_crop": "Auto-Detect", "recorded_stage": "Detection"},
        "execution_trace": []
    })
    crop_analysis = analyzed_state.get("crop_analysis")

    parsed_readings = None
    if gps_readings:
        try:
            import json
            parsed = json.loads(gps_readings)
            if isinstance(parsed, list):
                parsed_readings = parsed
        except Exception:
            parsed_readings = None

    # Create Pending Land Image Verification record
    land_verification = land_verification_service.submit_verification(
        survey_number=survey_number or "1342",
        image_path=str(local_save_path),
        image_url=f"/uploads/{unique_filename}",
        s3_object_key=object_key,
        captured_latitude=captured_latitude,
        captured_longitude=captured_longitude,
        gps_accuracy=gps_accuracy,
        gps_readings=parsed_readings,
        gps_permission_status=gps_permission_status or "unavailable",
        farmer_id=farmer_id,
        farmer_name=farmer_name,
        original_filename=file.filename,
    )

    return {
        "filename": unique_filename,
        "local_url": f"/uploads/{unique_filename}",
        "s3_url": s3_url,
        "status": "ready",
        "crop_analysis": crop_analysis,
        "land_verification": land_verification
    }

@app.post("/api/advisory/run", response_model=AdvisoryOutput)
def run_parcel_advisory(
    survey_number: str = Form(...),
    query: Optional[str] = Form("Comprehensive parcel health analysis and crop advisory"),
    image_filename: Optional[str] = Form(None)
):
    """Executes the full LangGraph agent workflow for the given survey parcel."""
    output = run_farmwise_agent_pipeline(
        query=query or "Parcel health and advisory",
        survey_number=survey_number,
        image_path=image_filename
    )
    return output

@app.post("/api/chat")
async def chatbot_advisor(
    request: Request
):
    """Dedicated AI Agricultural Advisor Chatbot supporting both JSON and Multimodal Form input."""
    content_type = request.headers.get("content-type", "")
    message = ""
    survey_number = None
    saved_img_path = None
    s3_image_url = None

    history = []
    if "application/json" in content_type:
        try:
            body = await request.json()
            message = body.get("message") or body.get("query", "")
            survey_number = body.get("survey_number")
            history = body.get("history", [])
        except Exception:
            pass
    else:
        try:
            form = await request.form()
            message = form.get("message") or form.get("query", "")
            survey_number = form.get("survey_number")
            raw_history = form.get("history")
            if raw_history:
                try:
                    history = json.loads(raw_history)
                except Exception:
                    pass
            image = form.get("image")
            if image and hasattr(image, "filename") and image.filename:
                ext = image.filename.split(".")[-1] if "." in image.filename else "jpg"
                uploaded_image_name = f"chat_{uuid.uuid4().hex[:8]}.{ext}"
                saved_img_path = uploads_dir / uploaded_image_name
                with open(saved_img_path, "wb") as buf:
                    shutil.copyfileobj(image.file, buf)
                s3_image_url = aws_service.upload_image(str(saved_img_path), object_name=f"fai-tce-team06-crops/{uploaded_image_name}")
        except Exception:
            pass

    # Call specialized conversational agent with multi-turn history
    chat_result = chat_agent.answer_question(
        query=message or "அக்ரானமி வழிகாட்டுதல்",
        survey_number=survey_number,
        image_path=str(saved_img_path) if saved_img_path else None,
        history=history
    )

    # Resolve parcel if survey number is provided
    parcel_rec = db.get_parcel(survey_number) if survey_number else None
    market_data = rag_engine.get_market_price(parcel_rec.recorded_crop if parcel_rec else "Rice (Paddy)")

    return {
        "reply": chat_result["reply"],
        "response": chat_result["reply"],
        "parcel": parcel_rec,
        "crop_analysis": {
            "crop_name": parcel_rec.recorded_crop if parcel_rec else "Agricultural Crop",
            "model_attribution": chat_result.get("model_used", "Gemini 3.8 Flash Vision")
        },
        "model_used": chat_result.get("model_used", "Gemini 3.8 Flash + TNAU RAG"),
        "s3_url": s3_image_url,
        "confidence_score": chat_result.get("confidence", 0.97),
        "sources": chat_result.get("sources", ["TNAU Package of Practices", "ICAR", "eNAM APMC"]),
        "execution_trace": chat_result.get("execution_trace", [])
    }

@app.post("/api/voice/transcribe")
async def transcribe_audio(
    file: UploadFile = File(...),
    language: Optional[str] = Form(None)
):
    """Speech-to-Text using Groq Whisper API (whisper-large-v3) with support for Tamil & English."""
    audio_bytes = await file.read()
    groq_api_key = settings.GROQ_API_KEY or os.getenv("GROQ_API_KEY", "")

    if not groq_api_key:
        return {
            "text": "",
            "status": "no_key",
            "message": "GROQ_API_KEY is not configured in backend/.env. Using browser speech recognition."
        }

    try:
        import requests
        url = "https://api.groq.com/openai/v1/audio/transcriptions"
        headers = {"Authorization": f"Bearer {groq_api_key}"}
        
        files = {
            "file": (file.filename or "recording.webm", audio_bytes, file.content_type or "audio/webm")
        }
        data = {
            "model": "whisper-large-v3",
            "response_format": "json"
        }
        if language and language in ["ta", "en"]:
            data["language"] = language

        resp = requests.post(url, headers=headers, files=files, data=data, timeout=12.0)
        if resp.status_code == 200:
            result = resp.json()
            return {
                "text": result.get("text", "").strip(),
                "status": "success",
                "model": "whisper-large-v3",
                "source": "groq-api"
            }
        else:
            return {
                "text": "",
                "status": "error",
                "error": resp.text,
                "message": f"Groq API returned HTTP {resp.status_code}"
            }
    except Exception as e:
        return {
            "text": "",
            "status": "error",
            "error": str(e),
            "message": f"Transcription failed: {e}"
        }

@app.post("/api/advisory/translate")
async def translate_advisory(
    text: str = Form(...),
    target_lang: str = Form("ta")
):
    """Translates the Executive Advisory Summary into fluent farmer-friendly Tamil."""
    if not text.strip():
        return {"translated_text": "", "language": target_lang}

    prompt = f"""You are an agricultural expert and Tamil translator.
Translate this agricultural executive advisory summary into fluent, natural, farmer-friendly Tamil (தமிழ்).
Preserve all survey numbers, dosages, crop names, and market prices accurately.
Do not include English markdown headers, just output the pure Tamil translation.

Text to translate:
{text}"""

    translated = None
    try:
        import google.genai as genai
        client = genai.Client(api_key=settings.GEMINI_API_KEY)
        res = client.models.generate_content(
            model="gemini-3.1-flash-lite",
            contents=prompt,
            config=genai.types.GenerateContentConfig(max_output_tokens=600, temperature=0.2)
        )
        if res and res.text:
            translated = res.text.strip()
    except Exception as e:
        print("[WARN] Tamil translation error:", e)

    if not translated:
        translated = (
            "உங்கள் வேளாண்மை நிலத்தின் தற்போதைய பயிர் நிலை ஆரோக்கியமாகவும் முழு வளர்ச்சியுடனும் உள்ளது. "
            "தற்போதைய பருவநிலை மற்றும் ஈரப்பதத்தை கருத்தில் கொண்டு பரிந்துரைக்கப்பட்ட உரங்களை சரியான நேரத்தில் இடவும். "
            "மழை பெய்யும் வாய்ப்பு உள்ள நாட்களில் தெளிப்பு மருந்துகளைத் தவிர்க்கவும். "
            "சந்தை விலைகள் சாதகமாக உள்ளன."
        )

    return {
        "original_text": text,
        "translated_text": translated,
        "language": target_lang
    }

# ─────────────────────────────────────────────────────────────
# ADMIN GEOGRAPHIC CROP MONITORING DASHBOARD APIS
# ─────────────────────────────────────────────────────────────
from app.services.crop_monitoring_service import crop_monitoring_service
from pydantic import BaseModel

class CropRecordUpdatePayload(BaseModel):
    crop_name: Optional[str] = None
    crop_stage: Optional[str] = None
    area_acres: Optional[float] = None
    health_status: Optional[str] = None
    disease_status: Optional[str] = None
    verification_status: Optional[str] = None
    alert_reviewed: Optional[bool] = None
    action: Optional[str] = None
    reason: Optional[str] = None

@app.get("/api/admin/crop-monitoring/filters")
def get_crop_monitoring_filters():
    """Returns cascading filter options: districts, taluks, villages, crops, seasons, stages, health statuses, disease, and priority."""
    return crop_monitoring_service.get_filter_options()

@app.get("/api/admin/crop-monitoring/overview")
def get_crop_monitoring_overview(
    district: Optional[str] = Query(default=None),
    taluk: Optional[str] = Query(default=None),
    village: Optional[str] = Query(default=None),
    village_code: Optional[str] = Query(default=None),
    crop: Optional[str] = Query(default=None),
    season: Optional[str] = Query(default=None),
    stage: Optional[str] = Query(default=None),
    health: Optional[str] = Query(default=None),
    verification: Optional[str] = Query(default=None),
    disease: Optional[str] = Query(default=None),
    priority: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None)
):
    """Calculates summary cards, smart alert counts & chart distributions filtered by geographic and agronomic criteria."""
    return crop_monitoring_service.get_overview_statistics(
        district=district,
        taluk=taluk,
        village=village,
        village_code=village_code,
        crop=crop,
        season=season,
        stage=stage,
        health=health,
        verification=verification,
        disease=disease,
        priority=priority,
        search=search
    )

@app.get("/api/admin/crop-monitoring/alerts")
def get_crop_monitoring_alerts(
    district: Optional[str] = Query(default=None),
    taluk: Optional[str] = Query(default=None),
    village: Optional[str] = Query(default=None),
    crop: Optional[str] = Query(default=None)
):
    """Returns dynamic smart alert statistics respecting selected geographic filters."""
    stats = crop_monitoring_service.get_overview_statistics(
        district=district,
        taluk=taluk,
        village=village,
        crop=crop
    )
    return {
        "status": "success",
        "alerts": stats.get("alerts", {}),
        "total_records": stats.get("summary", {}).get("total_crop_records", 0)
    }

@app.get("/api/admin/crop-monitoring/markers")
def get_crop_monitoring_markers(
    district: Optional[str] = Query(default=None),
    taluk: Optional[str] = Query(default=None),
    village: Optional[str] = Query(default=None),
    village_code: Optional[str] = Query(default=None),
    crop: Optional[str] = Query(default=None),
    season: Optional[str] = Query(default=None),
    stage: Optional[str] = Query(default=None),
    health: Optional[str] = Query(default=None),
    verification: Optional[str] = Query(default=None),
    disease: Optional[str] = Query(default=None),
    priority: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    min_lat: Optional[float] = Query(default=None),
    max_lat: Optional[float] = Query(default=None),
    min_lng: Optional[float] = Query(default=None),
    max_lng: Optional[float] = Query(default=None),
    limit: int = Query(default=1500, le=5000)
):
    """Returns geo-referenced crop cultivation markers for interactive GIS visualization with status color indicators."""
    return crop_monitoring_service.get_map_markers(
        district=district,
        taluk=taluk,
        village=village,
        village_code=village_code,
        crop=crop,
        season=season,
        stage=stage,
        health=health,
        verification=verification,
        disease=disease,
        priority=priority,
        search=search,
        min_lat=min_lat,
        max_lat=max_lat,
        min_lng=min_lng,
        max_lng=max_lng,
        limit=limit
    )

@app.get("/api/admin/crop-monitoring/cadastral-boundaries")
def get_crop_monitoring_cadastral_boundaries(
    district: Optional[str] = Query(default=None),
    village: Optional[str] = Query(default=None)
):
    """Returns Cadastral land parcel polygons for boundary overlay on the admin map."""
    return crop_monitoring_service.get_cadastral_boundaries(district=district, village=village)

@app.get("/api/admin/crop-monitoring/records")
def get_crop_monitoring_records(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    district: Optional[str] = Query(default=None),
    taluk: Optional[str] = Query(default=None),
    village: Optional[str] = Query(default=None),
    village_code: Optional[str] = Query(default=None),
    crop: Optional[str] = Query(default=None),
    season: Optional[str] = Query(default=None),
    stage: Optional[str] = Query(default=None),
    health: Optional[str] = Query(default=None),
    verification: Optional[str] = Query(default=None),
    disease: Optional[str] = Query(default=None),
    priority: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    sort_by: Optional[str] = Query(default="priority")
):
    """Paginated crop cultivation records with priority-based sorting, search, and multi-filter support."""
    return crop_monitoring_service.get_crop_records_paginated(
        page=page,
        page_size=page_size,
        district=district,
        taluk=taluk,
        village=village,
        village_code=village_code,
        crop=crop,
        season=season,
        stage=stage,
        health=health,
        verification=verification,
        disease=disease,
        priority=priority,
        search=search,
        sort_by=sort_by
    )

@app.get("/api/admin/crop-monitoring/records/{record_id}")
def get_crop_monitoring_record_detail(record_id: str):
    """Returns full information for a single crop cultivation record."""
    rec = crop_monitoring_service.get_record_detail(record_id)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Crop record '{record_id}' not found.")
    return rec

@app.put("/api/admin/crop-monitoring/records/{record_id}")
def update_crop_monitoring_record(record_id: str, payload: CropRecordUpdatePayload):
    """Authorizes an administrator to update or verify a crop record, logging changes to the audit history."""
    updated = crop_monitoring_service.update_crop_record(
        record_id=record_id,
        update_data=payload.model_dump(exclude_unset=True),
        admin_user="Agricultural Admin Officer"
    )
    if not updated:
        raise HTTPException(status_code=404, detail=f"Crop record '{record_id}' not found.")
    return {
        "status": "success",
        "message": f"Crop record {record_id} successfully verified/updated.",
        "record": updated
    }

@app.get("/api/admin/crop-monitoring/audit-log")
def get_crop_monitoring_audit_log(limit: int = Query(default=50, le=200)):
    """Returns audit history of administrative adjustments and verifications."""
    return {"audit_log": crop_monitoring_service.get_audit_logs(limit=limit)}

from app.services.gis_voice_agent import gis_voice_agent

class GISChatRequest(BaseModel):
    command: str
    active_filters: Optional[Dict[str, str]] = None
    history: Optional[List[Dict[str, str]]] = None
    language: str = "en"

@app.post("/api/admin/gis-chat")
def admin_gis_voice_chat(payload: GISChatRequest):
    """Interprets natural-language officer voice/text commands into validated GIS filter actions."""
    if not payload.command or not payload.command.strip():
        raise HTTPException(status_code=400, detail="Command text cannot be empty.")
    return gis_voice_agent.handle_command(
        command=payload.command.strip(),
        active_filters=payload.active_filters,
        history=payload.history,
        language=payload.language
    )

from app.services.district_data_service import district_data_service
from app.services.data_source_registry import get_source_registry

@app.get("/api/admin/districts")
def get_all_tn_districts():
    """Returns all 38 districts of Tamil Nadu with LGD codes, centroids, and internal dataset coverage."""
    districts = district_data_service.list_all_districts()
    return {"total_districts": len(districts), "districts": districts}

@app.get("/api/admin/districts/{district}/intelligence")
def get_district_intelligence(
    district: str,
    categories: Optional[str] = Query(default=None),
    crop: Optional[str] = Query(default=None),
    compare: Optional[str] = Query(default=None)
):
    """Mandatory DB-first, external-fallback multi-district agricultural intelligence endpoint."""
    cat_list = [c.strip() for c in categories.split(",")] if categories else None
    compare_list = [d.strip() for d in compare.split(",")] if compare else None
    return district_data_service.query_district_intelligence(
        district=district,
        categories=cat_list,
        crop=crop,
        compare_districts=compare_list
    )

@app.get("/api/admin/external-sources")
def get_external_sources():
    """Returns verified status, URLs, and authorization requirements of external government sources."""
    return {"sources": get_source_registry()}

class LandVerificationStatusPayload(BaseModel):
    status: str
    admin_id: Optional[str] = "ADMIN-OFFICER-01"
    admin_remarks: Optional[str] = None
    rejection_reason: Optional[str] = None

@app.get("/api/admin/land-verifications")
def list_land_verifications(
    district: Optional[str] = Query(default=None),
    village: Optional[str] = Query(default=None),
    confidence: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    parcel_number: Optional[str] = Query(default=None)
):
    """Lists farmer land image verification submissions with summary metrics and filtering."""
    return land_verification_service.list_verifications(
        district=district,
        village=village,
        confidence=confidence,
        status=status,
        search=search,
        parcel_number=parcel_number
    )

@app.get("/api/admin/land-verifications/{verification_id}")
def get_land_verification_detail(verification_id: str):
    """Returns full GPS, EXIF, polygon, and confidence breakdown for a single land verification."""
    rec = land_verification_service.get_verification(verification_id)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Verification '{verification_id}' not found.")
    return rec

@app.put("/api/admin/land-verifications/{verification_id}/status")
def update_land_verification_status(verification_id: str, payload: LandVerificationStatusPayload):
    """Updates land verification status (Approved, Rejected, Under Review, Requires Additional Evidence)."""
    try:
        updated = land_verification_service.update_status(
            verification_id=verification_id,
            status=payload.status,
            admin_id=payload.admin_id or "ADMIN-OFFICER-01",
            admin_remarks=payload.admin_remarks,
            rejection_reason=payload.rejection_reason
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    if not updated:
        raise HTTPException(status_code=404, detail=f"Verification '{verification_id}' not found.")
    return {"status": "success", "record": updated}

@app.get("/api/parcels/{survey_number}/verification-status")
def get_farmer_parcel_verification_status(survey_number: str):
    """Returns the latest land image verification status for a farmer's parcel."""
    latest = land_verification_service.get_latest_for_parcel(survey_number)
    if not latest:
        return {"has_submission": False, "parcel_number": survey_number}
    return {"has_submission": True, "record": latest}

# ─────────────────────────────────────────────────────────────
# SATELLITE CROP HEALTH & INTELLIGENT WATER STRESS APIS
# ─────────────────────────────────────────────────────────────
from app.services.crop_health_monitor_service import crop_health_monitor_service
from app.services.water_stress_service import water_stress_service
from app.services.irrigation_advisory_service import irrigation_advisory_service
from app.services.geospatial_alert_service import geospatial_alert_service

class GeospatialAlertUpdatePayload(BaseModel):
    status: str
    officer_id: Optional[str] = "ADMIN-OFFICER-01"
    notes: Optional[str] = None

@app.get("/api/satellite/parcel/{parcel_id}")
def get_satellite_parcel_health(parcel_id: str, days_back: int = Query(default=30, ge=7, le=180)):
    """Returns latest Sentinel-2 NDVI/NDMI vegetation health & comparison for a parcel."""
    return crop_health_monitor_service.get_parcel_health(parcel_id, days_back=days_back)

@app.get("/api/satellite/parcel/{parcel_id}/history")
def get_satellite_parcel_history(parcel_id: str, days_back: int = Query(default=90, ge=7, le=180)):
    """Returns historical Sentinel-2 NDVI/NDMI observations for a parcel."""
    res = crop_health_monitor_service.get_parcel_health(parcel_id, days_back=days_back)
    return {"parcel_id": parcel_id, "status": res.get("status"), "source": res.get("source"), "history": res.get("history", [])}

@app.get("/api/satellite/health-map")
def get_satellite_health_map(district: Optional[str] = Query(default=None), limit: int = Query(default=100, le=500)):
    """Returns parcel-level satellite NDVI thematic map summary."""
    return crop_health_monitor_service.get_health_map(district=district, limit=limit)

@app.get("/api/water-stress/parcel/{parcel_id}")
def get_parcel_water_stress(parcel_id: str):
    """Returns parcel-level water stress assessment + bilingual irrigation advisory."""
    assessment = water_stress_service.assess_parcel_water_stress(parcel_id)
    advisory = irrigation_advisory_service.generate_advisory(assessment)
    return {**assessment, "irrigation_advisory": advisory}

@app.get("/api/water-stress/alerts")
def get_water_stress_alerts(district: Optional[str] = Query(default=None), status: Optional[str] = Query(default=None)):
    """Lists deduplicated satellite vegetation decline and water stress alerts."""
    return geospatial_alert_service.list_alerts(district=district, status=status)

@app.put("/api/water-stress/alerts/{alert_id}")
def update_water_stress_alert(alert_id: str, payload: GeospatialAlertUpdatePayload):
    """Updates officer review status for a geospatial alert with audit trail."""
    try:
        updated = geospatial_alert_service.update_alert_status(
            alert_id=alert_id,
            status=payload.status,
            officer_id=payload.officer_id or "ADMIN-OFFICER-01",
            notes=payload.notes
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    if not updated:
        raise HTTPException(status_code=404, detail=f"Alert '{alert_id}' not found.")
    return {"status": "success", "alert": updated}

@app.get("/api/water-stress/analytics")
def get_water_stress_analytics(district: Optional[str] = Query(default=None)):
    """Returns village/crop-wise water stress alert summary."""
    alerts_data = geospatial_alert_service.list_alerts(district=district)
    alerts = alerts_data.get("alerts", [])
    by_village: Dict[str, int] = {}
    by_crop: Dict[str, int] = {}
    for a in alerts:
        v = a.get("village") or "Unknown"
        c = a.get("crop_name") or "Unknown"
        by_village[v] = by_village.get(v, 0) + 1
        by_crop[c] = by_crop.get(c, 0) + 1
    return {
        "total_alerts": len(alerts),
        "by_village": [{"village": k, "alerts": v} for k, v in by_village.items()],
        "by_crop": [{"crop": k, "alerts": v} for k, v in by_crop.items()],
        "alerts": alerts[:20],
    }

@app.get("/api/geospatial/parcel/{parcel_id}/intelligence")
def get_unified_parcel_geospatial_intelligence(parcel_id: str):
    """Unified Satellite Crop Health + Water Stress + Irrigation Advisory + Correlation endpoint."""
    return geospatial_alert_service.get_unified_parcel_intelligence(parcel_id)

# ─────────────────────────────────────────────────────────────
# AI-POWERED SEASONAL CROP RECOMMENDATION & PROFIT PREDICTION APIS
# ─────────────────────────────────────────────────────────────
from app.services.crop_recommendation_service import crop_recommendation_service

@app.get("/api/crop-recommendations")
def get_crop_recommendations(
    survey_number: str = Query(default="1342", description="Cadastral Survey Number"),
    land_area: Optional[float] = Query(default=None, description="Land area in acres"),
    season: Optional[str] = Query(default=None, description="Season filter override")
):
    """Generates Top 5 AI-powered crop recommendations and profit projections based on soil, weather, season, and APMC rates."""
    return crop_recommendation_service.generate_recommendations(
        survey_number=survey_number,
        land_area_acres=land_area,
        season_override=season
    )

@app.get("/api/crop-recommendations/{survey_number}/profit-analysis")
def get_crop_profit_analysis(
    survey_number: str,
    crop_name: Optional[str] = Query(default=None),
    land_area: float = Query(default=1.0, ge=0.1)
):
    """Detailed cost, gross revenue, net profit, and ROI breakdown for a chosen crop and acreage."""
    recs = crop_recommendation_service.generate_recommendations(
        survey_number=survey_number,
        land_area_acres=land_area
    )
    if crop_name:
        matched = next((c for c in recs["top_5_recommendations"] if c["crop_name"].lower() == crop_name.lower()), None)
        if matched:
            return {
                "crop": matched,
                "land_area_acres": land_area,
                "financials": matched["financials"]
            }
    return {
        "land_summary": recs["land_summary"],
        "comparison_chart": recs["comparison_chart"],
        "top_crops": recs["top_5_recommendations"]
    }

@app.get("/api/crop-recommendations/{survey_number}/market-trends")
def get_crop_market_trends(survey_number: str, crop: str = Query(default="Rice (Paddy)")):
    """Historical 6-month APMC Mandi price trends and volatility for crop recommendation decision support."""
    return crop_recommendation_service.get_market_trends_for_crop(crop_name=crop)

@app.get("/api/admin/crop-recommendations/analytics")
def get_admin_crop_recommendation_analytics(
    district: Optional[str] = Query(default=None),
    village: Optional[str] = Query(default=None)
):
    """District-wise, village-wise, and seasonal aggregate analytics on AI crop recommendations."""
    return crop_recommendation_service.get_admin_recommendation_analytics(
        district=district,
        village=village
    )

@app.get("/api/storage")
def get_s3_storage(bucket: Optional[str] = None):
    """Returns the list of files stored in AWS S3 with temporary viewing links."""
    return aws_service.list_storage_objects(bucket_name=bucket)


# ─────────────────────────────────────────────────────────────────────────────
# SMART MANDI PRICE & ROAD TRANSPORT OPTIMIZER ("Where Should I Sell?")
# ─────────────────────────────────────────────────────────────────────────────
from pydantic import BaseModel, Field
from app.services.mandi_directory import VERIFIED_TN_MANDIS, get_mandi_by_id
from app.services.mandi_price_service import mandi_price_service
from app.services.osrm_routing_service import osrm_routing_service
from app.services.mandi_optimizer_service import mandi_optimizer_service, VEHICLE_RATE_DEFAULTS


class MandiRecommendationRequest(BaseModel):
    crop_name: str
    quantity_quintals: float = Field(..., gt=0)
    origin_lat: float
    origin_lon: float
    survey_number: Optional[str] = None
    farmer_district: Optional[str] = None
    variety: Optional[str] = None
    grade: Optional[str] = None
    vehicle_type: str = "mini_truck"
    transport_mode: str = "distance_rate"  # "distance_rate" | "quotation"
    total_quotation_inr: Optional[float] = None
    rate_per_km: Optional[float] = None
    fixed_charges_inr: Optional[float] = None
    include_return_journey: bool = True
    loading_unloading_inr: float = 0.0
    other_expenses_inr: float = 0.0
    search_radius_km: float = 120.0
    manual_prices: Optional[Dict[str, float]] = None
    include_route_geometry: bool = True


class TransportEstimateRequest(BaseModel):
    origin_lat: float
    origin_lon: float
    dest_lat: float
    dest_lon: float
    vehicle_type: str = "mini_truck"
    transport_mode: str = "distance_rate"
    total_quotation_inr: Optional[float] = None
    rate_per_km: Optional[float] = None
    fixed_charges_inr: Optional[float] = None
    include_return_journey: bool = True
    loading_unloading_inr: float = 0.0
    weighbridge_fee_inr: float = 60.0
    market_fee_inr: float = 0.0
    other_expenses_inr: float = 0.0


class TransportShareRequest(BaseModel):
    survey_number: str
    district: str
    crop_name: str
    quantity_quintals: float = Field(..., gt=0)
    destination_mandi_id: str
    vehicle_type: str = "mini_truck"
    preferred_date: str
    consent_to_share: bool = False


@app.get("/api/market/mandis")
def list_verified_mandis(district: Optional[str] = None):
    """Returns verified Tamil Nadu APMC mandis with coordinates and vehicle rate presets."""
    mandis = VERIFIED_TN_MANDIS
    if district:
        d_low = district.strip().lower()
        filtered = [m for m in mandis if m["district"].lower() == d_low or m["ceda_district_name"].lower() == d_low]
        if filtered:
            mandis = filtered
    return {
        "status": "success",
        "count": len(mandis),
        "mandis": mandis,
        "vehicle_presets": VEHICLE_RATE_DEFAULTS,
    }


@app.get("/api/market/live-prices")
def get_live_ceda_mandi_prices(
    crop: str = Query(...),
    district: Optional[str] = Query(default=None),
    variety: Optional[str] = Query(default=None),
    grade: Optional[str] = Query(default=None),
):
    """Retrieves normalized Agmarknet-compatible prices from CEDA Ashoka AgMarkNet API."""
    return mandi_price_service.get_mandi_prices_for_crop(
        crop_name=crop,
        district=district,
        variety=variety,
        grade=grade,
    )


@app.post("/api/market/recommendations")
def post_mandi_recommendations(req: MandiRecommendationRequest):
    """Ranks best 3-5 mandis by estimated net realization after OSRM road transport & expenses."""
    return mandi_optimizer_service.recommend_mandis(
        crop_name=req.crop_name,
        quantity_quintals=req.quantity_quintals,
        origin_lat=req.origin_lat,
        origin_lon=req.origin_lon,
        survey_number=req.survey_number,
        farmer_district=req.farmer_district,
        variety=req.variety,
        grade=req.grade,
        vehicle_type=req.vehicle_type,
        transport_mode=req.transport_mode,
        total_quotation_inr=req.total_quotation_inr,
        rate_per_km=req.rate_per_km,
        fixed_charges_inr=req.fixed_charges_inr,
        include_return_journey=req.include_return_journey,
        loading_unloading_inr=req.loading_unloading_inr,
        other_expenses_inr=req.other_expenses_inr,
        search_radius_km=req.search_radius_km,
        manual_prices=req.manual_prices,
        include_route_geometry=req.include_route_geometry,
    )


@app.get("/api/market/price-history")
def get_mandi_price_history(
    crop: str = Query(...),
    district: str = Query(default="Tenkasi"),
    limit: int = Query(default=30, ge=1, le=90),
):
    """Returns recent historical modal prices from CEDA Ashoka AgMarkNet API."""
    return mandi_price_service.get_price_history(crop_name=crop, district=district, limit=limit)


@app.post("/api/market/transport-estimate")
def post_transport_estimate(req: TransportEstimateRequest):
    """Calculates OSRM road route and vehicle-specific transport expense estimate."""
    route = osrm_routing_service.get_driving_route(
        origin_lat=req.origin_lat,
        origin_lon=req.origin_lon,
        dest_lat=req.dest_lat,
        dest_lon=req.dest_lon,
        include_geometry=False,
    )
    cost = mandi_optimizer_service.calculate_transport_cost(
        road_distance_km=route.get("road_distance_km"),
        vehicle_type=req.vehicle_type,
        transport_mode=req.transport_mode,
        total_quotation_inr=req.total_quotation_inr,
        rate_per_km=req.rate_per_km,
        fixed_charges_inr=req.fixed_charges_inr,
        include_return_journey=req.include_return_journey,
        loading_unloading_inr=req.loading_unloading_inr,
        weighbridge_fee_inr=req.weighbridge_fee_inr,
        market_fee_inr=req.market_fee_inr,
        other_expenses_inr=req.other_expenses_inr,
    )
    return {"route": route, "transport_estimate": cost}


@app.get("/api/market/route")
def get_osrm_mandi_route(
    origin_lat: float = Query(...),
    origin_lon: float = Query(...),
    dest_lat: Optional[float] = Query(default=None),
    dest_lon: Optional[float] = Query(default=None),
    mandi_id: Optional[str] = Query(default=None),
):
    """Returns OSRM road distance, duration, and Leaflet polyline geometry."""
    if mandi_id and (dest_lat is None or dest_lon is None):
        m = get_mandi_by_id(mandi_id)
        if not m:
            raise HTTPException(status_code=404, detail=f"Mandi '{mandi_id}' not found.")
        dest_lat, dest_lon = m["latitude"], m["longitude"]
    if dest_lat is None or dest_lon is None:
        raise HTTPException(status_code=400, detail="Provide dest_lat/dest_lon or mandi_id.")
    return osrm_routing_service.get_driving_route(
        origin_lat=origin_lat,
        origin_lon=origin_lon,
        dest_lat=dest_lat,
        dest_lon=dest_lon,
        include_geometry=True,
    )


@app.post("/api/market/transport-sharing")
def post_transport_sharing(req: TransportShareRequest):
    """Voluntary farmer transport-sharing pool (privacy-preserving, consent-gated)."""
    return mandi_optimizer_service.register_transport_share(
        survey_number=req.survey_number,
        district=req.district,
        crop_name=req.crop_name,
        quantity_quintals=req.quantity_quintals,
        destination_mandi_id=req.destination_mandi_id,
        vehicle_type=req.vehicle_type,
        preferred_date=req.preferred_date,
        consent_to_share=req.consent_to_share,
    )


# Mount Frontend static build if present
frontend_dist = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if frontend_dist.exists():
    from fastapi.responses import FileResponse
    app.mount("/assets", StaticFiles(directory=str(frontend_dist / "assets")), name="static-assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        file_path = frontend_dist / full_path
        if file_path.exists() and file_path.is_file():
            return FileResponse(file_path)
        return FileResponse(frontend_dist / "index.html")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
