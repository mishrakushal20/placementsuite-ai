import { useEffect, useState } from "react";
import { api } from "../api";
import { DifficultyBadge, Icon, PageSkeleton, ScoreRing, scoreTone, useToast } from "../ui";

const LEVEL_COPY = {
  Advanced: "You answer like someone who has done this before. Push into harder territory and system design.",
  Intermediate: "A solid base. Tighten definitions and add examples and you move up a level fast.",
  Beginner: "Everyone starts here. Use the roadmap, revise the basics and try again tomorrow.",
};

export default function Report({ sessionId }) {
  const toast = useToast();
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.complete(sessionId), api.session(sessionId)])
      .then(([summary, detail]) => { if (!cancelled) setData({ summary, detail }); })
      .catch((e) => { if (!cancelled) { toast.push(e.message, "error"); setFailed(true); } });
    return () => { cancelled = true; };
  }, [sessionId, toast]);

  if (failed) {
    return (
      <div className="container page" style={{ textAlign: "center", paddingTop: 100 }}>
        <h1 className="h1">We couldn't load this report.</h1>
        <div className="mt-24"><a className="btn btn-primary" href="#/dashboard">Back to dashboard</a></div>
      </div>
    );
  }
  if (!data) return <div className="container page"><PageSkeleton /></div>;

  const { summary, detail } = data;
  const answered = detail.questions.filter((q) => q.score != null);
  const strong = summary.strong_areas || [];
  const weak = summary.weak_areas || [];

  return (
    <div className="container page" style={{ maxWidth: 940 }}>
      <div className="rise">
        <div className="eyebrow">Interview report</div>
        <h1 className="h1 mt-8"><span style={{ textTransform: "capitalize" }}>{detail.role}</span> at <span style={{ textTransform: "capitalize" }}>{detail.company}</span></h1>
      </div>

      <section className="card pad-lg mt-32 rise d1">
        <div className="row gap-32 wrap">
          <ScoreRing value={summary.average_score} size={168} stroke={12} label="average" />
          <div className="grow" style={{ minWidth: 260 }}>
            <span className="badge violet">{summary.performance_level}</span>
            <h2 className="h2 mt-16">{LEVEL_COPY[summary.performance_level] || "Nice work finishing the session."}</h2>
            <div className="row gap-24 wrap mt-24">
              <div className="stat"><span className="eyebrow muted">Answered</span><span className="num" style={{ fontSize: "1.9rem" }}>{answered.length}</span></div>
              <div className="stat"><span className="eyebrow muted">Strong</span><span className="num" style={{ fontSize: "1.9rem", color: "var(--green)" }}>{strong.length}</span></div>
              <div className="stat"><span className="eyebrow muted">To revisit</span><span className="num" style={{ fontSize: "1.9rem", color: "var(--red)" }}>{weak.length}</span></div>
              <div className="stat"><span className="eyebrow muted">Total points</span><span className="num" style={{ fontSize: "1.9rem" }}>{summary.total_score}</span></div>
            </div>
          </div>
        </div>
      </section>

      <div className="grid grid-2 mt-24 rise d2">
        <section className="card">
          <h2 className="h3 mb-16 row gap-8"><Icon name="trophy" size={18} style={{ color: "var(--green)" }} /> Where you shone</h2>
          {strong.length ? <ul className="bullet-list">{strong.map((q) => <li key={q}><Icon name="check" size={14} style={{ color: "var(--green)" }} />{q}</li>)}</ul> : <p className="muted small" style={{ margin: 0 }}>Nothing scored 7 or above this time. That is useful to know.</p>}
        </section>
        <section className="card">
          <h2 className="h3 mb-16 row gap-8"><Icon name="target" size={18} style={{ color: "var(--red)" }} /> Worth revisiting</h2>
          {weak.length ? <ul className="bullet-list">{weak.map((q) => <li key={q}><Icon name="bulb" size={14} style={{ color: "var(--amber)" }} />{q}</li>)}</ul> : <p className="muted small" style={{ margin: 0 }}>No weak spots. Try a harder level next.</p>}
        </section>
      </div>

      <section className="card mt-24 rise d3">
        <h2 className="h3 mb-8">Question by question</h2>
        <div>
          {answered.map((q, i) => (
            <details key={q.question_id} className="list-row" style={{ display: "block" }}>
              <summary className="row gap-16" style={{ cursor: "pointer", listStyle: "none" }}>
                <span className="mono faint" style={{ width: 24 }}>{String(i + 1).padStart(2, "0")}</span>
                <span className="grow" style={{ fontWeight: 500 }}>{q.is_followup && <span className="mono faint">↳ </span>}{q.question}</span>
                <DifficultyBadge level={q.difficulty} />
                <span className={`score-pill ${scoreTone(q.score)}`}>{q.score}/10</span>
                <Icon name="chevron" size={16} className="faint" />
              </summary>
              <div className="mt-16" style={{ paddingLeft: 40 }}>
                <div className="label mb-8">Your answer</div>
                <p className="muted small" style={{ margin: 0, whiteSpace: "pre-wrap" }}>{q.answer || "No answer recorded."}</p>
              </div>
            </details>
          ))}
        </div>
      </section>

      <div className="row gap-12 wrap mt-32 rise d4">
        <a className="btn btn-primary btn-lg" href="#/setup"><Icon name="refresh" size={18} /> Practise again</a>
        <a className="btn btn-lg" href="#/roadmap"><Icon name="route" size={18} /> See my roadmap</a>
        <a className="btn btn-ghost btn-lg" href="#/dashboard">Dashboard</a>
      </div>
    </div>
  );
}
