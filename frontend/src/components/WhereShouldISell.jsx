import React, { useState, useEffect } from 'react';
import {
  Store, Truck, Navigation, IndianRupee, MapPin, Clock, AlertTriangle,
  CheckCircle2, ExternalLink, Loader2, TrendingUp, Users, Edit3
} from 'lucide-react';
import { MapContainer, TileLayer, Marker, Popup, Polyline, useMap } from 'react-leaflet';
import L from 'leaflet';
import { ResponsiveContainer, LineChart, Line, XAxis, YAxis, Tooltip } from 'recharts';
import { api } from '../services/api';

const originPin = new L.DivIcon({
  className: 'mandi-origin-pin',
  html: `<div style="background:#15803d;color:#fff;width:30px;height:30px;border-radius:50%;display:flex;align-items:center;justify-content:center;border:2.5px solid #fff;box-shadow:0 3px 8px rgba(0,0,0,0.3);font-size:13px;">🌱</div>`,
  iconSize: [30, 30],
  iconAnchor: [15, 30],
});

const makeMandiPin = (isTop, isSelected) =>
  new L.DivIcon({
    className: 'mandi-market-pin',
    html: `<div style="background:${isTop ? '#047857' : isSelected ? '#4f46e5' : '#334155'};color:#fff;padding:4px 8px;border-radius:9999px;border:2px solid #fff;box-shadow:0 3px 8px rgba(0,0,0,0.3);font-size:11px;font-weight:700;white-space:nowrap;">${isTop ? '★ Top' : 'APMC'}</div>`,
    iconSize: [54, 24],
    iconAnchor: [27, 12],
  });

function FitRouteBounds({ points }) {
  const map = useMap();
  useEffect(() => {
    if (points && points.length >= 2) {
      map.fitBounds(points, { padding: [36, 36], maxZoom: 12, animate: true });
    }
  }, [points, map]);
  return null;
}

const VEHICLE_OPTIONS = [
  { id: 'mini_truck', en: 'Mini Truck (₹22/km)', ta: 'மினி லாரி (₹22/கி.மீ)', rate: 22, fixed: 350 },
  { id: 'tractor', en: 'Tractor Trailer (₹28/km)', ta: 'டிராக்டர் (₹28/கி.மீ)', rate: 28, fixed: 300 },
  { id: 'truck', en: 'Heavy Truck (₹38/km)', ta: 'பெரிய லாரி (₹38/கி.மீ)', rate: 38, fixed: 700 },
  { id: 'other', en: 'Other / Shared (₹20/km)', ta: 'பிற வாகனம் (₹20/கி.மீ)', rate: 20, fixed: 250 },
];

