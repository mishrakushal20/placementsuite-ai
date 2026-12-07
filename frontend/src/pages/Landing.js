import { useEffect, useState } from "react";
import { Icon, Orb, ScoreRing } from "../ui";
import { useReveal } from "../hooks";
import { useAuth } from "../auth";

const SCRIPT = {
  q: "What is the difference between a process and a thread?",
  a: "A process has its own memory space, while threads inside a process share memory, so switching between threads is cheaper but needs synchronisation.",
  score: 8,
  tip: "Strong on memory model. Mention context-switch cost and a race-condition example to reach 10.",
};

function LiveMock() {
  const [phase, setPhase] = useState("ask"); // ask -> type -> grade
  const [typed, setTyped] = useState(0);

  useEffect(() => {
    let timer;
    if (phase === "ask") timer = setTimeout(() => { setTyped(0); setPhase("type"); }, 1800);
    else if (phase === "type") {
      if (typed < SCRIPT.a.length) timer = setTimeout(() => setTyped((n) => n + 2), 28);
      else timer = setTimeout(() => setPhase("grade"), 500);
    } else timer = setTimeout(() => setPhase("ask"), 6200);
    return () => clearTimeout(timer);
  }, [phase, typed]);

  return (
    <div className="card mock float" aria-label="Product preview">
      <div className="row between mb-16">
        <div className="row gap-12">
          <Orb size={36} state={phase === "grade" ? "speaking" : "idle"} />
          <div>
            <div className="small" style={{ fontWeight: 600 }}>Mock interview</div>
            <div className="tiny muted mono">Backend / Question 2 of 5</div>
          </div>
        </div>
        <span className="badge medium"><i className="dot" />medium</span>
      </div>
      <div className="bubble ai">{SCRIPT.q}</div>
      <div className="bubble me mt-16" style={{ minHeight: 98 }}>
        {phase === "ask" ? <span className="typing" aria-label="You are about to answer"><span /><span /><span /></span> : (
          <span className={phase === "type" ? "caret" : ""}>{SCRIPT.a.slice(0, typed)}</span>
        )}
      </div>
      <div style={{ minHeight: 132 }} className="mt-16">
        {phase === "grade" && (
          <div className="card rise" style={{ padding: 16, background: "rgba(52,211,153,0.07)", borderColor: "rgba(52,211,153,0.3)" }}>
            <div className="row gap-16">
              <ScoreRing value={SCRIPT.score} size={76} stroke={7} />
              <div>
                <div className="eyebrow" style={{ color: "var(--green)" }}>AI feedback</div>
                <p className="small muted" style={{ margin: "4px 0 0" }}>{SCRIPT.tip}</p>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

const FEATURES = [
  { icon: "brain", color: "linear-gradient(135deg,#8b5cf6,#6366f1)", title: "Graded by an LLM, not keywords", body: "Gemini scores correctness, depth, completeness and communication, then explains exactly what you missed and shows a model answer." },
  { icon: "layers", color: "linear-gradient(135deg,#06b6d4,#3b82f6)", title: "Adaptive difficulty", body: "Answer well and the questions get harder. Struggle and the interview eases back, so every session stays at the edge of your ability." },
  { icon: "refresh", color: "linear-gradient(135deg,#ec4899,#f43f5e)", title: "Real follow-ups", body: "A shaky answer earns a probing follow-up, exactly like a human interviewer would ask." },
  { icon: "target", color: "linear-gradient(135deg,#f59e0b,#ef4444)", title: "Weakness tracking", body: "Every low score is logged against a topic, so the app knows where you are consistently losing marks." },
  { icon: "route", color: "linear-gradient(135deg,#10b981,#06b6d4)", title: "A roadmap that updates", body: "Your weak topics turn into a checklist of things to revise and practise. Tick them off as you go." },
  { icon: "mic", color: "linear-gradient(135deg,#a855f7,#ec4899)", title: "Speak your answers", body: "Turn on voice to hear the question and dictate your answer. Practising out loud is the closest thing to the real room." },
];

const STEPS = [
  { n: "01", title: "Pick a role", body: "Backend, frontend, data or core CS fundamentals, at the difficulty you want to start from." },
  { n: "02", title: "Answer out loud or type", body: "Five questions, with follow-ups when an answer needs probing. No timer pressure, just a gentle pace." },
  { n: "03", title: "Get your report", body: "Per-question scores, what to fix and a personal roadmap. Come back tomorrow and beat your score." },
];

const STACK = ["React", "FastAPI", "PostgreSQL", "SQLAlchemy", "Gemini", "JWT auth", "Adaptive engine", "200+ tests"];

function Reveal({ children, className = "", as: Tag = "div", ...rest }) {
  const ref = useReveal();
  return <Tag ref={ref} className={`reveal ${className}`} {...rest}>{children}</Tag>;
}

export default function Landing() {
  const { isAuthed } = useAuth();
  const startHref = isAuthed ? "#/setup" : "#/register";

  return (
    <div className="container">
      <section className="hero">
        <div>
          <div className="hero-tag rise"><b>NEW</b> Gemini-powered feedback on every answer</div>
          <h1 className="h-display mt-24 rise d1">
            Rehearse the interview <span className="grad-text">before it counts.</span>
          </h1>
          <p className="lead mt-24 rise d2">
            PlacementSuite is a mock-interview room that adapts to you, grades like a senior engineer
            and turns every mistake into a plan for your next attempt.
          </p>
          <div className="row gap-12 wrap mt-32 rise d3">
            <a className="btn btn-primary btn-lg" href={startHref}>Start practising <Icon name="arrow" size={18} /></a>
            <a className="btn btn-lg" href="#how"><Icon name="play" size={16} /> See how it works</a>
          </div>
          <div className="row gap-24 wrap mt-32 rise d4 tiny muted">
            <span className="row gap-8"><Icon name="check" size={16} style={{ color: "var(--green)" }} /> Free to use</span>
            <span className="row gap-8"><Icon name="check" size={16} style={{ color: "var(--green)" }} /> Voice or text</span>
            <span className="row gap-8"><Icon name="check" size={16} style={{ color: "var(--green)" }} /> Instant feedback</span>
          </div>
        </div>
        <div className="rise d3"><LiveMock /></div>
      </section>

      <Reveal className="marquee mt-32" aria-hidden="true">
        <div className="marquee-track">
          {[...STACK, ...STACK].map((s, i) => <span key={i} className="chip mono">{s}</span>)}
        </div>
      </Reveal>

      <section className="mt-48" style={{ paddingTop: 72 }}>
        <Reveal>
          <div className="eyebrow">Why it works</div>
          <h2 className="h1 mt-16" style={{ maxWidth: "20ch" }}>Practice that behaves like the real thing.</h2>
        </Reveal>
        <div className="grid grid-3 mt-32">
          {FEATURES.map((f, i) => (
            <Reveal key={f.title} className="card hover" style={{ transitionDelay: `${(i % 3) * 90}ms` }}>
              <div className="feature-ico" style={{ background: f.color }}><Icon name={f.icon} size={22} /></div>
              <h3 className="h3">{f.title}</h3>
              <p className="muted small" style={{ margin: "10px 0 0" }}>{f.body}</p>
            </Reveal>
          ))}
        </div>
      </section>

      <section id="how" className="mt-48" style={{ paddingTop: 72 }}>
        <Reveal>
          <div className="eyebrow">How it works</div>
          <h2 className="h1 mt-16">Three steps. Fifteen minutes.</h2>
        </Reveal>
        <div className="grid grid-3 mt-32">
          {STEPS.map((s, i) => (
            <Reveal key={s.n} className="card" style={{ transitionDelay: `${i * 120}ms` }}>
              <div className="step-num">{s.n}</div>
              <h3 className="h3 mt-16">{s.title}</h3>
              <p className="muted small" style={{ margin: "10px 0 0" }}>{s.body}</p>
            </Reveal>
          ))}
        </div>
      </section>

      <Reveal className="cta-band mt-48" >
        <h2 className="h1" style={{ maxWidth: "18ch", margin: "0 auto" }}>Your next interview is already on the calendar.</h2>
        <p className="lead mt-16" style={{ margin: "16px auto 0" }}>Spend fifteen minutes today so it feels familiar when it matters.</p>
        <div className="mt-32"><a className="btn btn-primary btn-lg" href={startHref}>Start your first interview <Icon name="arrow" size={18} /></a></div>
      </Reveal>

      <footer className="row between wrap gap-16 tiny faint" style={{ padding: "48px 0 40px" }}>
        <span>PlacementSuite AI, a project by Kushal Mishra.</span>
        <span className="mono">React + FastAPI + PostgreSQL + Gemini</span>
      </footer>
    </div>
  );
}
