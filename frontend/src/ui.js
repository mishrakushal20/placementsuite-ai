import { useState, createContext, useContext, useCallback, useMemo } from "react";
import { useCountUp } from "./hooks";

/* ------------------------------ Icons ------------------------------ */
const PATHS = {
  spark: "M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15z",
  mic: "M12 14a3 3 0 0 0 3-3V6a3 3 0 0 0-6 0v5a3 3 0 0 0 3 3z M19 11a7 7 0 0 1-14 0 M12 18v3 M8 21h8",
  speaker: "M11 5L6 9H2v6h4l5 4V5z M15.5 8.5a5 5 0 0 1 0 7 M18.5 5.5a9 9 0 0 1 0 13",
  speakerOff: "M11 5L6 9H2v6h4l5 4V5z M22 9l-6 6 M16 9l6 6",
  arrow: "M5 12h14 M13 6l6 6-6 6",
  check: "M5 12.5l4.5 4.5L19 7.5",
  x: "M6 6l12 12 M18 6L6 18",
  chart: "M4 20V10 M10 20V4 M16 20v-7 M22 20H2",
  target: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M12 16.5a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9z M12 12h.01",
  layers: "M12 3l9 5-9 5-9-5 9-5z M3 13l9 5 9-5 M3 17.5l9 5 9-5",
  route: "M6 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4z M18 9a2 2 0 1 0 0-4 2 2 0 0 0 0 4z M8 17h6a4 4 0 0 0 0-8h-4a4 4 0 0 1 0-8",
  file: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8l-5-5z M14 3v5h5 M9 13h6 M9 17h4",
  upload: "M12 16V4 M7 9l5-5 5 5 M4 20h16",
  user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M4 21a8 8 0 0 1 16 0",
  code: "M8 8l-5 4 5 4 M16 8l5 4-5 4 M14 5l-4 14",
  server: "M4 5h16v6H4z M4 13h16v6H4z M8 8h.01 M8 16h.01",
  palette: "M12 3a9 9 0 0 0 0 18c1.1 0 1.8-.9 1.5-2-.3-1 .3-2 1.4-2H17a4 4 0 0 0 4-4c0-5-4-10-9-10z M7.5 11h.01 M10 7.5h.01 M14.5 7.5h.01",
  database: "M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3z M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6 M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3",
  brain: "M9 4a3 3 0 0 0-3 3 3 3 0 0 0-2 5 3 3 0 0 0 2 5 3 3 0 0 0 6 1V4a3 3 0 0 0-3 0z M15 4a3 3 0 0 1 3 3 3 3 0 0 1 2 5 3 3 0 0 1-2 5 3 3 0 0 1-6 1",
  refresh: "M20 11a8 8 0 0 0-14-4L4 9 M4 4v5h5 M4 13a8 8 0 0 0 14 4l2-2 M20 20v-5h-5",
  logout: "M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4 M16 17l5-5-5-5 M21 12H9",
  clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M12 7v5l3 2",
  bulb: "M9 18h6 M10 21h4 M12 3a6 6 0 0 0-4 10.5c.7.7 1 1.5 1 2.5h6c0-1 .3-1.8 1-2.5A6 6 0 0 0 12 3z",
  alert: "M12 9v4 M12 17h.01 M10.3 3.9L2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z",
  trophy: "M8 21h8 M12 17v4 M7 4h10v5a5 5 0 0 1-10 0V4z M7 6H4v1a3 3 0 0 0 3 3 M17 6h3v1a3 3 0 0 1-3 3",
  play: "M7 4l13 8-13 8V4z",
  chevron: "M6 9l6 6 6-6",
};

export function Icon({ name, size = 20, stroke = 1.9, className, style }) {
  return (
    <svg
      width={size} height={size} viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round"
      className={className} style={style} aria-hidden="true"
    >
      <path d={PATHS[name] || ""} />
    </svg>
  );
}

/* ----------------------------- Branding ---------------------------- */
export function Logo({ onClick }) {
  return (
    <a className="brand" href="#/" onClick={onClick} aria-label="PlacementSuite AI home">
      <span className="brand-mark"><Icon name="spark" size={18} stroke={2.2} style={{ color: "#fff" }} /></span>
      <span>Placement<span className="grad-text">Suite</span></span>
    </a>
  );
}

export function Ambient() {
  return (
    <div className="ambient" aria-hidden="true">
      <div className="blob b1" /><div className="blob b2" /><div className="blob b3" />
      <div className="grid" /><div className="grain" />
    </div>
  );
}

/* --------------------------- Interviewer orb ----------------------- */
export function Orb({ state = "idle", size = 64 }) {
  return (
    <div className={`orb ${state}`} style={{ width: size, height: size }} aria-hidden="true">
      <i className="ring" /><i className="ring r2" /><i className="core" />
    </div>
  );
}

/* ----------------------------- Score ring -------------------------- */
export function scoreTone(score10) {
  if (score10 >= 7) return "hi";
  if (score10 >= 5) return "mid";
  return "lo";
}
const TONE_COLOR = { hi: "#34d399", mid: "#fbbf24", lo: "#fb7185" };

