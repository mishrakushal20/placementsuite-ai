import { useEffect, useState } from "react";
import { api } from "../api";
import { EmptyState, Icon, PageSkeleton, useToast } from "../ui";
import { useLocalState } from "../hooks";

function TopicCard({ topic, plan }) {
  const [done, setDone] = useLocalState(`ps:roadmap:${topic}`, []);
  const toggle = (i) => setDone(done.includes(i) ? done.filter((x) => x !== i) : [...done, i]);
  const pct = Math.round((done.filter((i) => i < plan.length).length / plan.length) * 100);

  return (
    <div className="card hover">
      <div className="row between">
        <h3 className="h3">{topic}</h3>
        <span className="badge violet">{pct}%</span>
      </div>
      <div className="bar mt-16"><i style={{ width: `${pct}%` }} /></div>
      <div className="mt-16">
        {plan.map((step, i) => (
          <label key={step} className="check">
            <input type="checkbox" checked={done.includes(i)} onChange={() => toggle(i)} />
            <span className="box">{done.includes(i) && <Icon name="check" size={14} stroke={3} />}</span>
            <span className="txt">{step}</span>
          </label>
        ))}
      </div>
    </div>
  );
}

export default function Roadmap() {
  const toast = useToast();
  const [data, setData] = useState(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.roadmap(), api.report()])
      .then(([roadmap, report]) => { if (!cancelled) setData({ roadmap, report }); })
      .catch((e) => { if (!cancelled) { toast.push(e.message, "error"); setData({ roadmap: {}, report: {} }); } });
    return () => { cancelled = true; };
  }, [toast]);

  if (!data) return <div className="container page"><PageSkeleton /></div>;

  const { roadmap, report } = data;
  const items = roadmap.roadmap || [];

  return (
    <div className="container page">
      <div className="rise">
        <div className="eyebrow">Roadmap</div>
        <h1 className="h1 mt-8">Your plan to close the gaps.</h1>
        <p className="muted" style={{ margin: "8px 0 0" }}>Built from the topics where you scored below 5. It updates after every interview.</p>
      </div>

      {items.length === 0 ? (
        <div className="mt-32 rise d1">
          <EmptyState
            title={roadmap.message ? "Nothing to fix. Yet." : "No data yet"}
            body={roadmap.message || "Finish an interview and your weak topics will turn into a checklist here."}
            action={<a className="btn btn-primary" href="#/setup">Practise now</a>}
          />
        </div>
      ) : (
        <div className="grid grid-3 mt-32 rise d1">
          {items.map((r) => <TopicCard key={r.topic} topic={r.topic} plan={r.plan} />)}
        </div>
      )}

      {report && report.total_questions != null && (
        <section className="card mt-24 rise d2">
          <h2 className="h3 mb-16">Across all your interviews</h2>
          <div className="grid grid-3">
            <div className="stat"><span className="eyebrow muted">Questions answered</span><span className="num">{report.total_questions}</span></div>
            <div className="stat"><span className="eyebrow muted">Average score</span><span className="num">{report.average_score}<span className="faint" style={{ fontSize: "1.1rem" }}>/10</span></span></div>
            <div className="stack gap-8">
              <span className="eyebrow muted">Strong in</span>
              <div className="row wrap gap-8">{(report.strengths || []).length ? report.strengths.map((s) => <span key={s} className="badge easy">{s}</span>) : <span className="small muted">Keep going</span>}</div>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
