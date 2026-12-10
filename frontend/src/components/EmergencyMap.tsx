/**
 * Interactive Leaflet + OpenStreetMap Emergency Map Component (T-020 & T-050).
 * Supports severity pins, hotspot heatmap circles, spatial 1.5km clustering, and resource markers.
 */

import React, { useEffect, useRef, useState } from "react";
import L from "leaflet";
import type { IncidentSummary, ResourceItem } from "../api/client";

type MapLayerMode = "pins" | "heatmap" | "clusters";

interface EmergencyMapProps {
  incidents: IncidentSummary[];
  resources?: ResourceItem[];
  selectedIncidentId?: string | null;
  onSelectIncident?: (incident: IncidentSummary) => void;
  center?: [number, number];
  zoom?: number;
}

const SEVERITY_COLORS: Record<string, string> = {
  CRITICAL: "#f43f5e",
  HIGH: "#f97316",
  MEDIUM: "#eab308",
  LOW: "#10b981",
};

const SEVERITY_RANK: Record<string, number> = {
  CRITICAL: 4,
  HIGH: 3,
  MEDIUM: 2,
  LOW: 1,
};

function haversineKm(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const R = 6371;
  const toRad = (deg: number) => (deg * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLon = toRad(lon2 - lon1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

interface SpatialCluster {
  lat: number;
  lon: number;
  incidents: IncidentSummary[];
  maxSeverity: string;
  totalVictims: number;
}

function buildSpatialClusters(incidents: IncidentSummary[], radiusKm = 1.5): SpatialCluster[] {
  const geoIncidents = incidents.filter((i) => i.location_lat != null && i.location_lon != null);
  const visited = new Set<string>();
  const clusters: SpatialCluster[] = [];

  for (const seed of geoIncidents) {
    if (visited.has(seed.id)) continue;
    visited.add(seed.id);

    const group: IncidentSummary[] = [seed];
    for (const candidate of geoIncidents) {
      if (visited.has(candidate.id)) continue;
      const dist = haversineKm(
        seed.location_lat!,
        seed.location_lon!,
        candidate.location_lat!,
        candidate.location_lon!
      );
      if (dist <= radiusKm) {
        visited.add(candidate.id);
        group.push(candidate);
      }
    }

    const avgLat = group.reduce((acc, item) => acc + item.location_lat!, 0) / group.length;
    const avgLon = group.reduce((acc, item) => acc + item.location_lon!, 0) / group.length;
    const totalVictims = group.reduce((acc, item) => acc + (item.people_affected || 0), 0);
    const maxSeverity = group.reduce((best, item) => {
      return (SEVERITY_RANK[item.severity] || 0) > (SEVERITY_RANK[best] || 0) ? item.severity : best;
    }, group[0].severity);

    clusters.push({
      lat: avgLat,
      lon: avgLon,
      incidents: group,
      maxSeverity,
      totalVictims,
    });
  }

  return clusters;
}

export const EmergencyMap: React.FC<EmergencyMapProps> = ({
  incidents,
  resources = [],
  selectedIncidentId,
  onSelectIncident,
  center = [28.6139, 77.2090], // Default center (Delhi / NCR)
  zoom = 12,
}) => {
  const [layerMode, setLayerMode] = useState<MapLayerMode>("pins");
  const mapContainerRef = useRef<HTMLDivElement>(null);
  const mapInstanceRef = useRef<L.Map | null>(null);
  const markersLayerRef = useRef<L.LayerGroup | null>(null);

  // Initialize Map
  useEffect(() => {
    if (!mapContainerRef.current || mapInstanceRef.current) return;

    const map = L.map(mapContainerRef.current, {
      center,
      zoom,
      zoomControl: false,
    });

    // OpenStreetMap tile layer (zero cost)
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      maxZoom: 19,
    }).addTo(map);

    L.control.zoom({ position: "bottomright" }).addTo(map);

    const layerGroup = L.layerGroup().addTo(map);
    mapInstanceRef.current = map;
    markersLayerRef.current = layerGroup;

    return () => {
      map.remove();
      mapInstanceRef.current = null;
    };
  }, []); // oxlint-disable-line react-hooks/exhaustive-deps

  // Sync center and zoom changes dynamically
  useEffect(() => {
    if (mapInstanceRef.current) {
      mapInstanceRef.current.setView(center, zoom);
    }
  }, [center, zoom]);

  // Update map layers when incidents, resources, selection, or mode changes
  useEffect(() => {
    if (!mapInstanceRef.current || !markersLayerRef.current) return;

    markersLayerRef.current.clearLayers();
    const map = mapInstanceRef.current;

    // 1. Heatmap Intensity Rings (T-050)
    if (layerMode === "heatmap") {
      incidents.forEach((inc) => {
        if (inc.location_lat == null || inc.location_lon == null) return;
        const color = SEVERITY_COLORS[inc.severity] || "#38bdf8";
        const weight = Math.max(0.35, (inc.priority_score || 50) / 100);
        const baseRadius = 550 + (inc.people_affected || 2) * 35;

        // Outer soft glow ring
        L.circle([inc.location_lat, inc.location_lon], {
          radius: baseRadius * 1.6,
          color: "transparent",
          fillColor: color,
          fillOpacity: 0.14 * weight,
        }).addTo(markersLayerRef.current!);

        // Inner high-density core
        L.circle([inc.location_lat, inc.location_lon], {
          radius: baseRadius * 0.75,
          color: color,
          weight: 1,
          opacity: 0.45,
          fillColor: color,
          fillOpacity: 0.34 * weight,
        }).addTo(markersLayerRef.current!);
      });
    }

    // 2. Spatial Clusters Mode (T-050)
    if (layerMode === "clusters") {
      const clusters = buildSpatialClusters(incidents, 1.5);
      clusters.forEach((cluster) => {
        const color = SEVERITY_COLORS[cluster.maxSeverity] || "#38bdf8";
        const count = cluster.incidents.length;
        const size = count > 1 ? 38 : 24;

        // Subtle 1.5km clustering radius perimeter
        if (count > 1) {
          L.circle([cluster.lat, cluster.lon], {
            radius: 1500,
            color: color,
            weight: 1,
            dashArray: "4 4",
            fillColor: color,
            fillOpacity: 0.08,
          }).addTo(markersLayerRef.current!);
        }

        const html = `
          <div style="
            width:${size}px; height:${size}px; border-radius:50%;
            background:${color}dd; border:2px solid #fff;
            display:flex; align-items:center; justify-content:center;
            font-weight:800; font-size:${count > 1 ? "13px" : "11px"}; color:#fff;
            box-shadow:0 0 14px ${color};
          ">
            ${count}
          </div>
        `;

        const icon = L.divIcon({
          className: "custom-cluster-pin",
          html,
          iconSize: [size, size],
          iconAnchor: [size / 2, size / 2],
        });

        const marker = L.marker([cluster.lat, cluster.lon], { icon });
        marker.bindPopup(`
          <div style="font-family:inherit; padding:4px; min-width:190px;">
            <div style="font-size:10px; font-weight:700; color:${color}; text-transform:uppercase; margin-bottom:4px;">
              1.5km Hotspot Cluster (${cluster.maxSeverity})
            </div>
            <div style="font-size:13px; font-weight:700; color:#fff; margin-bottom:4px;">
              ${count} Incident(s) • ${cluster.totalVictims} Victims
            </div>
            <div style="font-size:11px; color:#cbd5e1;">
              ${cluster.incidents.map((i) => `• ${i.title.slice(0, 36)}`).join("<br/>")}
            </div>
          </div>
        `);

        marker.on("click", () => {
          map.setView([cluster.lat, cluster.lon], Math.max(map.getZoom(), 14));
          if (count === 1 && onSelectIncident) {
            onSelectIncident(cluster.incidents[0]);
          }
        });

        markersLayerRef.current?.addLayer(marker);
      });
    } else {
      // 3. Individual Incident Markers (pins & heatmap modes)
      incidents.forEach((inc) => {
        if (inc.location_lat == null || inc.location_lon == null) return;

        const color = SEVERITY_COLORS[inc.severity] || "#38bdf8";
        const isSelected = inc.id === selectedIncidentId;
        const size = isSelected ? 24 : layerMode === "heatmap" ? 12 : 16;
        const pulseHtml =
          inc.severity === "CRITICAL" && layerMode === "pins"
            ? `<span style="position:absolute; width:100%; height:100%; border-radius:50%; background:${color}; opacity:0.6; animation:pulse-ring 1.8s infinite;"></span>`
            : "";

        const iconHtml = `
          <div style="position:relative; width:${size}px; height:${size}px; display:flex; align-items:center; justify-content:center;">
            ${pulseHtml}
            <div style="width:${size}px; height:${size}px; border-radius:50%; background:${color}; border:2px solid #ffffff; box-shadow:0 0 10px ${color};"></div>
          </div>
        `;

        const customIcon = L.divIcon({
          className: "custom-incident-pin",
          html: iconHtml,
          iconSize: [size, size],
          iconAnchor: [size / 2, size / 2],
        });

        const marker = L.marker([inc.location_lat, inc.location_lon], { icon: customIcon });

        const popupContent = document.createElement("div");
        popupContent.style.minWidth = "200px";
        popupContent.innerHTML = `
          <div style="font-family:inherit; padding:4px;">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;">
              <span style="font-size:10px; font-weight:700; text-transform:uppercase; color:${color}; padding:2px 6px; border-radius:4px; background:${color}22;">
                ${inc.severity}
              </span>
              <span style="font-size:11px; text-transform:capitalize; color:#94a3b8;">${inc.category}</span>
            </div>
            <h4 style="font-size:13px; font-weight:700; margin:0 0 6px 0; color:#f8fafc; line-height:1.3;">
              ${inc.title}
            </h4>
            <p style="font-size:11px; color:#cbd5e1; margin:0 0 8px 0; max-height:45px; overflow:hidden;">
              ${inc.location_text || "Coordinates verified"}
            </p>
            <button id="inspect-btn-${inc.id}" style="width:100%; background:#2563eb; color:#fff; border:none; padding:6px 10px; font-size:11px; font-weight:600; border-radius:6px; cursor:pointer;">
              Inspect Triage Details &rarr;
            </button>
          </div>
        `;

        marker.bindPopup(popupContent);
        marker.on("popupopen", () => {
          const btn = document.getElementById(`inspect-btn-${inc.id}`);
          if (btn && onSelectIncident) {
            btn.onclick = () => {
              onSelectIncident(inc);
              marker.closePopup();
            };
          }
        });

        markersLayerRef.current?.addLayer(marker);
      });
    }

    // 4. Render Deployable Resource Markers
    resources.forEach((res) => {
      if (res.latitude == null || res.longitude == null) return;
      if (res.status === "offline") return;

      const resColor = res.status === "available" ? "#38bdf8" : "#94a3b8";
      const iconHtml = `
        <div style="width:14px; height:14px; border-radius:3px; background:${resColor}; border:2px solid #fff; transform:rotate(45deg); box-shadow:0 0 8px ${resColor};"></div>
      `;

      const resourceIcon = L.divIcon({
        className: "custom-resource-pin",
        html: iconHtml,
        iconSize: [14, 14],
        iconAnchor: [7, 7],
      });

      const marker = L.marker([res.latitude, res.longitude], { icon: resourceIcon });
      marker.bindPopup(`
        <div style="font-family:inherit; padding:4px;">
          <div style="font-size:10px; text-transform:uppercase; color:${resColor}; font-weight:700;">
            ${res.status} ${res.type}
          </div>
          <h4 style="font-size:13px; font-weight:700; color:#fff; margin:2px 0 4px 0;">${res.name}</h4>
          <div style="font-size:11px; color:#94a3b8;">Capacity: ${res.capacity} units</div>
        </div>
      `);

      markersLayerRef.current?.addLayer(marker);
    });
  }, [incidents, resources, selectedIncidentId, onSelectIncident, layerMode]);

  return (
    <div style={{ position: "relative", width: "100%", height: "100%", minHeight: "350px" }}>
      <div ref={mapContainerRef} style={{ width: "100%", height: "100%" }} />

      {/* GIS Layer Mode Toggle (T-050) */}
      <div
        style={{
          position: "absolute",
          top: "14px",
          left: "14px",
          zIndex: 1000,
          background: "rgba(15, 23, 42, 0.88)",
          backdropFilter: "blur(8px)",
          border: "1px solid rgba(255, 255, 255, 0.12)",
          padding: "4px",
          borderRadius: "8px",
          display: "flex",
          gap: "4px",
        }}
      >
        {(["pins", "heatmap", "clusters"] as MapLayerMode[]).map((mode) => (
          <button
            key={mode}
            type="button"
            onClick={() => setLayerMode(mode)}
            style={{
              padding: "5px 10px",
              fontSize: "11px",
              fontWeight: 700,
              textTransform: "capitalize",
              borderRadius: "6px",
              border: "none",
              cursor: "pointer",
              background: layerMode === mode ? "rgba(56, 189, 248, 0.25)" : "transparent",
              color: layerMode === mode ? "#fff" : "#94a3b8",
            }}
          >
            {mode === "pins" ? "Live Pins" : mode === "heatmap" ? "Heatmap" : "1.5km Clusters"}
          </button>
        ))}
      </div>

      {/* Map Legend Overlay */}
      <div
        style={{
          position: "absolute",
          top: "14px",
          right: "14px",
          zIndex: 1000,
          background: "rgba(15, 23, 42, 0.85)",
          backdropFilter: "blur(8px)",
          border: "1px solid rgba(255, 255, 255, 0.1)",
          padding: "8px 12px",
          borderRadius: "8px",
          fontSize: "11px",
          display: "flex",
          gap: "12px",
          alignItems: "center",
        }}
      >
        <span style={{ display: "flex", alignItems: "center", gap: "5px" }}>
          <span style={{ width: "8px", height: "8px", borderRadius: "50%", background: "#f43f5e" }}></span> Critical
        </span>
        <span style={{ display: "flex", alignItems: "center", gap: "5px" }}>
          <span style={{ width: "8px", height: "8px", borderRadius: "50%", background: "#f97316" }}></span> High
        </span>
        <span style={{ display: "flex", alignItems: "center", gap: "5px" }}>
          <span style={{ width: "8px", height: "8px", borderRadius: "50%", background: "#eab308" }}></span> Medium
        </span>
        <span style={{ display: "flex", alignItems: "center", gap: "5px" }}>
          <span style={{ width: "8px", height: "8px", borderRadius: "50%", background: "#38bdf8" }}></span> Resource
        </span>
      </div>
    </div>
  );
};
