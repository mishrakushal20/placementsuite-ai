import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { navigate } from "../router";
import { Button, DifficultyBadge, Icon, Orb, PageSkeleton, ScoreRing, scoreTone, useToast } from "../ui";
import { useLocalState } from "../hooks";

const SUGGESTED_SECONDS = 120;

const DIMENSION_LABELS = {
  technical_correctness: "Correctness",
  conceptual_understanding: "Understanding",
  technical_depth: "Depth",
  completeness: "Completeness",
  communication: "Communication",
  relevance: "Relevance",
  examples: "Examples",
  concept_coverage: "Concept coverage",
  structure: "Structure",
};
const DIMENSION_ORDER = Object.keys(DIMENSION_LABELS);

function verdict(score) {
  if (score >= 9) return "Excellent";
  if (score >= 7) return "Strong";
  if (score >= 5) return "Decent";
  return "Needs work";
}

function fmt(seconds) {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function Timer({ seconds }) {
  const r = 22;
  const c = 2 * Math.PI * r;
  const left = Math.max(0, SUGGESTED_SECONDS - seconds);
  const pct = left / SUGGESTED_SECONDS;
  const color = left > 30 ? "#a78bfa" : left > 0 ? "#fbbf24" : "#fb7185";
  return (
    <div className="timer" title="Suggested time per answer. It is a guide, not a limit.">
      <svg width="54" height="54">
        <circle cx="27" cy="27" r={r} fill="none" stroke="rgba(255,255,255,0.08)" strokeWidth="4" />
        <circle cx="27" cy="27" r={r} fill="none" stroke={color} strokeWidth="4" strokeLinecap="round" strokeDasharray={c} strokeDashoffset={c * (1 - pct)} style={{ transition: "stroke-dashoffset 1s linear, stroke 0.4s" }} />
      </svg>
      <span>{fmt(left)}</span>
    </div>
  );
}

function FeedbackPanel({ fb }) {
  const ev = fb.evaluation;
  const dims = ev
    ? DIMENSION_ORDER.filter((k) => ev.dimensions && ev.dimensions[k] && ev.dimensions[k].status === "available" && ev.dimensions[k].value != null)
    : [];
  const isLLM = ev && ev.strategy === "GeminiEvaluationStrategy";

  if (fb.kind === "retry") {
    return (
      <div className="card feedback" style={{ borderColor: "rgba(251,191,36,0.45)", background: "rgba(251,191,36,0.07)" }} role="alert">
        <div className="row gap-12"><Icon name="alert" style={{ color: "var(--amber)" }} /><h3 className="h3">Let's try that again</h3></div>
        <p className="muted" style={{ margin: "10px 0 0" }}>{fb.text}</p>
      </div>
    );
  }

  return (
    <div className="card feedback pad-lg" aria-live="polite">
      <div className="row gap-24 wrap">
        <ScoreRing value={fb.score} size={116} label={verdict(fb.score)} />
        <div className="grow" style={{ minWidth: 240 }}>
          <div className="row gap-8 wrap mb-8">
            <span className="eyebrow">Feedback</span>
            {ev && <span className={`badge ${isLLM ? "violet" : ""}`}>{isLLM ? "Graded by Gemini" : "Keyword evaluator"}</span>}
            {fb.kind === "followup" && <span className="badge cyan">Follow-up coming</span>}
          </div>
          <p style={{ margin: 0, fontSize: "1.02rem" }}>{fb.text}</p>
        </div>
      </div>

      {dims.length > 0 && (
        <div className="stack gap-12 mt-24">
          {dims.map((k) => {
            const v = ev.dimensions[k].value;
            return (
              <div key={k} className="dim-row" title={ev.dimensions[k].rationale}>
                <span>{DIMENSION_LABELS[k]}</span>
                <div className="bar"><i style={{ width: `${Math.round(v * 100)}%` }} /></div>
                <b>{Math.round(v * 100)}</b>
              </div>
            );
          })}
        </div>
      )}

      {ev && (ev.detected_concepts.length > 0 || ev.missing_concepts.length > 0) && (
        <div className="row wrap gap-8 mt-24">
          {ev.detected_concepts.map((c) => <span key={`d${c}`} className="badge easy"><Icon name="check" size={12} stroke={3} />{c}</span>)}
          {ev.partially_detected_concepts.map((c) => <span key={`p${c}`} className="badge medium">{c}</span>)}
          {ev.missing_concepts.map((c) => <span key={`m${c}`} className="badge hard"><Icon name="x" size={12} stroke={3} />{c}</span>)}
        </div>
      )}

      {ev && (ev.strengths.length > 0 || ev.improvement_areas.length > 0) && (
        <div className="grid grid-2 mt-24">
          {ev.strengths.length > 0 && (
            <div>
              <div className="label mb-8">What worked</div>
              <ul className="bullet-list">{ev.strengths.map((s) => <li key={s}><Icon name="check" size={14} style={{ color: "var(--green)" }} />{s}</li>)}</ul>
            </div>
          )}
          {ev.improvement_areas.length > 0 && (
            <div>
              <div className="label mb-8">To improve</div>
              <ul className="bullet-list">{ev.improvement_areas.map((s) => <li key={s}><Icon name="bulb" size={14} style={{ color: "var(--amber)" }} />{s}</li>)}</ul>
            </div>
          )}
        </div>
      )}

      {ev && ev.model_answer && (
        <details className="mt-24 card" style={{ padding: "14px 18px", background: "rgba(0,0,0,0.25)" }}>
          <summary className="row between" style={{ cursor: "pointer", listStyle: "none" }}>
            <span className="label" style={{ margin: 0 }}>Show a model answer</span>
            <Icon name="chevron" size={16} className="faint" />
          </summary>
          <p className="muted" style={{ margin: "12px 0 0" }}>{ev.model_answer}</p>
        </details>
      )}
    </div>
  );
}

export default function Interview({ sessionId }) {
  const toast = useToast();
  const [status, setStatus] = useState("loading"); // loading | ready | error
  const [meta, setMeta] = useState({ role: "", company: "", total: 5 });
  const [current, setCurrent] = useState(null);
  const [history, setHistory] = useState([]);
  const [answer, setAnswer] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState(null);
  const [seconds, setSeconds] = useState(0);
  const [speakOn, setSpeakOn] = useLocalState("ps:voice", false);
  const [listening, setListening] = useState(false);
  const recRef = useRef(null);
  const areaRef = useRef(null);

  const supportsSTT = typeof window !== "undefined" && (window.SpeechRecognition || window.webkitSpeechRecognition);
  const supportsTTS = typeof window !== "undefined" && "speechSynthesis" in window;

  const load = useCallback(async () => {
    try {
      const d = await api.session(sessionId);
      if (d.status === "completed") { navigate(`/report/${sessionId}`); return; }
      const answered = d.questions.filter((q) => q.score != null);
      const open = [...d.questions].reverse().find((q) => q.answer == null && q.score == null);
      if (!open) { navigate(`/report/${sessionId}`); return; }
      setMeta({ role: d.role, company: d.company, total: d.total_questions || 5 });
      setHistory(answered.map((q) => ({ id: q.question_id, text: q.question, score: q.score, followup: q.is_followup })));
      setCurrent({ id: open.question_id, text: open.question, difficulty: open.difficulty, followup: open.is_followup });
      setStatus("ready");
    } catch (e) {
      toast.push(e.message, "error");
      setStatus("error");
    }
  }, [sessionId, toast]);

  useEffect(() => { load(); }, [load]);

  // Count-up clock for the current question (resets per question).
  useEffect(() => {
    if (!current || feedback) return undefined;
    setSeconds(0);
    const t = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [current, feedback]);

  // Read the question aloud when voice mode is on.
  useEffect(() => {
    if (!current || !speakOn || !supportsTTS) return undefined;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(new SpeechSynthesisUtterance(current.text));
    return () => window.speechSynthesis.cancel();
  }, [current, speakOn, supportsTTS]);

  const stopListening = useCallback(() => {
    if (recRef.current) { try { recRef.current.stop(); } catch { /* already stopped */ } recRef.current = null; }
    setListening(false);
  }, []);

  useEffect(() => () => { stopListening(); if (window.speechSynthesis) window.speechSynthesis.cancel(); }, [stopListening]);

  const toggleMic = () => {
    if (listening) { stopListening(); return; }
    const Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Rec) { toast.push("Voice input isn't supported in this browser. Try Chrome or Edge.", "error"); return; }
    const rec = new Rec();
    rec.lang = "en-US";
    rec.continuous = true;
    rec.interimResults = false;
    rec.onresult = (ev) => {
      let text = "";
      for (let i = ev.resultIndex; i < ev.results.length; i++) if (ev.results[i].isFinal) text += ev.results[i][0].transcript;
      if (text) setAnswer((a) => (a ? `${a.trimEnd()} ${text.trim()}` : text.trim()));
    };
    rec.onerror = () => stopListening();
    rec.onend = () => setListening(false);
    rec.start();
    recRef.current = rec;
    setListening(true);
  };

  const submit = async () => {
    const text = answer.trim();
    if (!text || submitting || !current) return;
    stopListening();
    setSubmitting(true);
    try {
      const res = await api.answer(current.id, text);
      const isFollowUp = Boolean(res.follow_up);
      const hasNext = Boolean(res.next_question);

      if (!res.completed && !isFollowUp && !hasNext) {
        setFeedback({ kind: "retry", text: res.feedback });
        return;
      }

      const entry = { id: current.id, text: current.text, score: res.score, followup: current.followup };
      setHistory((h) => [...h, entry]);
      setFeedback({
        kind: res.completed ? "complete" : isFollowUp ? "followup" : "next",
        score: res.score,
        text: res.feedback || res.message || "Interview complete.",
        evaluation: res.evaluation || null,
        next: isFollowUp
          ? { id: res.follow_up_question_id, text: res.follow_up, followup: true, difficulty: current.difficulty }
          : hasNext ? { id: res.next_question_id, text: res.next_question, followup: false } : null,
      });
    } catch (e) {
      if (e.status === 409) { toast.push("That question was already answered. Reloading your session.", "error"); setFeedback(null); setAnswer(""); load(); }
      else toast.push(e.message, "error");
    } finally {
      setSubmitting(false);
    }
  };

  const proceed = () => {
    if (!feedback) return;
    if (feedback.kind === "retry") { setFeedback(null); setTimeout(() => areaRef.current && areaRef.current.focus(), 0); return; }
    if (feedback.kind === "complete" || !feedback.next) { navigate(`/report/${sessionId}`); return; }
    setCurrent(feedback.next);
    setAnswer("");
    setFeedback(null);
    // Pull the real difficulty badge for the new question from the server.
    api.session(sessionId).then((d) => {
      const q = d.questions.find((x) => x.question_id === feedback.next.id);
      if (q) setCurrent((c) => (c && c.id === q.question_id ? { ...c, difficulty: q.difficulty } : c));
    }).catch(() => {});
  };

  const endEarly = async () => {
    stopListening();
    try { await api.complete(sessionId); } catch (e) { toast.push(e.message, "error"); return; }
    navigate(`/report/${sessionId}`);
  };

  if (status === "loading") return <div className="container page"><PageSkeleton /></div>;
  if (status === "error") {
    return (
      <div className="container page" style={{ textAlign: "center", paddingTop: 100 }}>
        <h1 className="h1">We couldn't load this interview.</h1>
        <p className="muted mt-16">It may not exist, or it belongs to another account.</p>
        <div className="mt-24"><a className="btn btn-primary" href="#/dashboard">Back to dashboard</a></div>
      </div>
    );
  }

  const primaryDone = history.filter((h) => !h.followup).length;
  const primaryTotal = meta.total;
  const avg = history.length ? history.reduce((a, h) => a + h.score, 0) / history.length : null;
  const orbState = submitting ? "thinking" : feedback ? "speaking" : "idle";
  const inFollowUp = current && current.followup;
  const stepIndex = Math.min(primaryDone + (inFollowUp ? 0 : 1), primaryTotal);

  return (
    <div className="container page">
      <div className="row between wrap gap-16 mb-24 rise">
        <div>
          <div className="eyebrow">{meta.role} interview</div>
          <div className="muted small mt-8" style={{ textTransform: "capitalize" }}>Target: {meta.company}</div>
        </div>
        <div className="row gap-12">
          {supportsTTS && (
            <button className="btn btn-ghost btn-sm" onClick={() => setSpeakOn(!speakOn)} aria-pressed={speakOn}>
              <Icon name={speakOn ? "speaker" : "speakerOff"} size={16} /> {speakOn ? "Reading aloud" : "Muted"}
            </button>
          )}
        </div>
      </div>

      <div className="room">
        <div className="stack gap-24">
          <section className="card q-card rise d1" aria-live="polite">
            <div className="row between gap-16">
              <div className="row gap-16">
                <Orb state={orbState} />
                <div className="stack gap-8">
                  <div className="row gap-8 wrap">
                    <span className="eyebrow">{inFollowUp ? "Follow-up" : `Question ${stepIndex} of ${primaryTotal}`}</span>
                    <DifficultyBadge level={current.difficulty} />
                  </div>
                </div>
              </div>
              {!feedback && <Timer seconds={seconds} />}
            </div>
            <h1 className="q-text mt-32">{current.text}</h1>
          </section>

          {feedback ? (
            <>
              <FeedbackPanel fb={feedback} />
              <div className="row between wrap gap-16 rise">
                <span className="small muted">
                  {feedback.kind === "complete" ? "That was the last question." : feedback.kind === "retry" ? "Take your time and add some detail." : "Ready when you are."}
                </span>
                <Button variant="primary" size="lg" icon="arrow" onClick={proceed} autoFocus>
                  {feedback.kind === "complete" ? "See my report" : feedback.kind === "retry" ? "Try again" : feedback.kind === "followup" ? "Answer follow-up" : "Next question"}
                </Button>
              </div>
            </>
          ) : (
            <section className="card rise d2">
              <label className="label" htmlFor="answer">Your answer</label>
              <textarea
                id="answer" ref={areaRef} className="textarea mt-8" value={answer}
                onChange={(e) => setAnswer(e.target.value)}
                onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") submit(); }}
                placeholder="Explain it the way you would to an interviewer. Definitions, how it works, an example."
                maxLength={4000} disabled={submitting} autoFocus
              />
              <div className="row between wrap gap-16 mt-16">
                <div className="row gap-12">
                  {supportsSTT && (
                    <button type="button" className={`btn btn-icon${listening ? " mic-on" : ""}`} onClick={toggleMic} aria-pressed={listening} aria-label={listening ? "Stop dictation" : "Dictate your answer"} title="Dictate your answer">
                      <Icon name="mic" size={20} />
                    </button>
                  )}
                  <span className="tiny muted mono">{answer.trim() ? answer.trim().split(/\s+/).length : 0} words · Ctrl+Enter to submit</span>
                </div>
                <Button variant="primary" size="lg" icon="arrow" loading={submitting} disabled={!answer.trim()} onClick={submit}>
                  {submitting ? "Grading" : "Submit answer"}
                </Button>
              </div>
            </section>
          )}
        </div>

        <aside className="stack gap-24 rise d3">
          <section className="card">
            <div className="row between mb-16">
              <h2 className="h3">Progress</h2>
              <span className="tiny muted mono">{primaryDone}/{primaryTotal}</span>
            </div>
            <div className="steps" aria-label={`${primaryDone} of ${primaryTotal} questions answered`}>
              {Array.from({ length: primaryTotal }).map((_, i) => <i key={i} className={i < primaryDone ? "done" : i === primaryDone ? "now" : ""} />)}
            </div>
            <div className="row between mt-16">
              <span className="small muted">Running average</span>
              <span className={`score-pill ${avg == null ? "" : scoreTone(avg)}`}>{avg == null ? "–" : avg.toFixed(1)}</span>
            </div>
          </section>

          <section className="card">
            <h2 className="h3 mb-16">So far</h2>
            {history.length === 0 ? <p className="small muted" style={{ margin: 0 }}>Your answered questions appear here.</p> : (
              <div className="stack gap-8">
                {history.map((h) => (
                  <div key={h.id} className="history-item">
                    <span className="small grow" style={{ display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
                      {h.followup && <span className="mono faint">↳ </span>}{h.text}
                    </span>
                    <span className={`score-pill ${scoreTone(h.score)}`}>{h.score}</span>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="card">
            <h2 className="h3 mb-8">Tips</h2>
            <ul className="bullet-list">
              <li><Icon name="bulb" size={14} style={{ color: "var(--amber)" }} />Define the term first, then explain how it works.</li>
              <li><Icon name="bulb" size={14} style={{ color: "var(--amber)" }} />Add a concrete example. It lifts almost every score.</li>
              <li><Icon name="clock" size={14} style={{ color: "var(--cyan)" }} />Aim for 30 to 90 seconds spoken, or 3 to 6 sentences typed.</li>
            </ul>
            {history.length > 0 && <Button variant="ghost" size="sm" className="mt-16" onClick={endEarly}>End and see report</Button>}
          </section>
        </aside>
      </div>
    </div>
  );
}
