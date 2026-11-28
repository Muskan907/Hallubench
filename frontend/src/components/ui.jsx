import { AlertTriangle, Info } from "lucide-react";
import { MODELS, VERDICT_LABEL, VERDICT_STYLE, pct, pretty } from "../lib";

export function Card({ title, sub, right, children, className = "", tight, ...rest }) {
  return (
    <section className={`card ${tight ? "tight" : ""} ${className}`} {...rest}>
      {(title || right) && (
        <div className="card-head">
          <div>
            {title && <h2>{title}</h2>}
            {sub && <p>{sub}</p>}
          </div>
          {right}
        </div>
      )}
      {children}
    </section>
  );
}

export function PageHead({ eyebrow, title, lead, right }) {
  return (
    <div className="pagehead fade-in">
      <div>
        <div className="eyebrow">{eyebrow}</div>
        <h1>{title}</h1>
        {lead && <p className="lead">{lead}</p>}
      </div>
      {right}
    </div>
  );
}

export function Stat({ icon: Icon, label, value, hint, tone = "" }) {
  return (
    <div className="card tight stat">
      <div className={`ico ${tone}`}>{Icon && <Icon size={19} />}</div>
      <div>
        <small>{label}</small>
        <strong>{value}</strong>
        {hint && <em>{hint}</em>}
      </div>
    </div>
  );
}

export function ModelChip({ id, sub = true }) {
  const m = MODELS[id];
  return (
    <span className="chip">
      <i style={{ background: m?.color || "var(--text-3)" }} />
      {m?.label || id}
      {sub && m && <small>{m.company}</small>}
    </span>
  );
}

export function Verdict({ value }) {
  return <span className={`pill ${VERDICT_STYLE[value] ?? ""}`}>{VERDICT_LABEL[value] || pretty(value)}</span>;
}

export function Tabs({ value, onChange, options }) {
  return (
    <div className="tabs" role="tablist">
      {options.map(([id, label]) => (
        <button key={id} role="tab" aria-selected={value === id} className={`tab ${value === id ? "on" : ""}`} onClick={() => onChange(id)}>
          {label}
        </button>
      ))}
    </div>
  );
}

export function Empty({ title, children }) {
  return (
    <div className="empty">
      <b>{title}</b>
      {children}
    </div>
  );
}

export function Notice({ children, warn }) {
  return (
    <div className={`notice ${warn ? "warn" : ""}`}>
      {warn ? <AlertTriangle size={16} /> : <Info size={16} />}
      <div>{children}</div>
    </div>
  );
}

export function Loading({ rows = 2 }) {
  return (
    <div className="stack">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="skeleton" />
      ))}
    </div>
  );
}

export function ErrorBox({ error }) {
  if (!error) return null;
  return (
    <div className="error">
      <AlertTriangle size={17} />
      <span>
        {error}. Is the API running? Start it with <code>uvicorn backend.app.main:app --port 8000</code>.
      </span>
    </div>
  );
}

export function Meter({ value, color = "var(--accent)" }) {
  return (
    <div className="meter" aria-label={pct(value)}>
      <span style={{ width: `${Math.max(0, Math.min(1, value || 0)) * 100}%`, background: color }} />
    </div>
  );
}

/** Point estimate with a 95% confidence interval on a 0..max scale. */
export function CIBar({ value, ci, color, max = 1 }) {
  if (value == null) return <span className="muted">—</span>;
  const x = (v) => `${(Math.max(0, Math.min(max, v)) / max) * 100}%`;
  return (
    <div className="cibar" title={`${pct(value, 1)} (95% CI ${ci ? `${pct(ci[0])}–${pct(ci[1])}` : "n/a"})`}>
      <div className="track" />
      {ci && ci[0] != null && (
        <div className="range" style={{ left: x(ci[0]), width: `calc(${x(ci[1])} - ${x(ci[0])})`, background: color }} />
      )}
      <div className="dot" style={{ left: x(value), background: color }} />
    </div>
  );
}