export function ScoreRing({ value, max = 10, size = 120, stroke = 9, label }) {
  const safe = Number.isFinite(value) ? value : 0;
  const shown = useCountUp(safe, 1000);
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const pct = Math.max(0, Math.min(1, shown / max));
  const tone = scoreTone((safe / max) * 10);
  const id = `g${size}${tone}`;
  return (
    <div style={{ position: "relative", width: size, height: size, flex: "none" }}>
      <svg width={size} height={size} style={{ transform: "rotate(-90deg)" }}>
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor={TONE_COLOR[tone]} />
            <stop offset="100%" stopColor={tone === "hi" ? "#67e8f9" : tone === "mid" ? "#f472b6" : "#fbbf24"} />
          </linearGradient>
        </defs>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="rgba(255,255,255,0.08)" strokeWidth={stroke} />
        <circle
          cx={size / 2} cy={size / 2} r={r} fill="none" stroke={`url(#${id})`}
          strokeWidth={stroke} strokeLinecap="round"
          strokeDasharray={c} strokeDashoffset={c * (1 - pct)}
        />
      </svg>
      <div style={{ position: "absolute", inset: 0, display: "grid", placeItems: "center", textAlign: "center" }}>
        <div>
          <div style={{ fontFamily: "var(--font-display)", fontWeight: 800, fontSize: size * 0.3, lineHeight: 1, letterSpacing: "-0.04em" }}>
            {Number.isInteger(safe) ? Math.round(shown) : shown.toFixed(1)}
            <span style={{ fontSize: size * 0.14, color: "var(--faint)", fontWeight: 600 }}>/{max}</span>
          </div>
          {label && <div className="mono faint" style={{ fontSize: Math.max(10, size * 0.09), marginTop: 4, letterSpacing: "0.1em", textTransform: "uppercase" }}>{label}</div>}
        </div>
      </div>
    </div>
  );
}

/* ------------------------------ Sparkline -------------------------- */
export function Sparkline({ values, width = 520, height = 140 }) {
  if (!values || values.length === 0) return null;
  const pad = 14;
  const max = 10;
  const pts = values.map((v, i) => {
    const x = values.length === 1 ? width / 2 : pad + (i * (width - pad * 2)) / (values.length - 1);
    const y = height - pad - (Math.max(0, Math.min(max, v)) / max) * (height - pad * 2);
    return [x, y];
  });
  const line = pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
  const area = `${line} L${pts[pts.length - 1][0]},${height - pad} L${pts[0][0]},${height - pad} Z`;
  return (
    <svg viewBox={`0 0 ${width} ${height}`} width="100%" style={{ display: "block", overflow: "visible" }} role="img" aria-label="Score trend">
      <defs>
        <linearGradient id="spark-fill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#8b5cf6" stopOpacity="0.45" />
          <stop offset="100%" stopColor="#8b5cf6" stopOpacity="0" />
        </linearGradient>
        <linearGradient id="spark-line" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0%" stopColor="#a78bfa" /><stop offset="100%" stopColor="#67e8f9" />
        </linearGradient>
      </defs>
      {[0, 5, 10].map((g) => {
        const y = height - pad - (g / max) * (height - pad * 2);
        return <g key={g}><line x1={pad} x2={width - pad} y1={y} y2={y} stroke="rgba(255,255,255,0.07)" strokeDasharray="3 6" />
          <text x={0} y={y + 4} fontSize="10" fill="#6c6a85" fontFamily="var(--font-mono)">{g}</text></g>;
      })}
      {pts.length > 1 && <path d={area} fill="url(#spark-fill)" />}
      {pts.length > 1 && <path d={line} fill="none" stroke="url(#spark-line)" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />}
      {pts.map((p, i) => (
        <circle key={i} cx={p[0]} cy={p[1]} r={i === pts.length - 1 ? 5 : 3.5} fill="#06060b" stroke="#67e8f9" strokeWidth="2" />
      ))}
    </svg>
  );
}

/* -------------------------------- Toasts --------------------------- */
const ToastCtx = createContext({ push: () => {} });
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }) {
  const [items, setItems] = useState([]);
  const push = useCallback((message, kind = "info") => {
    const id = Math.random().toString(36).slice(2);
    setItems((prev) => [...prev, { id, message, kind }]);
    setTimeout(() => setItems((prev) => prev.filter((t) => t.id !== id)), 5200);
  }, []);
  const value = useMemo(() => ({ push }), [push]);
  return (
    <ToastCtx.Provider value={value}>
      {children}
      <div className="toast-wrap" role="status" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={`toast ${t.kind}`}>
            <Icon name={t.kind === "error" ? "alert" : t.kind === "success" ? "check" : "spark"} size={18} />
            <span>{t.message}</span>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

/* ------------------------------ Misc bits -------------------------- */
export function Spinner() { return <span className="spinner" aria-label="Loading" />; }

export function Button({ children, variant, size, icon, loading, className, ...rest }) {
  const cls = ["btn", variant && `btn-${variant}`, size && `btn-${size}`, className].filter(Boolean).join(" ");
  return (
    <button className={cls} disabled={loading || rest.disabled} {...rest}>
      {loading ? <Spinner /> : icon ? <Icon name={icon} size={18} /> : null}
      {children}
    </button>
  );
}

export function DifficultyBadge({ level }) {
  if (!level) return null;
  return <span className={`badge ${level}`}><i className="dot" />{level}</span>;
}

export function PageSkeleton() {
  return (
    <div className="stack gap-24" aria-busy="true">
      <div className="skeleton" style={{ height: 44, width: "40%" }} />
      <div className="grid grid-3">{[0, 1, 2].map((i) => <div key={i} className="skeleton" style={{ height: 130 }} />)}</div>
      <div className="skeleton" style={{ height: 280 }} />
    </div>
  );
}

export function EmptyState({ title, body, action }) {
  return (
    <div className="card empty">
      <Orb />
      <h3 className="h2">{title}</h3>
      <p className="muted" style={{ maxWidth: "46ch", margin: "10px auto 24px" }}>{body}</p>
      {action}
    </div>
  );
}
