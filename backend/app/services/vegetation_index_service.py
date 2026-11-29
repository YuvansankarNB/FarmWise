import numpy as np
from typing import Any, Dict, Optional, Tuple


# Configurable crop-specific NDVI thresholds (not one universal threshold for every crop)
CROP_NDVI_THRESHOLDS: Dict[str, Dict[str, float]] = {
    "Rice (Paddy)": {"healthy_min": 0.55, "moderate_min": 0.38, "low_min": 0.22},
    "Banana": {"healthy_min": 0.60, "moderate_min": 0.42, "low_min": 0.25},
    "Sugarcane": {"healthy_min": 0.58, "moderate_min": 0.40, "low_min": 0.24},
    "Maize": {"healthy_min": 0.52, "moderate_min": 0.35, "low_min": 0.20},
    "Coconut": {"healthy_min": 0.50, "moderate_min": 0.35, "low_min": 0.20},
    "Groundnut": {"healthy_min": 0.48, "moderate_min": 0.32, "low_min": 0.18},
    "Diploid Cotton (Paruththi)": {"healthy_min": 0.48, "moderate_min": 0.32, "low_min": 0.18},
    "Sorghum": {"healthy_min": 0.45, "moderate_min": 0.30, "low_min": 0.18},
    "Default": {"healthy_min": 0.52, "moderate_min": 0.35, "low_min": 0.20},
}

# Sentinel-2 Scene Classification Layer (SCL) invalid/cloud classes:
# 0=NoData, 1=Saturated/Defective, 3=Cloud Shadow, 8=Cloud Medium Prob,
# 9=Cloud High Prob, 10=Thin Cirrus, 11=Snow/Ice
INVALID_SCL_CLASSES = {0, 1, 3, 8, 9, 10, 11}


def compute_ndvi_stats(
    b04_red: np.ndarray,
    b08_nir: np.ndarray,
    scl_mask: Optional[np.ndarray] = None,
    min_valid_pixels: int = 1,
) -> Dict[str, Any]:
    """
    Computes Sentinel-2 NDVI = (B08 - B04) / (B08 + B04) with SCL cloud masking
    and safe invalid-pixel / zero-denominator handling.
    """
    red = np.asarray(b04_red, dtype=np.float64)
    nir = np.asarray(b08_nir, dtype=np.float64)
    total_pixels = int(red.size)

    if total_pixels == 0 or red.shape != nir.shape:
        return {
            "valid": False,
            "reason": "Empty or mismatched raster band dimensions",
            "valid_pixel_count": 0,
            "total_pixel_count": total_pixels,
            "cloud_coverage_pct": None,
        }

    valid_mask = np.isfinite(red) & np.isfinite(nir) & ((nir + red) != 0.0) & (red >= 0) & (nir >= 0)

    cloud_pct = 0.0
    if scl_mask is not None:
        scl = np.asarray(scl_mask)
        if scl.shape == red.shape:
            cloud_or_invalid = np.isin(scl, list(INVALID_SCL_CLASSES))
            cloud_pct = round(float(np.sum(cloud_or_invalid) / total_pixels * 100.0), 2)
            valid_mask = valid_mask & (~cloud_or_invalid)

    valid_count = int(np.sum(valid_mask))
    if valid_count < min_valid_pixels:
        return {
            "valid": False,
            "reason": "Insufficient clear satellite observations after cloud masking",
            "valid_pixel_count": valid_count,
            "total_pixel_count": total_pixels,
            "cloud_coverage_pct": cloud_pct,
        }

    ndvi_vals = (nir[valid_mask] - red[valid_mask]) / (nir[valid_mask] + red[valid_mask])
    ndvi_vals = np.clip(ndvi_vals, -1.0, 1.0)

    veg_coverage_pct = round(float(np.sum(ndvi_vals >= 0.25) / valid_count * 100.0), 2)

    return {
        "valid": True,
        "mean_ndvi": round(float(np.mean(ndvi_vals)), 4),
        "min_ndvi": round(float(np.min(ndvi_vals)), 4),
        "max_ndvi": round(float(np.max(ndvi_vals)), 4),
        "vegetation_coverage_pct": veg_coverage_pct,
        "valid_pixel_count": valid_count,
        "total_pixel_count": total_pixels,
        "cloud_coverage_pct": cloud_pct,
    }


