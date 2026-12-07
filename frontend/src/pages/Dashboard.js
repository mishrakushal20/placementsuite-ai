import { useEffect, useState } from "react";
import { api } from "../api";
import { useAuth } from "../auth";
import { EmptyState, Icon, PageSkeleton, Sparkline, scoreTone, useToast } from "../ui";
import { useCountUp } from "../hooks";

function greeting() {
  const h = new Date().getHours();
  if (h < 5) return "Burning the midnight oil";
  if (h < 12) return "Good morning";
  if (h < 17) return "Good afternoon";
  return "Good evening";
}

function formatDate(iso) {
  if (!iso) return "";
  const d = new Date(iso.endsWith("Z") ? iso : `${iso}Z`);
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

function Stat({ label, value, suffix = "", decimals = 0, icon, tint }) {
  const shown = useCountUp(value == null ? 0 : value, 900);
  return (
    <div className="card stat">
      <div className="row between">
        <span className="eyebrow" style={{ color: "var(--muted)" }}>{label}</span>
        <span style={{ color: tint }}><Icon name={icon} size={18} /></span>
      </div>
      <div className="num">{value == null ? "–" : shown.toFixed(decimals)}<span className="faint" style={{ fontSize: "1.1rem" }}>{value == null ? "" : suffix}</span></div>
    </div>
  );
}

export default function Dashboard() {
  const { user } = useAuth();
  const toast = useToast();
  const [data, setData] = useState(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.sessions(), api.roadmap(), api.report()])
      .then(([s, r, rep]) => { if (!cancelled) setData({ sessions: s.sessions || [], roadmap: r, report: rep }); })
      .catch((e) => { if (!cancelled) { toast.push(e.message, "error"); setData({ sessions: [], roadmap: {}, report: {} }); } });
    return () => { cancelled = true; };
  }, [toast]);

  if (!data) return <div className="container page"><PageSkeleton /></div>;

  const { sessions, roadmap, report } = data;
  const scored = sessions.filter((s) => s.average_score != null);
  const completed = sessions.filter((s) => s.status === "completed");
  const avg = scored.length ? scored.reduce((a, s) => a + s.average_score, 0) / scored.length : null;
  const best = scored.length ? Math.max(...scored.map((s) => s.average_score)) : null;
  const trend = [...scored].reverse().slice(-12).map((s) => s.average_score);
  const weak = (roadmap && roadmap.weak_topics) || report.weaknesses || [];
  const first = (user && user.name ? user.name : "").split(" ")[0];

  return (
    <div className="container page">
      <div className="row between wrap gap-16 rise">
        <div>
          <div className="eyebrow">Dashboard</div>
          <h1 className="h1 mt-8">{greeting()}{first ? `, ${first}` : ""}.</h1>
          <p className="muted" style={{ margin: "8px 0 0" }}>
            {sessions.length ? "Here is where you stand. One more session today keeps the streak alive." : "Your first mock interview is five minutes away."}
          </p>
        </div>
        <a className="btn btn-primary btn-lg" href="#/setup"><Icon name="play" size={16} /> New interview</a>
      </div>

      {sessions.length === 0 ? (
        <div className="mt-32 rise d1">
          <EmptyState
            title="No interviews yet"
            body="Run your first mock interview and this page fills up with scores, trends and the topics worth your time."
            action={<a className="btn btn-primary" href="#/setup">Start your first interview</a>}
          />
        </div>
      ) : (
        <>
          <div className="grid grid-4 mt-32 rise d1">
            <Stat label="Interviews" value={sessions.length} icon="layers" tint="var(--violet-2)" />
            <Stat label="Completed" value={completed.length} icon="check" tint="var(--green)" />
            <Stat label="Average score" value={avg} decimals={1} suffix="/10" icon="chart" tint="var(--cyan)" />
            <Stat label="Best session" value={best} decimals={1} suffix="/10" icon="trophy" tint="var(--amber)" />
          </div>

          <div className="grid grid-main mt-24 rise d2">
            <section className="card">
              <div className="row between mb-16">
                <h2 className="h3">Score trend</h2>
                <span className="tiny muted mono">last {trend.length} sessions</span>
              </div>
              {trend.length ? <Sparkline values={trend} /> : <p className="muted small">Answer a few questions to see your trend.</p>}
            </section>

            <section className="card">
              <div className="row between mb-16">
                <h2 className="h3">Focus areas</h2>
                <a className="tiny grad-text" href="#/roadmap" style={{ fontWeight: 600 }}>Roadmap</a>
              </div>
              {weak.length ? (
                <div className="row wrap gap-8">{weak.map((t) => <span key={t} className="badge hard">{t}</span>)}</div>
              ) : (
                <p className="muted small" style={{ margin: 0 }}>No weak topics logged. Keep scoring 5 or above and this stays empty.</p>
              )}
              {report.recommendation && report.recommendation.length > 0 && (
                <ul className="bullet-list mt-16">
                  {report.recommendation.slice(0, 3).map((r) => <li key={r}><Icon name="bulb" size={16} style={{ color: "var(--amber)" }} />{r}</li>)}
                </ul>
              )}
            </section>
          </div>

          <section className="card mt-24 rise d3">
            <div className="row between mb-8">
              <h2 className="h3">Recent interviews</h2>
              <span className="tiny muted mono">{sessions.length} total</span>
            </div>
            <div>
              {sessions.slice(0, 8).map((s) => {
                const done = s.status === "completed";
                return (
                  <a key={s.session_id} className="list-row" href={done ? `#/report/${s.session_id}` : `#/interview/${s.session_id}`}>
                    <div className="grow">
                      <div style={{ fontWeight: 600 }}><span style={{ textTransform: "capitalize" }}>{s.role}</span> <span className="muted" style={{ fontWeight: 400 }}>at <span style={{ textTransform: "capitalize" }}>{s.company}</span></span></div>
                      <div className="tiny muted">{formatDate(s.created_at)} · {s.answered} answered</div>
                    </div>
                    <span className={`badge hide-sm ${done ? "cyan" : "violet"}`}>{done ? "completed" : "in progress"}</span>
                    {s.average_score != null ? (
                      <span className={`score-pill ${scoreTone(s.average_score)}`}>{s.average_score.toFixed(1)}</span>
                    ) : <span className="score-pill faint">–</span>}
                    <Icon name="arrow" size={16} className="faint" />
                  </a>
                );
              })}
            </div>
          </section>
        </>
      )}
    </div>
  );
}
