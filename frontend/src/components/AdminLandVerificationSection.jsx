import React, { useState, useEffect, useCallback } from 'react';
import { Camera, Search, RefreshCw, MapPin, ShieldCheck, Clock, AlertTriangle } from 'lucide-react';
import { api, getMediaUrl } from '../services/api';
import AdminLandVerificationDetailModal from './AdminLandVerificationDetailModal';

export default function AdminLandVerificationSection() {
  const [data, setData] = useState({
    summary: { total: 0, pending: 0, approved: 0, rejected: 0, confidence_distribution: {} },
    records: []
  });
  const [filters, setFilters] = useState({
    district: 'ALL',
    village: 'ALL',
    confidence: 'ALL',
    status: 'ALL',
    search: ''
  });
  const [selectedRecord, setSelectedRecord] = useState(null);
  const [isLoading, setIsLoading] = useState(false);

  const loadVerifications = useCallback(async () => {
    setIsLoading(true);
    try {
      const res = await api.getLandVerifications(filters);
      if (res) setData(res);
    } finally {
      setIsLoading(false);
    }
  }, [filters]);

  useEffect(() => {
    loadVerifications();
  }, [loadVerifications]);

  const { summary = {}, records = [] } = data;
  const confDist = summary.confidence_distribution || {};

  return (
    <div className="bg-white rounded-3xl p-6 border border-slate-200/80 shadow-xs space-y-5">
      {/* Section Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-100">
        <div className="flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-xl bg-emerald-100 text-emerald-800 flex items-center justify-center">
            <Camera className="w-4 h-4 text-emerald-700" />
          </div>
          <div>
            <h3 className="font-bold text-slate-900 text-sm">Land Image Verification</h3>
            <p className="text-xs text-slate-500">
              GPS, EXIF &amp; parcel-boundary verification of farmer-submitted field photographs
            </p>
          </div>
        </div>
        <button
          onClick={loadVerifications}
          className="px-3 py-1.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${isLoading ? 'animate-spin' : ''}`} />
          <span>Refresh</span>
        </button>
      </div>

      {/* Summary KPIs */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3 text-xs">
        <div className="p-3 rounded-2xl bg-slate-50 border border-slate-200">
          <span className="text-[10px] uppercase font-bold text-slate-500 block">Total Submissions</span>
          <span className="text-lg font-black text-slate-900 font-mono">{summary.total || 0}</span>
        </div>
        <div className="p-3 rounded-2xl bg-sky-50 border border-sky-200">
          <span className="text-[10px] uppercase font-bold text-sky-700 block">Pending</span>
          <span className="text-lg font-black text-sky-900 font-mono">{summary.pending || 0}</span>
        </div>
        <div className="p-3 rounded-2xl bg-emerald-50 border border-emerald-200">
          <span className="text-[10px] uppercase font-bold text-emerald-700 block">Approved</span>
          <span className="text-lg font-black text-emerald-900 font-mono">{summary.approved || 0}</span>
        </div>
        <div className="p-3 rounded-2xl bg-rose-50 border border-rose-200">
          <span className="text-[10px] uppercase font-bold text-rose-700 block">Rejected</span>
          <span className="text-lg font-black text-rose-900 font-mono">{summary.rejected || 0}</span>
        </div>
        <div className="p-3 rounded-2xl bg-emerald-50/60 border border-emerald-200">
          <span className="text-[10px] uppercase font-bold text-emerald-700 block">High Conf.</span>
          <span className="text-lg font-black text-emerald-900 font-mono">{confDist.High || 0}</span>
        </div>
        <div className="p-3 rounded-2xl bg-amber-50/60 border border-amber-200">
          <span className="text-[10px] uppercase font-bold text-amber-700 block">Medium Conf.</span>
          <span className="text-lg font-black text-amber-900 font-mono">{confDist.Medium || 0}</span>
        </div>
        <div className="p-3 rounded-2xl bg-rose-50/60 border border-rose-200">
          <span className="text-[10px] uppercase font-bold text-rose-700 block">Low Conf.</span>
          <span className="text-lg font-black text-rose-900 font-mono">{confDist.Low || 0}</span>
        </div>
      </div>

      {/* Filters & Search */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
        <div className="relative lg:col-span-2">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={filters.search}
            onChange={(e) => setFilters((p) => ({ ...p, search: e.target.value }))}
            placeholder="Search farmer name, ID, or parcel #..."
            className="w-full pl-9 pr-3 py-2 bg-slate-50 border border-slate-200 rounded-xl text-xs"
          />
        </div>
        <select
          value={filters.confidence}
          onChange={(e) => setFilters((p) => ({ ...p, confidence: e.target.value }))}
          className="py-2 px-3 bg-slate-50 border border-slate-200 rounded-xl text-xs font-medium"
        >
          <option value="ALL">All Confidence Levels</option>
          <option value="High">High (85–100)</option>
          <option value="Medium">Medium (60–84)</option>
          <option value="Low">Low (&lt;60)</option>
        </select>
        <select
          value={filters.status}
          onChange={(e) => setFilters((p) => ({ ...p, status: e.target.value }))}
          className="py-2 px-3 bg-slate-50 border border-slate-200 rounded-xl text-xs font-medium"
        >
          <option value="ALL">All Statuses</option>
          <option value="Pending">Pending</option>
          <option value="Under Review">Under Review</option>
          <option value="Approved">Approved</option>
          <option value="Rejected">Rejected</option>
          <option value="Requires Additional Evidence">Requires Additional Evidence</option>
        </select>
        <input
          type="text"
          value={filters.district === 'ALL' ? '' : filters.district}
          onChange={(e) => setFilters((p) => ({ ...p, district: e.target.value.trim() || 'ALL' }))}
          placeholder="Filter by District..."
          className="py-2 px-3 bg-slate-50 border border-slate-200 rounded-xl text-xs"
        />
      </div>

      {/* Verification Cards Grid */}
      {records.length === 0 ? (
        <div className="p-8 text-center rounded-2xl bg-slate-50 border border-dashed border-slate-300 text-xs text-slate-500">
          No land image verification submissions match your filters yet. Upload a field photograph from the Farmer view to generate a Pending Verification card.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {records.map((rec) => (
            <div
              key={rec.verification_id}
              onClick={() => setSelectedRecord(rec)}
              className="rounded-2xl border border-slate-200 bg-slate-50/60 hover:bg-white hover:shadow-md transition-all overflow-hidden cursor-pointer flex flex-col"
            >
              <div className="relative h-40 bg-slate-200">
                <img
                  src={getMediaUrl(rec.image_url)}
                  alt={`Parcel ${rec.parcel_number}`}
                  className="w-full h-full object-cover"
                />
                <span className={`absolute top-2.5 left-2.5 px-2.5 py-0.5 rounded-full text-[10px] font-bold shadow-xs ${
                  rec.confidence_category === 'High'
                    ? 'bg-emerald-600 text-white'
                    : rec.confidence_category === 'Medium'
                    ? 'bg-amber-500 text-white'
                    : 'bg-rose-600 text-white'
                }`}>
                  {rec.confidence_score}/100 ({rec.confidence_category})
                </span>
                <span className={`absolute top-2.5 right-2.5 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-white/95 text-slate-800 shadow-xs`}>
                  {rec.verification_status}
                </span>
              </div>

              <div className="p-4 text-xs space-y-2 flex-1">
                <div className="flex items-center justify-between">
                  <span className="font-bold text-slate-900">{rec.farmer_name}</span>
                  <span className="font-mono text-[11px] text-slate-500">{rec.farmer_id}</span>
                </div>
                <p className="text-slate-600 font-medium">
                  Parcel #{rec.parcel_number} • {rec.village_name}, {rec.district_id}
                </p>
                <div className="grid grid-cols-2 gap-1.5 text-[11px] text-slate-600 pt-1 border-t border-slate-200/70">
                  <div>
                    <span className="text-slate-400 block text-[10px]">Registered GPS</span>
                    <span className="font-mono">{Number(rec.registered_latitude).toFixed(4)}, {Number(rec.registered_longitude).toFixed(4)}</span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px]">Device GPS</span>
                    <span className="font-mono">
                      {rec.captured_latitude != null
                        ? `${Number(rec.captured_latitude).toFixed(4)}, ${Number(rec.captured_longitude).toFixed(4)}`
                        : 'Unavailable'}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px]">Distance / Accuracy</span>
                    <span className="font-semibold text-slate-800">
                      {rec.distance_meters != null ? `${rec.distance_meters}m` : 'N/A'} / {rec.gps_accuracy != null ? `±${rec.gps_accuracy}m` : 'N/A'}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px]">EXIF GPS</span>
                    <span className="font-mono">
                      {rec.exif_latitude != null ? `${Number(rec.exif_latitude).toFixed(4)}, ${Number(rec.exif_longitude).toFixed(4)}` : 'Missing'}
                    </span>
                  </div>
                </div>
                <div className="text-[10px] text-slate-400 pt-1">
                  Submitted: {new Date(rec.submitted_at).toLocaleString()}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {selectedRecord && (
        <AdminLandVerificationDetailModal
          record={selectedRecord}
          onClose={() => setSelectedRecord(null)}
          onStatusUpdated={() => loadVerifications()}
        />
      )}
    </div>
  );
}
