import React, { useEffect, useState, useMemo, useRef } from 'react';
import { MapContainer, TileLayer, Marker, Popup, Circle, GeoJSON, useMap, useMapEvents } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import L from 'leaflet';
import { Layers, ZoomIn, ZoomOut, RotateCcw, Eye, Flame } from 'lucide-react';

// Create custom crop symbol icon with emoji, status color badge, and shadow
// Green: Healthy, Yellow: Moderate, Red: Critical, Orange: Not Verified, Dark red: Disease Detected
function createCropMarkerIcon(emoji, statusColor, isSelected) {
  const borderStyle = isSelected ? 'border: 3px solid #facc15; transform: scale(1.3); z-index: 1000;' : 'border: 2px solid white;';
  const displayEmoji = emoji || '🌱';
  const bgColor = statusColor || '#10b981';

  return new L.DivIcon({
    className: 'custom-crop-marker',
    html: `
      <div style="
        background-color: ${bgColor};
        width: 34px;
        height: 34px;
        border-radius: 50%;
        display: flex;
        align-items: center;
        justify-content: center;
        box-shadow: 0 4px 12px rgba(0,0,0,0.45);
        font-size: 16px;
        line-height: 1;
        transition: all 0.2s ease;
        ${borderStyle}
      ">
        <span style="display:inline-block; user-select:none;">${displayEmoji}</span>
      </div>
    `,
    iconSize: [34, 34],
    iconAnchor: [17, 34],
    popupAnchor: [0, -32]
  });
}

