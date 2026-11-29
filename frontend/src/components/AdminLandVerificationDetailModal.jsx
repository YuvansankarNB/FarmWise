import React, { useState } from 'react';
import {
  X, ShieldCheck, AlertTriangle, MapPin, Camera, CheckCircle2,
  XCircle, Clock, FileWarning, Layers
} from 'lucide-react';
import { MapContainer, TileLayer, Marker, Popup, GeoJSON, Circle } from 'react-leaflet';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { api, getMediaUrl } from '../services/api';

function makePinIcon(color, label) {
  return new L.DivIcon({
    className: 'verif-pin',
    html: `<div style="
      background:${color};
      color:white;
      padding:3px 7px;
      border-radius:9999px;
      font-size:10px;
      font-weight:800;
      border:2px solid white;
      box-shadow:0 3px 10px rgba(0,0,0,0.4);
      white-space:nowrap;
    ">${label}</div>`,
    iconSize: [70, 24],
    iconAnchor: [35, 12]
  });
}

export default function AdminLandVerificationDetailModal({
  record,
  onClose = () => {},
  onStatusUpdated = () => {}
}) {
  const [remarks, setRemarks] = useState(record?.admin_remarks || '');
  const [rejectionReason, setRejectionReason] = useState(record?.rejection_reason || '');
  const [confirmAction, setConfirmAction] = useState(null); // 'Approved' | 'Rejected' | null
  const [isSaving, setIsSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [mapLayer, setMapLayer] = useState('satellite');

  if (!record) return null;

  const regLat = Number(record.registered_latitude || 9.2463);
  const regLon = Number(record.registered_longitude || 77.3798);
  const capLat = record.captured_latitude != null ? Number(record.captured_latitude) : null;
  const capLon = record.captured_longitude != null ? Number(record.captured_longitude) : null;
  const exifLat = record.exif_latitude != null ? Number(record.exif_latitude) : null;
  const exifLon = record.exif_longitude != null ? Number(record.exif_longitude) : null;

  const mapCenter = [capLat ?? regLat, capLon ?? regLon];

  const executeStatusUpdate = async (newStatus) => {
    setErrorMsg('');
    if (newStatus === 'Rejected' && !rejectionReason.trim()) {
      setErrorMsg('Rejection reason is required before rejecting a submission.');
      return;
    }
    setIsSaving(true);
    try {
      const res = await api.updateLandVerificationStatus(record.verification_id, {
        status: newStatus,
        admin_id: 'ADMIN-OFFICER-01',
        admin_remarks: remarks || null,
        rejection_reason: newStatus === 'Rejected' ? rejectionReason.trim() : null
      });
      setConfirmAction(null);
      onStatusUpdated(res.record);
      onClose();
    } catch (e) {
      setErrorMsg(e?.response?.data?.detail || 'Failed to update verification status.');
    } finally {
      setIsSaving(false);
    }
  };

  const breakdown = record.score_breakdown || {};

  return (
    <div className="fixed inset-0 z-[2100] bg-slate-900/70 backdrop-blur-xs flex items-center justify-center p-4 overflow-y-auto">
      <div className="bg-white rounded-3xl shadow-2xl border border-slate-200 w-full max-w-5xl max-h-[92vh] flex flex-col overflow-hidden">
        {/* Header */}
        <div className="px-6 py-4 bg-slate-900 text-white flex items-center justify-between">
          <div>
            <div className="flex items-center gap-2">
              <h3 className="text-base font-bold">Land Image Verification Detail</h3>
              <span className="font-mono text-xs px-2 py-0.5 rounded-md bg-slate-800 text-emerald-300">
                {record.verification_id}
              </span>
            </div>
            <p className="text-xs text-slate-300 mt-0.5">
              Farmer: {record.farmer_name} ({record.farmer_id}) • Parcel #{record.parcel_number} • {record.village_name}, {record.district_id}
            </p>
          </div>
          <button
            onClick={onClose}
            className="p-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body */}
        <div className="p-6 overflow-y-auto space-y-6">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {/* 1. Image Verification */}
            <div className="space-y-3">
              <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1.5">
                <Camera className="w-4 h-4 text-emerald-600" />
                <span>Image Verification &amp; Metadata</span>
              </h4>
              <div className="rounded-2xl overflow-hidden border border-slate-200 bg-slate-100 h-64">
                <img
                  src={getMediaUrl(record.image_url)}
                  alt={`Land submission ${record.parcel_number}`}
                  className="w-full h-full object-cover"
                />
              </div>
              <div className="p-3.5 rounded-2xl bg-slate-50 border border-slate-200 text-xs space-y-1.5">
                <div className="flex justify-between">
                  <span className="text-slate-500">Submitted At:</span>
                  <span className="font-mono font-medium text-slate-800">{new Date(record.submitted_at).toLocaleString()}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Image Hash (SHA-256):</span>
                  <span className="font-mono text-[11px] text-slate-700">{(record.image_hash || '').slice(0, 20)}...</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Duplicate Check:</span>
                  <span className={`font-semibold ${record.duplicate_of ? 'text-rose-700' : 'text-emerald-700'}`}>
                    {record.duplicate_of ? `Duplicate of ${record.duplicate_of}` : 'Unique Submission'}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">EXIF Camera / Date:</span>
                  <span className="text-slate-800">
                    {record.exif_metadata?.camera_make || record.exif_metadata?.camera_model
                      ? `${record.exif_metadata.camera_make || ''} ${record.exif_metadata.camera_model || ''}`
                      : 'No Camera EXIF'}
                    {record.exif_metadata?.exif_datetime ? ` (${record.exif_metadata.exif_datetime})` : ''}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">EXIF GPS:</span>
                  <span className="font-mono text-slate-800">
                    {exifLat != null ? `${exifLat}°N, ${exifLon}°E` : 'Not Present in Image'}
                  </span>
                </div>
              </div>
            </div>

            {/* 2. Location Verification Map */}
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1.5">
                  <MapPin className="w-4 h-4 text-emerald-600" />
                  <span>
                    Location Verification (Boundary Dist: {record.boundary_distance_meters != null ? `${record.boundary_distance_meters}m` : (record.distance_meters != null ? `${record.distance_meters}m` : 'N/A')})
                  </span>
                </h4>
                <button
                  type="button"
                  onClick={() => setMapLayer((l) => (l === 'satellite' ? 'street' : 'satellite'))}
                  className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-[11px] font-bold text-slate-700 cursor-pointer"
                >
                  {mapLayer === 'satellite' ? 'Satellite' : 'Street Map'}
                </button>
              </div>
              <div className="h-64 rounded-2xl overflow-hidden border border-slate-200">
                <MapContainer center={mapCenter} zoom={17} scrollWheelZoom={true} className="w-full h-full">
                  {mapLayer === 'satellite' ? (
                    <TileLayer
                      attribution="&copy; Esri"
                      url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
                    />
                  ) : (
                    <TileLayer
                      attribution="&copy; OpenStreetMap"
                      url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                    />
                  )}
                  {record.parcel_polygon && (
                    <GeoJSON
                      data={record.parcel_polygon}
                      style={{ color: '#2563eb', weight: 2.5, fillColor: '#3b82f6', fillOpacity: 0.16 }}
                    />
                  )}
                  <Marker position={[regLat, regLon]} icon={makePinIcon('#2563eb', 'Registered')}>
                    <Popup>Registered Parcel #{record.parcel_number}<br />{regLat}, {regLon}</Popup>
                  </Marker>
                  {capLat != null && capLon != null && (
                    <>
                      <Circle
                        center={[capLat, capLon]}
                        radius={Number(record.gps_accuracy || 25)}
                        pathOptions={{
                          color: '#10b981',
                          weight: 1.5,
                          dashArray: '4, 4',
                          fillColor: '#10b981',
                          fillOpacity: 0.15
                        }}
                      />
                      <Marker position={[capLat, capLon]} icon={makePinIcon('#059669', 'Device GPS')}>
                        <Popup>Captured Device GPS ({record.gps_valid_readings_count || 1} readings)<br />{capLat}, {capLon} (±{record.gps_accuracy ?? '?'}m)</Popup>
                      </Marker>
                    </>
                  )}
                  {exifLat != null && exifLon != null && (
                    <Marker position={[exifLat, exifLon]} icon={makePinIcon('#7c3aed', 'EXIF GPS')}>
                      <Popup>Image EXIF GPS<br />{exifLat}, {exifLon}</Popup>
                    </Marker>
                  )}
                </MapContainer>
              </div>
              <div className="p-3.5 rounded-2xl bg-slate-50 border border-slate-200 text-xs grid grid-cols-2 sm:grid-cols-3 gap-2">
                <div>
                  <span className="text-slate-400 uppercase text-[10px] font-bold block">Registered Parcel</span>
                  <span className="font-mono text-slate-800">{regLat.toFixed(5)}, {regLon.toFixed(5)}</span>
                </div>
                <div>
                  <span className="text-slate-400 uppercase text-[10px] font-bold block">Device GPS (Median)</span>
                  <span className="font-mono text-slate-800">
                    {capLat != null ? `${capLat.toFixed(5)}, ${capLon.toFixed(5)} (±${record.gps_accuracy ?? '?'}m)` : 'Unavailable'}
                  </span>
                </div>
                <div>
                  <span className="text-slate-400 uppercase text-[10px] font-bold block">Readings / MAD</span>
                  <span className="font-mono text-slate-800">
                    {record.gps_valid_readings_count || 0} valid • MAD {record.gps_mad_meters ?? 'N/A'}m
                  </span>
                </div>
              </div>
            </div>
          </div>

          {/* 3. Verification Analysis */}
          <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-xs font-bold uppercase tracking-wider text-slate-600 flex items-center gap-1.5">
                <Layers className="w-4 h-4 text-emerald-600" />
                <span>Location Evidence Score &amp; Spatial Analysis</span>
              </h4>
              <div className="flex flex-wrap items-center gap-2">
                {record.spatial_classification && (
                  <span className="px-2.5 py-1 rounded-full text-[11px] font-bold bg-slate-200 text-slate-800">
                    {record.spatial_classification.replace(/_/g, ' ')}
                  </span>
                )}
                <span className={`px-3 py-1 rounded-full text-xs font-bold ${
                  record.confidence_category === 'High'
                    ? 'bg-emerald-100 text-emerald-800'
                    : record.confidence_category === 'Medium'
                    ? 'bg-amber-100 text-amber-800'
                    : 'bg-rose-100 text-rose-800'
                }`}>
                  Evidence Score: {record.confidence_score}/100 ({record.confidence_category} Evidence)
                </span>
              </div>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
              {Object.entries(breakdown).map(([k, v]) => (
                <div key={k} className="p-2.5 bg-white rounded-xl border border-slate-200">
                  <span className="text-[10px] uppercase font-bold text-slate-400 block">{k.replace(/_/g, ' ')}</span>
                  <span className="text-sm font-black text-slate-900 font-mono">{v.earned} / {v.max}</span>
                </div>
              ))}
            </div>

            {(record.missing_evidence?.length > 0 || record.suspicious_indicators?.length > 0) && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                {record.missing_evidence?.length > 0 && (
                  <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900">
                    <p className="font-bold mb-1">Missing Evidence:</p>
                    <ul className="list-disc pl-4 space-y-0.5">
                      {record.missing_evidence.map((m, i) => <li key={i}>{m}</li>)}
                    </ul>
                  </div>
                )}
                {record.suspicious_indicators?.length > 0 && (
                  <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-900">
                    <p className="font-bold mb-1">Suspicious / Review Indicators:</p>
                    <ul className="list-disc pl-4 space-y-0.5">
                      {record.suspicious_indicators.map((s, i) => <li key={i}>{s}</li>)}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* 4. Admin Decision & Remarks */}
          <div className="space-y-3 border-t border-slate-200 pt-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div>
                <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">Admin Remarks / Evidence Request Note</label>
                <input
                  type="text"
                  value={remarks}
                  onChange={(e) => setRemarks(e.target.value)}
                  placeholder="Optional officer remarks or additional evidence instructions..."
                  className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl"
                />
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">Rejection Reason (Required if Rejecting)</label>
                <input
                  type="text"
                  value={rejectionReason}
                  onChange={(e) => setRejectionReason(e.target.value)}
                  placeholder="e.g. Captured >500m away from registered parcel boundary"
                  className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl"
                />
              </div>
            </div>

            {errorMsg && (
              <div className="p-2.5 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 font-semibold">
                {errorMsg}
              </div>
            )}

            {confirmAction ? (
              <div className="p-3.5 rounded-2xl bg-amber-50 border border-amber-300 flex flex-wrap items-center justify-between gap-3">
                <span className="text-xs font-bold text-amber-950">
                  Confirm marking submission {record.verification_id} as {confirmAction}?
                </span>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setConfirmAction(null)}
                    disabled={isSaving}
                    className="px-3 py-1.5 rounded-xl bg-white border border-slate-300 text-xs font-semibold cursor-pointer"
                  >
                    Cancel
                  </button>
                  <button
                    onClick={() => executeStatusUpdate(confirmAction)}
                    disabled={isSaving}
                    className={`px-4 py-1.5 rounded-xl text-white text-xs font-bold cursor-pointer ${
                      confirmAction === 'Approved' ? 'bg-emerald-600 hover:bg-emerald-700' : 'bg-rose-600 hover:bg-rose-700'
                    }`}
                  >
                    {isSaving ? 'Saving...' : `Confirm ${confirmAction}`}
                  </button>
                </div>
              </div>
            ) : (
              <div className="flex flex-wrap items-center justify-end gap-2">
                <button
                  onClick={() => executeStatusUpdate('Under Review')}
                  disabled={isSaving}
                  className="px-3.5 py-2 rounded-xl bg-sky-100 hover:bg-sky-200 text-sky-900 text-xs font-bold flex items-center gap-1.5 cursor-pointer"
                >
                  <Clock className="w-3.5 h-3.5" />
                  <span>Under Review</span>
                </button>
                <button
                  onClick={() => executeStatusUpdate('Requires Additional Evidence')}
                  disabled={isSaving}
                  className="px-3.5 py-2 rounded-xl bg-amber-100 hover:bg-amber-200 text-amber-900 text-xs font-bold flex items-center gap-1.5 cursor-pointer"
                >
                  <FileWarning className="w-3.5 h-3.5" />
                  <span>Request Additional Evidence</span>
                </button>
                <button
                  onClick={() => {
                    if (!rejectionReason.trim()) {
                      setErrorMsg('Please enter a rejection reason before rejecting.');
                      return;
                    }
                    setConfirmAction('Rejected');
                  }}
                  disabled={isSaving}
                  className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer"
                >
                  <XCircle className="w-3.5 h-3.5" />
                  <span>Reject</span>
                </button>
                <button
                  onClick={() => setConfirmAction('Approved')}
                  disabled={isSaving}
                  className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer"
                >
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  <span>Approve</span>
                </button>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
