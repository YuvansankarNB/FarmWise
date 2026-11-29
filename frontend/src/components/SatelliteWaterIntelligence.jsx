import React, { useState, useEffect } from 'react';
import { Satellite, Droplets, AlertTriangle, CheckCircle2, CloudRain, Thermometer, Loader2 } from 'lucide-react';
import { ResponsiveContainer, LineChart, Line, BarChart, Bar, XAxis, YAxis, Tooltip } from 'recharts';
import { api } from '../services/api';

export default function SatelliteWaterIntelligence({ parcel, lang = 'en' }) {
  const [intel, setIntel] = useState(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let mounted = true;
    const sNo = parcel?.survey_number;
    if (!sNo) return;
    setLoading(true);
    api.getUnifiedGeospatialIntelligence(sNo).then((res) => {
      if (mounted) {
        setIntel(res);
        setLoading(false);
      }
    });
    return () => { mounted = false; };
  }, [parcel?.survey_number]);

  if (!parcel) return null;

  const sat = intel?.satellite_health || {};
  const water = intel?.water_stress || {};
  const adv = intel?.irrigation_advisory || {};
  const weather = water?.weather || {};
  const risk = water?.risk_classification || 'Loading...';

  const riskBadgeClass =
    risk.includes('High')
      ? 'bg-rose-100 text-rose-800 border-rose-300'
      : risk.includes('Moderate')
      ? 'bg-amber-100 text-amber-800 border-amber-300'
      : risk.includes('Low') || risk === 'Normal'
      ? 'bg-emerald-100 text-emerald-800 border-emerald-300'
      : 'bg-slate-100 text-slate-700 border-slate-300';

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
      {/* MODULE 1: Satellite Crop Health Monitor */}
      <div className="bg-white rounded-3xl p-6 border border-slate-200 shadow-sm space-y-4">
        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-indigo-100 text-indigo-800 flex items-center justify-center">
              <Satellite className="w-4 h-4 text-indigo-700" />
            </div>
            <div>
              <h3 className="font-bold text-slate-900 text-base">
                {lang === 'ta' ? 'செயற்கைக்கோள் பயிர் ஆரோக்கியம்' : 'Satellite Crop Health Monitor'}
              </h3>
              <p className="text-xs text-slate-500">
                Microsoft Planetary Computer • Sentinel-2 L2A (NDVI / NDMI) • Survey #{parcel.survey_number}
              </p>
            </div>
          </div>
          <span className="text-[11px] font-bold px-2.5 py-1 rounded-full bg-slate-100 text-slate-700">
            {sat.data_freshness || 'checking'}
          </span>
        </div>

        {loading ? (
          <div className="py-8 flex items-center justify-center gap-2 text-xs text-slate-500">
            <Loader2 className="w-4 h-4 animate-spin text-indigo-600" />
            <span>Checking Sentinel-2 observations...</span>
          </div>
        ) : sat.status === 'unavailable' || !sat.current_observation ? (
          <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200 text-xs text-slate-700 space-y-1.5">
            <p className="font-bold text-slate-900">
              {sat.message || 'Satellite data currently unavailable.'}
            </p>
            <p className="text-slate-500">
              Source: {sat.source || 'Microsoft Planetary Computer (Sentinel-2 L2A)'} • Parcel Area: {sat.parcel_area_sqm ? `${sat.parcel_area_sqm} m²` : 'Centroid'}
            </p>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
              <div className="p-3 rounded-2xl bg-indigo-50 border border-indigo-100">
                <span className="text-[10px] uppercase font-bold text-indigo-700 block">Current NDVI</span>
                <span className="text-lg font-black text-indigo-950 font-mono">{sat.current_observation.mean_ndvi}</span>
              </div>
              <div className="p-3 rounded-2xl bg-sky-50 border border-sky-100">
                <span className="text-[10px] uppercase font-bold text-sky-700 block">Current NDMI</span>
                <span className="text-lg font-black text-sky-950 font-mono">{sat.current_observation.mean_ndmi ?? 'N/A'}</span>
              </div>
              <div className="p-3 rounded-2xl bg-slate-50 border border-slate-200">
                <span className="text-[10px] uppercase font-bold text-slate-500 block">Health Status</span>
                <span className="text-xs font-bold text-slate-900">{sat.health_classification}</span>
              </div>
              <div className="p-3 rounded-2xl bg-slate-50 border border-slate-200">
                <span className="text-[10px] uppercase font-bold text-slate-500 block">Cloud / Valid</span>
                <span className="text-xs font-mono text-slate-800">
                  {sat.current_observation.cloud_coverage_pct}% • {sat.current_observation.valid_pixel_pct ?? 100}%
                </span>
                <span className="text-[10px] text-slate-400 block">{sat.current_observation.observation_date}</span>
              </div>
            </div>
            {sat.comparison?.trend && sat.comparison.trend !== 'Insufficient Satellite Data' && (
              <p className="text-xs text-slate-600">
                Historical Trend: <b className="text-slate-900">{sat.comparison.trend}</b>
                {sat.comparison.ndvi_change != null ? ` (${sat.comparison.ndvi_change >= 0 ? '+' : ''}${sat.comparison.ndvi_change})` : ''}
              </p>
            )}
            {sat.history?.length > 0 && (
              <div className="h-44 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={[...sat.history].reverse()}>
                    <XAxis dataKey="observation_date" tick={{ fontSize: 10 }} />
                    <YAxis domain={[-0.2, 1]} tick={{ fontSize: 10 }} />
                    <Tooltip />
                    <Line type="monotone" dataKey="mean_ndvi" name="NDVI" stroke="#4f46e5" strokeWidth={2} dot={{ r: 3 }} />
                    <Line type="monotone" dataKey="mean_ndmi" name="NDMI" stroke="#0284c7" strokeWidth={2} dot={{ r: 3 }} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            )}
          </div>
        )}
      </div>

      {/* MODULE 2: Smart Water Intelligence */}
      <div className="bg-white rounded-3xl p-6 border border-slate-200 shadow-sm space-y-4">
        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-sky-100 text-sky-800 flex items-center justify-center">
              <Droplets className="w-4 h-4 text-sky-700" />
            </div>
            <div>
              <h3 className="font-bold text-slate-900 text-base">
                {lang === 'ta' ? 'ஸ்மார்ட் நீர் அழுத்த அறிவு' : 'Smart Water Intelligence'}
              </h3>
              <p className="text-xs text-slate-500">
                Open-Meteo ET0 + Soil Health Card + Crop Kc
              </p>
            </div>
          </div>
          <span className={`text-[11px] font-bold px-2.5 py-1 rounded-full border ${riskBadgeClass}`}>
            {risk}
          </span>
        </div>

        {loading ? (
          <div className="py-8 flex items-center justify-center gap-2 text-xs text-slate-500">
            <Loader2 className="w-4 h-4 animate-spin text-sky-600" />
            <span>Evaluating parcel water stress...</span>
          </div>
        ) : water.status === 'success' ? (
          <div className="space-y-3">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
              <div className="p-2.5 rounded-2xl bg-sky-50 border border-sky-100">
                <span className="text-[10px] uppercase font-bold text-sky-700 block">7d Rain</span>
                <span className="text-sm font-black text-sky-950 font-mono">{weather.recent_7d_rainfall_mm} mm</span>
              </div>
              <div className="p-2.5 rounded-2xl bg-sky-50 border border-sky-100">
                <span className="text-[10px] uppercase font-bold text-sky-700 block">7d Forecast</span>
                <span className="text-sm font-black text-sky-950 font-mono">{weather.forecast_7d_rainfall_mm} mm</span>
              </div>
              <div className="p-2.5 rounded-2xl bg-amber-50 border border-amber-100">
                <span className="text-[10px] uppercase font-bold text-amber-700 block">ET0 / ETc</span>
                <span className="text-sm font-black text-amber-950 font-mono">
                  {weather.mean_daily_et0_mm ?? 'N/A'} / {water.etc_daily_mm ?? 'N/A'} mm/d
                </span>
              </div>
              <div className="p-2.5 rounded-2xl bg-slate-50 border border-slate-200">
                <span className="text-[10px] uppercase font-bold text-slate-500 block">NDMI / Score</span>
                <span className="text-sm font-black text-slate-900 font-mono">
                  {water.satellite_indices?.ndmi ?? 'N/A'} • {water.water_stress_score}/100
                </span>
              </div>
            </div>

            {weather.daily_series?.length > 0 && (
              <div className="h-36 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={weather.daily_series.slice(-10)}>
                    <XAxis dataKey="date" tick={{ fontSize: 9 }} />
                    <YAxis tick={{ fontSize: 9 }} />
                    <Tooltip />
                    <Bar dataKey="rain_mm" fill="#0284c7" name="Rain (mm)" radius={[3, 3, 0, 0]} />
                    <Bar dataKey="et0_mm" fill="#f59e0b" name="ET0 (mm)" radius={[3, 3, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}

            <div className="p-3 rounded-2xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-950 space-y-1">
              <p className="font-bold">Irrigation Advisory:</p>
              <p>{lang === 'ta' ? adv.recommendation_ta : adv.recommendation_en}</p>
            </div>

            {water.missing_indicators?.length > 0 && (
              <p className="text-[11px] text-slate-500">
                Missing indicators: {water.missing_indicators.join('; ')}
              </p>
            )}
          </div>
        ) : (
          <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200 text-xs text-slate-600">
            {water.message || 'Water stress telemetry unavailable.'}
          </div>
        )}
      </div>
    </div>
  );
}
