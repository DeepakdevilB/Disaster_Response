/**
 * Rescue-Team Mobile / Field Responder View (T-045).
 * Displays assigned missions, OSM navigation directions, field notes, and status updates.
 */

import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  ClipboardCheck,
  Clock,
  ExternalLink,
  MapPin,
  Navigation,
  Play,
  RefreshCw,
  ShieldCheck,
  Truck,
  Users,
  XCircle,
} from "lucide-react";
import type { AssignmentItem, IncidentSummary, ResourceItem } from "../api/client";
import { api } from "../api/client";
import { MOCK_ASSIGNMENTS } from "../data/mockData";

interface RescuePortalProps {
  incidents: IncidentSummary[];
  resources: ResourceItem[];
  onRefresh: () => void;
}

const STATUS_BADGE: Record<string, { bg: string; color: string; label: string }> = {
  approved: { bg: "rgba(56, 189, 248, 0.18)", color: "#7dd3fc", label: "Dispatched (New)" },
  accepted: { bg: "rgba(234, 179, 8, 0.18)", color: "#fde047", label: "Accepted" },
  in_progress: { bg: "rgba(192, 132, 252, 0.2)", color: "#d8b4fe", label: "On Site / In Progress" },
  completed: { bg: "rgba(16, 185, 129, 0.2)", color: "#6ee7b7", label: "Completed" },
  cancelled: { bg: "rgba(244, 63, 94, 0.2)", color: "#fda4af", label: "Cancelled" },
};