def compute_ndmi_stats(
    b08_nir: np.ndarray,
    b11_swir: np.ndarray,
    scl_mask: Optional[np.ndarray] = None,
    min_valid_pixels: int = 1,
) -> Dict[str, Any]:
    """
    Computes Sentinel-2 NDMI = (B08 - B11) / (B08 + B11) as a vegetation moisture-related indicator.
    """
    nir = np.asarray(b08_nir, dtype=np.float64)
    swir = np.asarray(b11_swir, dtype=np.float64)
    total_pixels = int(nir.size)

    if total_pixels == 0 or nir.shape != swir.shape:
        return {"valid": False, "reason": "Empty or mismatched raster band dimensions", "valid_pixel_count": 0}

    valid_mask = np.isfinite(nir) & np.isfinite(swir) & ((nir + swir) != 0.0) & (nir >= 0) & (swir >= 0)

    cloud_pct = 0.0
    if scl_mask is not None:
        scl = np.asarray(scl_mask)
        if scl.shape == nir.shape:
            cloud_or_invalid = np.isin(scl, list(INVALID_SCL_CLASSES))
            cloud_pct = round(float(np.sum(cloud_or_invalid) / total_pixels * 100.0), 2)
            valid_mask = valid_mask & (~cloud_or_invalid)

    valid_count = int(np.sum(valid_mask))
    if valid_count < min_valid_pixels:
        return {
            "valid": False,
            "reason": "Insufficient clear satellite observations after cloud masking",
            "valid_pixel_count": valid_count,
            "cloud_coverage_pct": cloud_pct,
        }

    ndmi_vals = (nir[valid_mask] - swir[valid_mask]) / (nir[valid_mask] + swir[valid_mask])
    ndmi_vals = np.clip(ndmi_vals, -1.0, 1.0)

    return {
        "valid": True,
        "mean_ndmi": round(float(np.mean(ndmi_vals)), 4),
        "min_ndmi": round(float(np.min(ndmi_vals)), 4),
        "max_ndmi": round(float(np.max(ndmi_vals)), 4),
        "valid_pixel_count": valid_count,
        "cloud_coverage_pct": cloud_pct,
    }


def classify_vegetation_health(
    mean_ndvi: Optional[float],
    crop_name: Optional[str] = None,
    cloud_coverage_pct: Optional[float] = None,
    max_cloud_pct: float = 40.0,
) -> Dict[str, Any]:
    """
    Classifies parcel vegetation health using crop-configurable NDVI thresholds.
    """
    if mean_ndvi is None or (cloud_coverage_pct is not None and cloud_coverage_pct > max_cloud_pct):
        return {
            "classification": "Insufficient Satellite Data",
            "thresholds_used": None,
            "reason": (
                f"Cloud coverage ({cloud_coverage_pct}%) exceeds {max_cloud_pct}% threshold."
                if cloud_coverage_pct is not None and cloud_coverage_pct > max_cloud_pct
                else "No valid NDVI observation available."
            ),
        }

    thresholds = CROP_NDVI_THRESHOLDS.get(crop_name or "", CROP_NDVI_THRESHOLDS["Default"])
    if mean_ndvi >= thresholds["healthy_min"]:
        label = "Healthy Vegetation"
    elif mean_ndvi >= thresholds["moderate_min"]:
        label = "Moderate Vegetation"
    elif mean_ndvi >= thresholds["low_min"]:
        label = "Low Vegetation"
    else:
        label = "Critical Vegetation"

    return {
        "classification": label,
        "thresholds_used": thresholds,
        "crop_calibrated": crop_name if crop_name in CROP_NDVI_THRESHOLDS else "Default",
    }