function createClusterIcon(count, hasHighRisk) {
  const bg = hasHighRisk ? '#dc2626' : '#059669';
  const size = count >= 100 ? 44 : count >= 20 ? 38 : 32;
  return new L.DivIcon({
    className: 'custom-cluster-marker',
    html: `<div style="
      background: ${bg};
      color: white;
      width: ${size}px;
      height: ${size}px;
      border-radius: 9999px;
      display: flex;
      align-items: center;
      justify-content: center;
      font-weight: 800;
      font-size: 12px;
      border: 3px solid rgba(255,255,255,0.92);
      box-shadow: 0 4px 12px rgba(0,0,0,0.4);
    ">${count}</div>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2]
  });
}

function MapViewportTracker({ onViewportChange, onZoomChange }) {
  const timerRef = useRef(null);
  const map = useMapEvents({
    moveend: () => {
      const z = map.getZoom();
      onZoomChange(z);
      if (timerRef.current) clearTimeout(timerRef.current);
      timerRef.current = setTimeout(() => {
        const b = map.getBounds();
        onViewportChange({
          min_lat: Number(b.getSouth().toFixed(5)),
          max_lat: Number(b.getNorth().toFixed(5)),
          min_lng: Number(b.getWest().toFixed(5)),
          max_lng: Number(b.getEast().toFixed(5))
        });
      }, 300);
    },
    zoomend: () => {
      onZoomChange(map.getZoom());
    }
  });
  return null;
}

function MapFlyTo({ center, zoom = 14 }) {
  const map = useMap();
  useEffect(() => {
    if (center && center[0] && center[1]) {
      map.flyTo(center, zoom, { duration: 1.0 });
    }
  }, [center, zoom, map]);
  return null;
}

function MapControls({ onResetView, initialCenter, initialZoom = 13 }) {
  const map = useMap();
  return (
    <div className="absolute top-4 right-4 z-[1000] flex flex-col gap-2">
      <div className="bg-white/95 backdrop-blur-md rounded-2xl shadow-lg border border-slate-200/90 p-1 flex flex-col items-center">
        <button
          onClick={() => map.zoomIn()}
          title="Zoom In"
          className="w-9 h-9 flex items-center justify-center rounded-xl text-slate-700 hover:text-emerald-700 hover:bg-emerald-50 active:scale-95 transition-all"
        >
          <ZoomIn className="w-5 h-5" />
        </button>
        <div className="w-6 h-px bg-slate-200 my-0.5" />
        <button
          onClick={() => map.zoomOut()}
          title="Zoom Out"
          className="w-9 h-9 flex items-center justify-center rounded-xl text-slate-700 hover:text-emerald-700 hover:bg-emerald-50 active:scale-95 transition-all"
        >
          <ZoomOut className="w-5 h-5" />
        </button>
      </div>

      <button
        onClick={() => {
          map.flyTo(initialCenter, initialZoom, { duration: 0.8 });
          if (onResetView) onResetView();
        }}
        title="Reset Map View"
        className="w-11 h-11 bg-white/95 backdrop-blur-md rounded-2xl shadow-lg border border-slate-200/90 flex items-center justify-center text-slate-700 hover:text-emerald-700 hover:bg-emerald-50 active:scale-95 transition-all"
      >
        <RotateCcw className="w-5 h-5" />
      </button>
    </div>
  );
}

export default function AdminCropMap({
  markers = [],
  center = [9.2463, 77.3798],
  selectedRecord = null,
  onSelectRecord = () => {},
  onViewRecordDetail = () => {},
  onViewportChange = null,
  cadastralGeojson = null,
  showCadastral = true,
  showHeatmap = false,
  onToggleHeatmap = () => {},
  mapLayer = 'satellite',
  onToggleMapLayer = () => {}
}) {
  const [mapCenter, setMapCenter] = useState(center);
  const [zoomLevel, setZoomLevel] = useState(13);
  const [currentZoom, setCurrentZoom] = useState(13);
  const [cadastralVisible, setCadastralVisible] = useState(showCadastral);

  useEffect(() => {
    if (center && center[0] && center[1]) {
      setMapCenter(center);
    }
  }, [center]);

  const validMarkers = useMemo(
    () => markers.filter(m => m && m.lat && m.lng && !isNaN(m.lat) && !isNaN(m.lng)),
    [markers]
  );

  // Spatial grid clustering when zoomed out (< 14) and marker count > 60
  const clusteredItems = useMemo(() => {
    if (currentZoom >= 14 || validMarkers.length <= 60) {
      return validMarkers.map((m) => ({ type: 'marker', data: m }));
    }
    const cellDeg = currentZoom <= 10 ? 0.08 : currentZoom <= 12 ? 0.03 : 0.015;
    const buckets = new Map();
    for (const m of validMarkers) {
      const cx = Math.floor(Number(m.lat) / cellDeg);
      const cy = Math.floor(Number(m.lng) / cellDeg);
      const key = `${cx}:${cy}`;
      if (!buckets.has(key)) buckets.set(key, []);
      buckets.get(key).push(m);
    }
    const items = [];
    buckets.forEach((group, key) => {
      if (group.length === 1) {
        items.push({ type: 'marker', data: group[0] });
      } else {
        const avgLat = group.reduce((s, g) => s + Number(g.lat), 0) / group.length;
        const avgLng = group.reduce((s, g) => s + Number(g.lng), 0) / group.length;
        const hasHighRisk = group.some((g) => g.priority === 'HIGH' || (g.disease_status && g.disease_status.includes('Detected')));
        items.push({
          type: 'cluster',
          id: key,
          lat: avgLat,
          lng: avgLng,
          count: group.length,
          hasHighRisk,
          sample: group[0]
        });
      }
    });
    return items;
  }, [validMarkers, currentZoom]);

  const heatmapPoints = useMemo(() => {
    if (!showHeatmap) return [];
    return validMarkers.filter(
      (m) => m.priority === 'HIGH' || m.health_status === 'Critical' || (m.disease_status && m.disease_status.includes('Detected'))
    ).slice(0, 350);
  }, [validMarkers, showHeatmap]);

  // Handle marker selection
  const handleMarkerClick = (marker) => {
    onSelectRecord(marker);
    if (marker.lat && marker.lng) {
      setMapCenter([marker.lat, marker.lng]);
      setZoomLevel(16);
    }
  };

  return (
    <div className="relative w-full h-[620px] rounded-3xl overflow-hidden shadow-sm border border-slate-200 bg-slate-900">
      <MapContainer
        center={mapCenter}
        zoom={zoomLevel}
        scrollWheelZoom={true}
        className="w-full h-full"
        style={{ background: '#0f172a' }}
      >
        <MapFlyTo center={mapCenter} zoom={zoomLevel} />
        {onViewportChange && (
          <MapViewportTracker
            onViewportChange={onViewportChange}
            onZoomChange={setCurrentZoom}
          />
        )}

        {/* Base Tile Layer */}
        {mapLayer === 'satellite' ? (
          <TileLayer
            attribution='&copy; <a href="https://www.esri.com/">Esri</a> &mdash; Source: Esri, Maxar, Earthstar Geographics'
            url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
            maxZoom={19}
          />
        ) : (
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            maxZoom={19}
          />
        )}

        {/* Optional Cadastral FMB Land Parcel Polygons */}
        {cadastralVisible && cadastralGeojson && cadastralGeojson.features && (
          <GeoJSON
            key={JSON.stringify(cadastralGeojson.features.length)}
            data={cadastralGeojson}
            style={() => ({
              color: '#38bdf8',
              weight: 1.5,
              opacity: 0.8,
              fillColor: '#0284c7',
              fillOpacity: 0.12,
              dashArray: '3, 4'
            })}
            onEachFeature={(feature, layer) => {
              const p = feature.properties || {};
              layer.bindTooltip(`Survey #${p.survey_no || 'N/A'} (${p.vil_name || ''})`, {
                permanent: false,
                direction: 'top',
                className: 'bg-slate-900 text-white text-xs px-2 py-1 rounded shadow-md font-mono'
              });
            }}
          />
        )}

        {/* Disease & High-Risk GIS Heatmap Overlay */}
        {showHeatmap && heatmapPoints.map((m) => (
          <Circle
            key={`heat-${m.id}`}
            center={[Number(m.lat), Number(m.lng)]}
            radius={280}
            pathOptions={{
              color: 'transparent',
              fillColor: m.disease_status && m.disease_status.includes('Detected') ? '#991b1b' : '#ef4444',
              fillOpacity: 0.28
            }}
          />
        ))}

        {/* Interactive Crop Markers & Spatial Clusters */}
        {clusteredItems.map((item) => {
          if (item.type === 'cluster') {
            return (
              <Marker
                key={`cluster-${item.id}`}
                position={[item.lat, item.lng]}
                icon={createClusterIcon(item.count, item.hasHighRisk)}
                eventHandlers={{
                  click: () => {
                    setMapCenter([item.lat, item.lng]);
                    setZoomLevel(Math.min(16, currentZoom + 2));
                  }
                }}
              />
            );
          }
          const m = item.data;
          const isSelected = selectedRecord?.id === m.id;
          return (
            <Marker
              key={m.id || `marker-${m.lat}-${m.lng}`}
              position={[Number(m.lat), Number(m.lng)]}
              icon={createCropMarkerIcon(m.crop_emoji, m.marker_color || m.crop_color, isSelected)}
              eventHandlers={{
                click: () => handleMarkerClick(m)
              }}
            >
              <Popup className="custom-popup" minWidth={300}>
                <div className="p-3 text-slate-800 space-y-2.5">
                  {/* Top Badge: Crop, Priority, Verification */}
                  <div className="flex items-center justify-between gap-2 border-b border-slate-100 pb-2">
                    <div className="flex items-center gap-1.5 font-bold text-slate-900 text-sm">
                      <span className="text-xl">{m.crop_emoji}</span>
                      <span>{m.crop}</span>
                    </div>
                    <div className="flex items-center gap-1">
                      <span className={`text-[10px] font-black uppercase px-2 py-0.5 rounded-md ${
                        m.priority === 'HIGH'
                          ? 'bg-rose-100 text-rose-800 border border-rose-300'
                          : m.priority === 'MEDIUM'
                          ? 'bg-amber-100 text-amber-800 border border-amber-300'
                          : 'bg-emerald-100 text-emerald-800 border border-emerald-300'
                      }`}>
                        {m.priority || 'LOW'}
                      </span>
                      <span className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full ${
                        m.verification_status === 'Verified'
                          ? 'bg-emerald-100 text-emerald-800'
                          : m.verification_status === 'Rejected'
                          ? 'bg-slate-200 text-slate-800'
                          : 'bg-orange-100 text-orange-800'
                      }`}>
                        {m.verification_status}
                      </span>
                    </div>
                  </div>

                  {/* Priority Trigger Banner */}
                  {m.priority_reason && (
                    <div className={`p-2 rounded-xl text-[11px] leading-tight font-medium ${
                      m.priority === 'HIGH' 
                        ? 'bg-rose-50 text-rose-900 border border-rose-200'
                        : 'bg-amber-50 text-amber-900 border border-amber-200'
                    }`}>
                      <span className="font-bold">Alert Trigger:</span> {m.priority_reason}
                    </div>
                  )}

                  {/* Parcel Details Grid */}
                  <div className="grid grid-cols-2 gap-x-2 gap-y-1.5 text-xs text-slate-600">
                    <div>
                      <span className="text-slate-400 block text-[10px] uppercase font-bold">Survey No</span>
                      <span className="font-mono font-semibold text-slate-900">#{m.survey_number} / {m.sub_division}</span>
                    </div>
                    <div>
                      <span className="text-slate-400 block text-[10px] uppercase font-bold">Parcel ID</span>
                      <span className="font-mono text-[11px] text-slate-800">{m.parcel_id}</span>
                    </div>
                    <div>
                      <span className="text-slate-400 block text-[10px] uppercase font-bold">Village</span>
                      <span className="font-medium text-slate-900">{m.village}</span>
                    </div>
                    <div>
                      <span className="text-slate-400 block text-[10px] uppercase font-bold">Taluk / District</span>
                      <span className="font-medium text-slate-900">{m.taluk}, {m.district}</span>
                    </div>
                    <div>
                      <span className="text-slate-400 block text-[10px] uppercase font-bold">Health Condition</span>
                      <span className={`font-black ${
                        m.health_score === null 
                          ? 'text-slate-600'
                          : m.health_score >= 80 
                          ? 'text-emerald-700' 
                          : m.health_score >= 50 
                          ? 'text-amber-700' 
                          : 'text-rose-700'
                      }`}>
                        {m.health_score !== null ? `${m.health_score}% (${m.health_status})` : 'Data Unavailable'}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-400 block text-[10px] uppercase font-bold">Disease / Pest</span>
                      <span className={`font-semibold ${
                        m.disease_status === 'No Disease Detected' ? 'text-slate-700' : 'text-rose-700 font-bold'
                      }`}>
                        {m.disease_status || 'None'}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-400 block text-[10px] uppercase font-bold">Cultivated Area</span>
                      <span className="font-bold text-emerald-700">{m.area_acres} Acres</span>
                    </div>
                    <div>
                      <span className="text-slate-400 block text-[10px] uppercase font-bold">Farmer (Masked)</span>
                      <span className="text-slate-700 font-mono text-[11px]">{m.farmer_name_masked}</span>
                    </div>
                  </div>

                  {/* Action Button */}
                  <button
                    onClick={() => onViewRecordDetail(m.id)}
                    className="w-full mt-2 py-1.5 px-3 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold flex items-center justify-center gap-1.5 shadow-sm transition-colors cursor-pointer"
                  >
                    <Eye className="w-3.5 h-3.5" />
                    <span>View Full Parcel Record</span>
                  </button>
                </div>
              </Popup>
            </Marker>
          );
        })}

        {/* Custom Map Zoom Controls */}
        <MapControls
          initialCenter={center}
          initialZoom={13}
          onResetView={() => {
            setMapCenter(center);
            setZoomLevel(13);
          }}
        />
      </MapContainer>

      {/* Map Layer Switcher & Cadastral Toggle (Top Left) */}
      <div className="absolute top-4 left-4 z-[1000] flex items-center gap-2">
        <button
          onClick={onToggleMapLayer}
          className="bg-white/95 backdrop-blur-md rounded-2xl shadow-lg border border-slate-200/90 px-3 py-2 flex items-center gap-2 text-xs font-bold text-slate-800 hover:bg-slate-100 transition-all cursor-pointer"
        >
          <Layers className="w-4 h-4 text-emerald-600" />
          <span>{mapLayer === 'satellite' ? 'Satellite Imagery' : 'Street Map'}</span>
        </button>

        <button
          onClick={() => setCadastralVisible((v) => !v)}
          className={`backdrop-blur-md rounded-2xl shadow-lg border px-3 py-2 flex items-center gap-2 text-xs font-medium transition-all cursor-pointer ${
            cadastralVisible
              ? 'bg-white/95 border-slate-200/90 text-slate-700'
              : 'bg-slate-800/80 border-slate-700 text-slate-300'
          }`}
        >
          <span className={`w-2.5 h-2.5 rounded-full ${cadastralVisible ? 'bg-sky-500' : 'bg-slate-500'}`} />
          <span>{cadastralVisible ? 'Cadastral On' : 'Cadastral Off'}</span>
        </button>

        <button
          onClick={onToggleHeatmap}
          className={`backdrop-blur-md rounded-2xl shadow-lg border px-3 py-2 flex items-center gap-2 text-xs font-bold transition-all cursor-pointer ${
            showHeatmap
              ? 'bg-rose-600 border-rose-500 text-white'
              : 'bg-white/95 border-slate-200/90 text-slate-700 hover:bg-rose-50'
          }`}
        >
          <Flame className="w-3.5 h-3.5" />
          <span>{showHeatmap ? 'Heatmap On' : 'Disease Heatmap'}</span>
        </button>

        {/* Status Color Legend */}
        <div className="hidden lg:flex items-center gap-2.5 bg-white/95 backdrop-blur-md rounded-2xl shadow-lg border border-slate-200/90 px-3 py-1.5 text-[11px] font-bold text-slate-700">
          <span className="text-slate-400 uppercase text-[9px]">Legend:</span>
          <span className="flex items-center gap-1"><span className="w-2.5 h-2.5 rounded-full bg-emerald-600" />Healthy</span>
          <span className="flex items-center gap-1"><span className="w-2.5 h-2.5 rounded-full bg-yellow-500" />Moderate</span>
          <span className="flex items-center gap-1"><span className="w-2.5 h-2.5 rounded-full bg-rose-500" />Critical</span>
          <span className="flex items-center gap-1"><span className="w-2.5 h-2.5 rounded-full bg-orange-500" />Unverified</span>
          <span className="flex items-center gap-1"><span className="w-2.5 h-2.5 rounded-full bg-red-800" />Disease</span>
        </div>
      </div>

      {/* Bottom Map Stats Overlay */}
      <div className="absolute bottom-4 left-4 z-[1000] bg-slate-900/90 backdrop-blur-md text-white text-xs px-4 py-2.5 rounded-2xl border border-slate-700/80 shadow-xl flex items-center gap-4">
        <div>
          <span className="text-slate-400 text-[10px] uppercase font-bold block">Rendered Crop Markers</span>
          <span className="font-bold text-emerald-400 font-mono text-sm">{markers.length.toLocaleString()} Parcels</span>
        </div>
        <div className="w-px h-6 bg-slate-700" />
        <div>
          <span className="text-slate-400 text-[10px] uppercase font-bold block">Current Focus</span>
          <span className="font-medium text-slate-200 text-xs">
            {center[0] && center[1] ? `${center[0].toFixed(3)}°N, ${center[1].toFixed(3)}°E` : 'Tamil Nadu'}
          </span>
        </div>
      </div>
    </div>
  );
}