export const RescuePortal: React.FC<RescuePortalProps> = ({
  incidents,
  resources,
  onRefresh,
}) => {
  const [assignments, setAssignments] = useState<AssignmentItem[]>(MOCK_ASSIGNMENTS);
  const [notesById, setNotesById] = useState<Record<string, string>>(() => {
    const initial: Record<string, string> = {};
    for (const item of MOCK_ASSIGNMENTS) {
      if (item.notes) initial[item.id] = item.notes;
    }
    return initial;
  });
  const [showCompleted, setShowCompleted] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const loadAssignments = async () => {
    setIsLoading(true);
    try {
      const live = await api.getMyAssignments();
      if (live && live.length > 0) {
        setAssignments(live);
      }
    } catch {
      // Keep mock assignments when API or rescue JWT is offline
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    let mounted = true;
    api.getMyAssignments()
      .then((live) => {
        if (mounted && live && live.length > 0) {
          setAssignments(live);
        }
      })
      .catch(() => {});
    return () => {
      mounted = false;
    };
  }, []);

  const handleTransition = async (
    assignment: AssignmentItem,
    nextStatus: "accepted" | "in_progress" | "completed" | "cancelled"
  ) => {
    setUpdatingId(assignment.id);
    setFeedback(null);
    const fieldNote = notesById[assignment.id]?.trim() || "";

    try {
      const updated = await api
        .updateAssignmentStatus(assignment.id, nextStatus, fieldNote || undefined)
        .catch(() => null);

      // oxlint-disable-next-line react/purity
      const nowIso = new Date().toISOString();
      setAssignments((prev) =>
        prev.map((a) =>
          a.id === assignment.id
            ? {
                ...a,
                status: updated?.status || nextStatus,
                notes: fieldNote || a.notes,
                completed_at: nextStatus === "completed" ? nowIso : a.completed_at,
              }
            : a
        )
      );
      setFeedback(`Mission updated to "${nextStatus.replace("_", " ")}".`);
      onRefresh();
    } finally {
      setUpdatingId(null);
    }
  };

  const visibleAssignments = assignments.filter((a) =>
    showCompleted ? true : a.status !== "completed" && a.status !== "cancelled"
  );

  const activeCount = assignments.filter(
    (a) => a.status === "approved" || a.status === "accepted" || a.status === "in_progress"
  ).length;

  return (
    <div style={{ maxWidth: "880px", margin: "0 auto", display: "flex", flexDirection: "column", gap: "18px" }}>
      {/* Mobile-friendly Header Card */}
      <div
        className="glass-panel"
        style={{
          padding: "18px 20px",
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: "12px",
          borderLeft: "4px solid var(--accent-cyan)",
        }}
      >
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <Navigation size={20} color="var(--accent-cyan)" />
            <h2 className="font-display" style={{ fontSize: "1.2rem", fontWeight: 800, color: "#fff" }}>
              Field Rescue Team Terminal (PWA)
            </h2>
          </div>
          <p style={{ fontSize: "0.82rem", color: "var(--text-secondary)", marginTop: "4px" }}>
            {activeCount} active dispatch mission(s) • Free OpenStreetMap turn-by-turn routing
          </p>
        </div>

        <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
          <button
            type="button"
            onClick={() => setShowCompleted((v) => !v)}
            className="btn-secondary"
            style={{ fontSize: "0.8rem", padding: "7px 12px" }}
          >
            <ClipboardCheck size={14} />
            {showCompleted ? "Hide Completed" : "Show History"}
          </button>

          <button
            type="button"
            onClick={loadAssignments}
            disabled={isLoading}
            className="btn-secondary"
            style={{ fontSize: "0.8rem", padding: "7px 12px" }}
          >
            <RefreshCw size={14} className={isLoading ? "spin-animation" : ""} />
            Sync
          </button>
        </div>
      </div>

      {feedback && (
        <div
          style={{
            padding: "10px 14px",
            background: "rgba(16, 185, 129, 0.16)",
            border: "1px solid rgba(16, 185, 129, 0.35)",
            borderRadius: "8px",
            color: "#6ee7b7",
            fontSize: "0.85rem",
            display: "flex",
            alignItems: "center",
            gap: "8px",
          }}
        >
          <ShieldCheck size={16} />
          <span>{feedback}</span>
        </div>
      )}

      {/* Missions List */}
      {visibleAssignments.length === 0 ? (
        <div className="glass-panel" style={{ padding: "48px 20px", textAlign: "center", color: "var(--text-muted)" }}>
          <CheckCircle2 size={36} color="#34d399" style={{ margin: "0 auto 10px auto", display: "block" }} />
          <div style={{ fontSize: "1rem", color: "#fff", fontWeight: 600 }}>All Assigned Missions Clear</div>
          <p style={{ fontSize: "0.84rem", marginTop: "4px" }}>
            Waiting for command authority dispatch orders.
          </p>
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
          {visibleAssignments.map((assignment) => {
            const incident = incidents.find((i) => i.id === assignment.incident_id);
            const resource = resources.find((r) => r.id === assignment.resource_id);
            const badge = STATUS_BADGE[assignment.status] || STATUS_BADGE.approved;
            const lat = incident?.location_lat;
            const lon = incident?.location_lon;
            const osmDirectionsUrl =
              lat != null && lon != null
                ? `https://www.openstreetmap.org/directions?to=${lat}%2C${lon}`
                : null;

            return (
              <div
                key={assignment.id}
                className="glass-panel"
                style={{
                  padding: "18px 20px",
                  borderLeft: `4px solid ${
                    incident?.severity === "CRITICAL"
                      ? "var(--sev-critical)"
                      : incident?.severity === "HIGH"
                      ? "var(--sev-high)"
                      : "var(--accent-cyan)"
                  }`,
                }}
              >
                {/* Mission Top Row */}
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", flexWrap: "wrap", gap: "10px", marginBottom: "10px" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                    <span
                      style={{
                        fontSize: "0.72rem",
                        fontWeight: 700,
                        textTransform: "uppercase",
                        padding: "3px 8px",
                        borderRadius: "6px",
                        background: badge.bg,
                        color: badge.color,
                      }}
                    >
                      {badge.label}
                    </span>
                    {incident && (
                      <span className={`badge-${incident.severity.toLowerCase()}`} style={{ fontSize: "0.7rem", fontWeight: 700, padding: "2px 8px", borderRadius: "4px" }}>
                        {incident.severity}
                      </span>
                    )}
                    {assignment.recommended_cost != null && (
                      <span style={{ fontSize: "0.75rem", fontFamily: "var(--font-mono)", color: "var(--text-muted)" }}>
                        Est. {Number(assignment.recommended_cost).toFixed(2)} km
                      </span>
                    )}
                  </div>

                  {assignment.assigned_at && (
                    <span style={{ fontSize: "0.75rem", color: "var(--text-muted)", display: "flex", alignItems: "center", gap: "4px" }}>
                      <Clock size={12} />
                      Dispatched {new Date(assignment.assigned_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                    </span>
                  )}
                </div>

                {/* Title & Location */}
                <h3 style={{ fontSize: "1.05rem", fontWeight: 700, color: "#fff", marginBottom: "6px" }}>
                  {incident?.title || assignment.incident_title || `Incident ${assignment.incident_id.slice(0, 8)}`}
                </h3>

                <div style={{ display: "flex", flexWrap: "wrap", gap: "14px", fontSize: "0.82rem", color: "var(--text-secondary)", marginBottom: "12px" }}>
                  <span style={{ display: "flex", alignItems: "center", gap: "5px" }}>
                    <Truck size={14} color="var(--accent-cyan)" />
                    Unit: <strong style={{ color: "#fff" }}>{resource?.name || assignment.resource_name || "Assigned Unit"}</strong>
                  </span>
                  <span style={{ display: "flex", alignItems: "center", gap: "5px" }}>
                    <MapPin size={14} color="#fb7185" />
                    {incident?.location_text || "GPS Coordinates Verified"}
                  </span>
                  {incident?.people_affected != null && (
                    <span style={{ display: "flex", alignItems: "center", gap: "5px" }}>
                      <Users size={14} color="#facc15" />
                      {incident.people_affected} affected
                    </span>
                  )}
                </div>

                {/* Navigation Link */}
                {osmDirectionsUrl && (
                  <div style={{ marginBottom: "12px" }}>
                    <a
                      href={osmDirectionsUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="btn-secondary"
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "6px",
                        fontSize: "0.82rem",
                        padding: "7px 12px",
                        textDecoration: "none",
                        color: "#38bdf8",
                        borderColor: "rgba(56, 189, 248, 0.35)",
                      }}
                    >
                      <Navigation size={14} />
                      Open Turn-by-Turn Route (OpenStreetMap)
                      <ExternalLink size={12} />
                    </a>
                  </div>
                )}

                {/* Field Notes */}
                <div style={{ marginBottom: "12px" }}>
                  <label style={{ display: "block", fontSize: "0.74rem", textTransform: "uppercase", color: "var(--text-muted)", fontWeight: 600, marginBottom: "4px" }}>
                    Field Responder Log / Situation Notes
                  </label>
                  <textarea
                    className="input-field"
                    rows={2}
                    placeholder="Record road closures, victim condition, or handoff notes..."
                    value={notesById[assignment.id] ?? assignment.notes ?? ""}
                    onChange={(e) =>
                      setNotesById((prev) => ({ ...prev, [assignment.id]: e.target.value }))
                    }
                    style={{ fontSize: "0.82rem" }}
                  />
                </div>

                {/* Mobile Action Buttons */}
                {assignment.status !== "completed" && assignment.status !== "cancelled" && (
                  <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                    {assignment.status === "approved" && (
                      <button
                        type="button"
                        disabled={updatingId === assignment.id}
                        onClick={() => handleTransition(assignment, "accepted")}
                        className="btn-primary"
                        style={{ fontSize: "0.82rem", padding: "8px 14px" }}
                      >
                        <CheckCircle2 size={14} />
                        Accept Mission
                      </button>
                    )}

                    {(assignment.status === "approved" || assignment.status === "accepted") && (
                      <button
                        type="button"
                        disabled={updatingId === assignment.id}
                        onClick={() => handleTransition(assignment, "in_progress")}
                        className="btn-secondary"
                        style={{ fontSize: "0.82rem", padding: "8px 14px", borderColor: "rgba(192, 132, 252, 0.45)", color: "#d8b4fe" }}
                      >
                        <Play size={14} />
                        Arrived / In Progress
                      </button>
                    )}

                    <button
                      type="button"
                      disabled={updatingId === assignment.id}
                      onClick={() => handleTransition(assignment, "completed")}
                      className="btn-primary"
                      style={{
                        fontSize: "0.82rem",
                        padding: "8px 14px",
                        background: "rgba(16, 185, 129, 0.25)",
                        border: "1px solid rgba(16, 185, 129, 0.5)",
                        color: "#6ee7b7",
                      }}
                    >
                      <ShieldCheck size={14} />
                      Mark Completed (Free Unit)
                    </button>

                    <button
                      type="button"
                      disabled={updatingId === assignment.id}
                      onClick={() => handleTransition(assignment, "cancelled")}
                      className="btn-secondary"
                      style={{ fontSize: "0.82rem", padding: "8px 12px", color: "#fda4af" }}
                    >
                      <XCircle size={14} />
                      Cancel
                    </button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