export default function WhereShouldISell({ parcel, lang = 'en' }) {
  const [cropName, setCropName] = useState(parcel?.recorded_crop || 'Rice (Paddy)');
  const [variety, setVariety] = useState('');
  const [grade, setGrade] = useState('FAQ');
  const [quantity, setQuantity] = useState(20);
  const [originLat, setOriginLat] = useState(parcel?.latitude || 9.2463);
  const [originLon, setOriginLon] = useState(parcel?.longitude || 77.3798);
  const [editCoords, setEditCoords] = useState(false);

  const [vehicleType, setVehicleType] = useState('mini_truck');
  const [transportMode, setTransportMode] = useState('distance_rate');
  const [ratePerKm, setRatePerKm] = useState(22);
  const [totalQuotation, setTotalQuotation] = useState('');
  const [includeReturn, setIncludeReturn] = useState(true);
  const [loadingExpense, setLoadingExpense] = useState(400);
  const [otherExpense, setOtherExpense] = useState(150);

  const [manualPrices, setManualPrices] = useState({});
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [result, setResult] = useState(null);
  const [selectedMandiId, setSelectedMandiId] = useState(null);
  const [priceHistory, setPriceHistory] = useState([]);

  // Voluntary Transport Sharing
  const [shareConsent, setShareConsent] = useState(false);
  const [shareDate, setShareDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [shareResult, setShareResult] = useState(null);

  useEffect(() => {
    if (parcel) {
      setCropName(parcel.recorded_crop || 'Rice (Paddy)');
      setOriginLat(parcel.latitude || 9.2463);
      setOriginLon(parcel.longitude || 77.3798);
    }
  }, [parcel?.survey_number]);

  const handleVehicleChange = (vId) => {
    setVehicleType(vId);
    const found = VEHICLE_OPTIONS.find((v) => v.id === vId);
    if (found) setRatePerKm(found.rate);
  };

  const runOptimization = async (overrideMap = manualPrices) => {
    setLoading(true);
    setErrorMsg('');
    try {
      const payload = {
        crop_name: cropName,
        quantity_quintals: Number(quantity) || 1,
        origin_lat: Number(originLat),
        origin_lon: Number(originLon),
        survey_number: parcel?.survey_number,
        farmer_district: parcel?.district,
        variety: variety || null,
        grade: grade || null,
        vehicle_type: vehicleType,
        transport_mode: transportMode,
        total_quotation_inr: transportMode === 'quotation' && totalQuotation !== '' ? Number(totalQuotation) : null,
        rate_per_km: Number(ratePerKm) || null,
        include_return_journey: includeReturn,
        loading_unloading_inr: Number(loadingExpense) || 0,
        other_expenses_inr: Number(otherExpense) || 0,
        manual_prices: Object.keys(overrideMap).length ? overrideMap : null,
        include_route_geometry: true,
      };
      const res = await api.getMandiRecommendations(payload);
      setResult(res);
      if (res?.recommended_mandi?.mandi_id) {
        setSelectedMandiId(res.recommended_mandi.mandi_id);
        const hist = await api.getMandiPriceHistory(cropName, res.recommended_mandi.district, 15);
        setPriceHistory(hist?.history || []);
      } else if (res?.mandis?.length) {
        setSelectedMandiId(res.mandis[0].mandi_id);
      }
    } catch (err) {
      setErrorMsg(err?.response?.data?.detail || err?.message || 'Failed fetching mandi recommendations.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (parcel?.survey_number) {
      runOptimization({});
    }
  }, [parcel?.survey_number]);

  const selectedMandi = result?.mandis?.find((m) => m.mandi_id === selectedMandiId) || result?.recommended_mandi || null;

  const routePoints = selectedMandi?.route?.geometry_latlng?.length
    ? selectedMandi.route.geometry_latlng
    : selectedMandi
    ? [[Number(originLat), Number(originLon)], [selectedMandi.latitude, selectedMandi.longitude]]
    : [];

  const handleJoinTransportShare = async () => {
    if (!selectedMandi || !shareConsent) return;
    try {
      const res = await api.registerTransportShare({
        survey_number: parcel?.survey_number || 'custom',
        district: parcel?.district || selectedMandi.district,
        crop_name: cropName,
        quantity_quintals: Number(quantity) || 1,
        destination_mandi_id: selectedMandi.mandi_id,
        vehicle_type: vehicleType,
        preferred_date: shareDate,
        consent_to_share: shareConsent,
      });
      setShareResult(res);
    } catch (e) {
      setShareResult({ status: 'error', message: 'Could not register transport share.' });
    }
  };

  if (!parcel) return null;

  return (
    <div className="bg-white rounded-3xl p-6 sm:p-8 border border-slate-200 shadow-sm space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-100 pb-4">
        <div className="flex items-center gap-3">
          <div className="w-11 h-11 rounded-2xl bg-amber-100 text-amber-800 flex items-center justify-center">
            <Store className="w-5 h-5 text-amber-700" />
          </div>
          <div>
            <h2 className="text-xl font-black text-slate-900">
              {lang === 'ta' ? 'எங்கே விற்கலாம்? (சந்தை & போக்குவரத்து உகப்பாக்கி)' : 'Where Should I Sell? — Smart Mandi & Road Transport Optimizer'}
            </h2>
            <p className="text-xs text-slate-500">
              CEDA Ashoka AgMarkNet Prices + OSRM Real Road Routing + Net Realization Ranking (INR)
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <a
            href="https://agmarknet.ceda.ashoka.edu.in/"
            target="_blank"
            rel="noopener noreferrer"
            className="px-2.5 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 font-medium inline-flex items-center gap-1"
          >
            <span>CEDA AgMarkNet</span>
            <ExternalLink className="w-3 h-3" />
          </a>
          <a
            href="https://agmarknet.gov.in/"
            target="_blank"
            rel="noopener noreferrer"
            className="px-2.5 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 font-medium inline-flex items-center gap-1"
          >
            <span>Agmarknet.gov.in</span>
            <ExternalLink className="w-3 h-3" />
          </a>
          <a
            href="https://www.enam.gov.in/web/dashboard/live_price"
            target="_blank"
            rel="noopener noreferrer"
            className="px-2.5 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 font-medium inline-flex items-center gap-1"
          >
            <span>e-NAM Live</span>
            <ExternalLink className="w-3 h-3" />
          </a>
        </div>
      </div>

      {/* Farmer Input Controls */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 bg-slate-50 p-4 rounded-2xl border border-slate-200 text-xs">
        <div>
          <label className="font-bold text-slate-700 block mb-1">{lang === 'ta' ? 'பயிர்' : 'Crop Name'}</label>
          <input
            type="text"
            value={cropName}
            onChange={(e) => setCropName(e.target.value)}
            className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-slate-900 font-medium"
          />
        </div>
        <div>
          <label className="font-bold text-slate-700 block mb-1">{lang === 'ta' ? 'அளவு (குவிண்டால்)' : 'Quantity (Quintals)'}</label>
          <input
            type="number"
            min="1"
            value={quantity}
            onChange={(e) => setQuantity(e.target.value)}
            className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-slate-900 font-mono"
          />
        </div>
        <div>
          <label className="font-bold text-slate-700 block mb-1">{lang === 'ta' ? 'ரகம் / தரம் (விருப்பம்)' : 'Variety & Grade (Optional)'}</label>
          <div className="flex gap-1.5">
            <input
              type="text"
              placeholder="Variety"
              value={variety}
              onChange={(e) => setVariety(e.target.value)}
              className="w-1/2 px-2.5 py-2 rounded-xl border border-slate-300 bg-white text-slate-900"
            />
            <input
              type="text"
              placeholder="Grade"
              value={grade}
              onChange={(e) => setGrade(e.target.value)}
              className="w-1/2 px-2.5 py-2 rounded-xl border border-slate-300 bg-white text-slate-900"
            />
          </div>
        </div>
        <div>
          <label className="font-bold text-slate-700 block mb-1">{lang === 'ta' ? 'வாகனம்' : 'Vehicle Type'}</label>
          <select
            value={vehicleType}
            onChange={(e) => handleVehicleChange(e.target.value)}
            className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-slate-900 font-medium"
          >
            {VEHICLE_OPTIONS.map((v) => (
              <option key={v.id} value={v.id}>{lang === 'ta' ? v.ta : v.en}</option>
            ))}
          </select>
        </div>

        <div>
          <label className="font-bold text-slate-700 block mb-1">
            {lang === 'ta' ? 'போக்குவரத்து முறை' : 'Transport Cost Mode'}
          </label>
          <select
            value={transportMode}
            onChange={(e) => setTransportMode(e.target.value)}
            className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-slate-900"
          >
            <option value="distance_rate">Mode B: Distance × ₹/km + Fixed</option>
            <option value="quotation">Mode A: Total Transport Quotation (₹)</option>
          </select>
        </div>

        {transportMode === 'distance_rate' ? (
          <div>
            <label className="font-bold text-slate-700 block mb-1">Rate (₹/km) & Return Trip</label>
            <div className="flex items-center gap-2">
              <input
                type="number"
                min="1"
                value={ratePerKm}
                onChange={(e) => setRatePerKm(e.target.value)}
                className="w-24 px-2.5 py-2 rounded-xl border border-slate-300 bg-white font-mono"
              />
              <label className="inline-flex items-center gap-1.5 text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={includeReturn}
                  onChange={(e) => setIncludeReturn(e.target.checked)}
                />
                <span>Round-trip</span>
              </label>
            </div>
          </div>
        ) : (
          <div>
            <label className="font-bold text-slate-700 block mb-1">Total Transport Quotation (₹)</label>
            <input
              type="number"
              min="0"
              placeholder="e.g. 2500"
              value={totalQuotation}
              onChange={(e) => setTotalQuotation(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white font-mono"
            />
          </div>
        )}

        <div>
          <label className="font-bold text-slate-700 block mb-1">Loading / Unloading & Other (₹)</label>
          <div className="flex gap-1.5">
            <input
              type="number"
              min="0"
              value={loadingExpense}
              onChange={(e) => setLoadingExpense(e.target.value)}
              title="Loading & Unloading (INR)"
              className="w-1/2 px-2.5 py-2 rounded-xl border border-slate-300 bg-white font-mono"
            />
            <input
              type="number"
              min="0"
              value={otherExpense}
              onChange={(e) => setOtherExpense(e.target.value)}
              title="Other Selling Expenses (INR)"
              className="w-1/2 px-2.5 py-2 rounded-xl border border-slate-300 bg-white font-mono"
            />
          </div>
        </div>

        <div className="flex flex-col justify-end gap-1.5">
          <button
            type="button"
            onClick={() => setEditCoords(!editCoords)}
            className="text-[11px] text-indigo-700 hover:underline inline-flex items-center gap-1 self-start cursor-pointer"
          >
            <Edit3 className="w-3 h-3" />
            <span>{editCoords ? 'Hide GPS override' : 'Correct parcel GPS manually'}</span>
          </button>
          <button
            type="button"
            onClick={() => runOptimization(manualPrices)}
            disabled={loading}
            className="w-full py-2.5 px-4 rounded-xl bg-emerald-700 hover:bg-emerald-800 text-white font-bold flex items-center justify-center gap-2 transition-all cursor-pointer disabled:opacity-60"
          >
            {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Navigation className="w-4 h-4" />}
            <span>{lang === 'ta' ? 'சிறந்த சந்தையைக் கணக்கிடு' : 'Calculate Best Mandi'}</span>
          </button>
        </div>

        {editCoords && (
          <div className="sm:col-span-2 lg:col-span-4 flex flex-wrap items-center gap-3 pt-2 border-t border-slate-200">
            <span className="font-bold text-slate-600">Parcel Origin Override:</span>
            <input
              type="number"
              step="0.0001"
              value={originLat}
              onChange={(e) => setOriginLat(e.target.value)}
              className="w-32 px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white font-mono"
            />
            <input
              type="number"
              step="0.0001"
              value={originLon}
              onChange={(e) => setOriginLon(e.target.value)}
              className="w-32 px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white font-mono"
            />
          </div>
        )}
      </div>

      {errorMsg && (
        <div className="p-4 rounded-2xl bg-rose-50 border border-rose-200 text-rose-800 text-xs font-medium">
          {errorMsg}
        </div>
      )}

      {loading && !result && (
        <div className="py-10 flex items-center justify-center gap-2 text-sm text-slate-500">
          <Loader2 className="w-5 h-5 animate-spin text-emerald-700" />
          <span>Fetching Agmarknet prices & calculating OSRM road routes...</span>
        </div>
      )}

      {/* Recommended Mandi Banner */}
      {result?.recommended_mandi && (
        <div className="p-5 rounded-2xl bg-gradient-to-r from-emerald-50 to-teal-50 border border-emerald-200 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="w-5 h-5 text-emerald-700" />
              <span className="text-xs font-bold uppercase tracking-wider text-emerald-800">
                {lang === 'ta' ? 'பரிந்துரைக்கப்பட்ட சிறந்த சந்தை' : 'Recommended Mandi (Highest Net Realization)'}
              </span>
            </div>
            <span className="text-lg font-black text-emerald-900 font-mono">
              ₹{result.recommended_mandi.estimated_net_realization_inr?.toLocaleString('en-IN')} Net
            </span>
          </div>
          <p className="text-sm font-bold text-slate-900">
            {lang === 'ta' ? result.recommendation_reason_ta : result.recommendation_reason_en}
          </p>
          <p className="text-[11px] text-slate-600">
            {result.disclaimer} {result.variety_warning ? `• ${result.variety_warning}` : ''}
          </p>
        </div>
      )}

      {/* Comparison Cards + Leaflet Route Map */}
      {result?.mandis?.length > 0 && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          {/* Left: Ranked Mandi Cards */}
          <div className="lg:col-span-7 space-y-3">
            {result.mandis.map((m, idx) => {
              const isTop = idx === 0;
              const isSelected = m.mandi_id === selectedMandi?.mandi_id;
              return (
                <div
                  key={m.mandi_id}
                  onClick={() => setSelectedMandiId(m.mandi_id)}
                  className={`p-4 rounded-2xl border transition-all cursor-pointer ${
                    isSelected
                      ? 'border-indigo-500 bg-indigo-50/40 shadow-sm'
                      : isTop
                      ? 'border-emerald-300 bg-emerald-50/30'
                      : 'border-slate-200 bg-white hover:border-slate-300'
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className={`text-[10px] font-black px-2 py-0.5 rounded-full ${isTop ? 'bg-emerald-700 text-white' : 'bg-slate-200 text-slate-700'}`}>
                          #{idx + 1} {isTop ? 'BEST NET' : ''}
                        </span>
                        <h3 className="font-bold text-slate-900 text-sm">{m.market_name}</h3>
                        <span className="text-xs text-slate-500">({m.district})</span>
                      </div>
                      <p className="text-[11px] text-slate-500 mt-1">
                        Source: {m.price.source} • Date: <b>{m.price.arrival_date}</b>
                      </p>
                    </div>
                    <div className="text-right">
                      <span className="text-base font-black text-emerald-800 font-mono block">
                        ₹{m.estimated_net_realization_inr != null ? m.estimated_net_realization_inr.toLocaleString('en-IN') : 'N/A'}
                      </span>
                      <span className="text-[11px] text-slate-500">
                        Net ₹{m.estimated_net_price_per_quintal ?? '—'}/qtl
                      </span>
                    </div>
                  </div>

                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mt-3 text-[11px]">
                    <div className="p-2 rounded-xl bg-white border border-slate-200">
                      <span className="text-slate-400 block">Modal (Min–Max)</span>
                      <span className="font-bold text-slate-900 font-mono">
                        ₹{m.price.modal_price} <span className="text-[10px] text-slate-500">({m.price.min_price}–{m.price.max_price})</span>
                      </span>
                    </div>
                    <div className="p-2 rounded-xl bg-white border border-slate-200">
                      <span className="text-slate-400 block">Road Distance</span>
                      <span className="font-bold text-slate-900">
                        {m.route?.road_distance_km != null ? `${m.route.road_distance_km} km (${m.route.duration_text})` : `Unavailable (~${m.route?.straight_line_km} km straight)`}
                      </span>
                    </div>
                    <div className="p-2 rounded-xl bg-white border border-slate-200">
                      <span className="text-slate-400 block">Transport + Fees</span>
                      <span className="font-bold text-rose-700 font-mono">
                        -₹{m.transport_and_expenses?.total_expenses_inr?.toLocaleString('en-IN') ?? '—'}
                      </span>
                    </div>
                    <div className="p-2 rounded-xl bg-white border border-slate-200">
                      <span className="text-slate-400 block">Price Freshness</span>
                      <span className={`font-bold ${m.price.is_stale ? 'text-amber-700' : 'text-emerald-700'}`}>
                        {m.price.price_freshness_label}
                      </span>
                    </div>
                  </div>

                  {/* Manual farmer price override */}
                  <div className="mt-2.5 flex flex-wrap items-center gap-2 text-[11px]" onClick={(e) => e.stopPropagation()}>
                    <span className="text-slate-500">Manual verified rate (₹/qtl):</span>
                    <input
                      type="number"
                      placeholder="Optional override"
                      value={manualPrices[m.mandi_id] || ''}
                      onChange={(e) => setManualPrices({ ...manualPrices, [m.mandi_id]: e.target.value })}
                      className="w-28 px-2 py-1 rounded-lg border border-slate-300 bg-white font-mono"
                    />
                    <button
                      type="button"
                      onClick={() => runOptimization(manualPrices)}
                      className="px-2.5 py-1 rounded-lg bg-slate-800 text-white font-semibold hover:bg-slate-900 cursor-pointer"
                    >
                      Apply
                    </button>
                  </div>
                </div>
              );
            })}
          </div>

          {/* Right: Leaflet Road Route Map + Historical Price Trend */}
          <div className="lg:col-span-5 space-y-4">
            <div className="rounded-2xl overflow-hidden border border-slate-200 h-72 relative z-0">
              <MapContainer
                center={[Number(originLat), Number(originLon)]}
                zoom={9}
                style={{ height: '100%', width: '100%' }}
                scrollWheelZoom={false}
              >
                <TileLayer
                  attribution="&copy; OpenStreetMap contributors"
                  url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                />
                <FitRouteBounds points={routePoints} />
                <Marker position={[Number(originLat), Number(originLon)]} icon={originPin}>
                  <Popup>Parcel #{parcel.survey_number} ({parcel.district})</Popup>
                </Marker>
                {result.mandis.map((m, idx) => (
                  <Marker
                    key={m.mandi_id}
                    position={[m.latitude, m.longitude]}
                    icon={makeMandiPin(idx === 0, m.mandi_id === selectedMandi?.mandi_id)}
                    eventHandlers={{ click: () => setSelectedMandiId(m.mandi_id) }}
                  >
                    <Popup>
                      <b>{m.market_name}</b><br />
                      Modal: ₹{m.price.modal_price}/qtl<br />
                      Road: {m.route?.road_distance_km ?? 'N/A'} km ({m.route?.duration_text ?? '—'})
                    </Popup>
                  </Marker>
                ))}
                {routePoints.length >= 2 && (
                  <Polyline positions={routePoints} pathOptions={{ color: '#4f46e5', weight: 4, opacity: 0.85 }} />
                )}
              </MapContainer>
            </div>

            {priceHistory.length > 0 && (
              <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200 space-y-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-bold text-slate-800 flex items-center gap-1.5">
                    <TrendingUp className="w-4 h-4 text-indigo-600" />
                    <span>Recent Agmarknet Modal Price Trend ({selectedMandi?.district})</span>
                  </span>
                </div>
                <div className="h-36 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={priceHistory}>
                      <XAxis dataKey="arrival_date" tick={{ fontSize: 10 }} />
                      <YAxis domain={['auto', 'auto']} tick={{ fontSize: 10 }} />
                      <Tooltip />
                      <Line type="monotone" dataKey="modal_price" name="Modal ₹/qtl" stroke="#047857" strokeWidth={2} dot={{ r: 2.5 }} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </div>
            )}

            {/* Voluntary Transport Sharing */}
            <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200 space-y-2.5 text-xs">
              <div className="flex items-center gap-2 font-bold text-slate-800">
                <Users className="w-4 h-4 text-emerald-700" />
                <span>{lang === 'ta' ? 'கூட்டு போக்குவரத்து (விருப்பம்)' : 'Voluntary Transport Sharing Pool'}</span>
              </div>
              <label className="flex items-start gap-2 text-slate-600 cursor-pointer">
                <input
                  type="checkbox"
                  checked={shareConsent}
                  onChange={(e) => setShareConsent(e.target.checked)}
                  className="mt-0.5"
                />
                <span>I consent to share my crop quantity & destination mandi (without personal phone/name) to find nearby truck-sharing farmers.</span>
              </label>
              <div className="flex items-center gap-2">
                <input
                  type="date"
                  value={shareDate}
                  onChange={(e) => setShareDate(e.target.value)}
                  className="px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                />
                <button
                  type="button"
                  disabled={!shareConsent || !selectedMandi}
                  onClick={handleJoinTransportShare}
                  className="px-3 py-1.5 rounded-lg bg-emerald-700 text-white font-semibold disabled:opacity-40 cursor-pointer"
                >
                  Find / Register Share
                </button>
              </div>
              {shareResult?.status === 'registered' && (
                <p className="text-emerald-800 font-medium">
                  Registered for {selectedMandi?.market_name}. Compatible farmer matches found: {shareResult.compatible_matches?.length || 0}. ({shareResult.privacy_note})
                </p>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
