import React, { useState, useEffect, useCallback } from 'react';
import { Satellite, Droplets, AlertTriangle, RefreshCw, CheckCircle2, Clock, XCircle } from 'lucide-react';
import { api } from '../services/api';

export default function AdminGeospatialAlertsSection({ districtFilter = 'ALL' }) {
  const [alertsData, setAlertsData] = useState({ total: 0, alerts: [], audit_log: [] });
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [loading, setLoading] = useState(false);

  const loadAlerts = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getWaterStressAlerts(districtFilter, statusFilter);
      if (res) setAlertsData(res);
    } finally {
      setLoading(false);
    }
  }, [districtFilter, statusFilter]);

  useEffect(() => {
    loadAlerts();
  }, [loadAlerts]);

  const handleStatusChange = async (alertId, newStatus) => {
    try {
      await api.updateWaterStressAlert(alertId, {
        status: newStatus,
        officer_id: 'ADMIN-OFFICER-01',
        notes: `Marked ${newStatus} by Admin Officer`
      });
      await loadAlerts();
    } catch (e) {
      console.error('Failed updating alert status:', e);
    }
  };

  return (
    <div className="bg-white rounded-3xl p-6 border border-slate-200/80 shadow-xs space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-100">
        <div className="flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-xl bg-sky-100 text-sky-800 flex items-center justify-center">
            <Droplets className="w-4 h-4 text-sky-700" />
          </div>
          <div>
            <h3 className="font-bold text-slate-900 text-sm">
              Satellite Crop Health &amp; Water Stress Alerts
            </h3>
            <p className="text-xs text-slate-500">
              Deduplicated parcel-level vegetation decline (NDVI) &amp; water stress alerts with officer workflow
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="py-1.5 px-2.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-medium"
          >
            <option value="ALL">All Alert Statuses</option>
            <option value="Pending">Pending</option>
            <option value="Under Review">Under Review</option>
            <option value="Field Inspection Required">Field Inspection Required</option>
            <option value="Resolved">Resolved</option>
            <option value="False Alert">False Alert</option>
          </select>
          <button
            onClick={loadAlerts}
            className="px-3 py-1.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {alertsData.alerts?.length === 0 ? (
        <div className="p-6 text-center rounded-2xl bg-slate-50 border border-dashed border-slate-300 text-xs text-slate-500">
          No active satellite vegetation decline or high water-stress alerts yet. Alerts are automatically generated when parcels are analyzed via unified geospatial intelligence.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {alertsData.alerts.map((alt) => (
            <div key={alt.alert_id} className="p-4 rounded-2xl border border-slate-200 bg-slate-50/70 space-y-2.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="font-mono font-bold text-slate-900">{alt.alert_id}</span>
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-rose-100 text-rose-800">
                    {alt.priority}
                  </span>
                </div>
                <span className="px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-white border border-slate-200 text-slate-800">
                  {alt.status}
                </span>
              </div>
              <p className="font-semibold text-slate-900">
                Survey #{alt.survey_number} • {alt.village}, {alt.district} ({alt.crop_name || 'Unknown Crop'})
              </p>
              <p className="text-slate-700">{alt.summary}</p>
              <p className="text-[11px] text-slate-500">
                Observed: {alt.observation_date} • {alt.recommended_action}
              </p>
              <div className="flex flex-wrap items-center gap-1.5 pt-2 border-t border-slate-200/70">
                {['Under Review', 'Field Inspection Required', 'Resolved', 'False Alert'].map((st) => (
                  <button
                    key={st}
                    onClick={() => handleStatusChange(alt.alert_id, st)}
                    className="px-2.5 py-1 rounded-lg bg-white hover:bg-emerald-50 border border-slate-200 text-[11px] font-semibold text-slate-700 cursor-pointer"
                  >
                    {st}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
