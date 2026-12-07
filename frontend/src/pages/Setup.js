import { useState } from "react";
import { api } from "../api";
import { navigate } from "../router";
import { Button, Icon, useToast } from "../ui";
import { useLocalState } from "../hooks";

const ROLES = [
  { key: "backend", title: "Backend", icon: "server", body: "APIs, databases, auth, caching and system design basics." },
  { key: "frontend", title: "Frontend", icon: "palette", body: "JavaScript, React, CSS, browser internals and web security." },
  { key: "data", title: "Data and ML", icon: "database", body: "SQL, statistics, model evaluation and ML fundamentals." },
  { key: "software engineer", title: "Core CS", icon: "code", body: "DSA, OOP, DBMS, OS and networks. Great for campus drives." },
];
const COMPANIES = ["Google", "Amazon", "Infosys", "TCS", "Oracle", "Startup"];
const LEVELS = ["easy", "medium", "hard"];

export default function Setup() {
  const toast = useToast();
  const [role, setRole] = useState("backend");
  const [company, setCompany] = useState("Google");
  const [difficulty, setDifficulty] = useState("easy");
  const [voice, setVoice] = useLocalState("ps:voice", false);
  const [busy, setBusy] = useState(false);

  const start = async () => {
    if (!company.trim()) { toast.push("Add a target company, or pick one of the chips.", "error"); return; }
    setBusy(true);
    try {
      const res = await api.start(role, company.trim(), difficulty);
      navigate(`/interview/${res.session_id}`);
    } catch (e) {
      const msg = e.status === 404
        ? "No questions are available for that role and difficulty yet. Try another combination."
        : e.message;
      toast.push(msg, "error");
      setBusy(false);
    }
  };

  return (
    <div className="container page" style={{ maxWidth: 860 }}>
      <div className="rise">
        <div className="eyebrow">New interview</div>
        <h1 className="h1 mt-8">Set up your room.</h1>
        <p className="muted" style={{ margin: "8px 0 0" }}>Five questions, adaptive difficulty, instant feedback. Takes about 15 minutes.</p>
      </div>

      <section className="mt-32 rise d1">
        <div className="label mb-8">Role</div>
        <div className="grid grid-2">
          {ROLES.map((r) => (
            <button key={r.key} type="button" className={`tile${role === r.key ? " on" : ""}`} onClick={() => setRole(r.key)} aria-pressed={role === r.key}>
              <span className="ico"><Icon name={r.icon} size={22} /></span>
              <span className="h3">{r.title}</span>
              <span className="muted small">{r.body}</span>
            </button>
          ))}
        </div>
      </section>

      <section className="card mt-24 rise d2">
        <div className="grid grid-2" style={{ gap: 28 }}>
          <div className="field">
            <label className="label" htmlFor="company">Target company</label>
            <input id="company" className="input" value={company} onChange={(e) => setCompany(e.target.value)} maxLength={60} />
            <div className="row wrap gap-8 mt-8">
              {COMPANIES.map((c) => (
                <button key={c} type="button" className={`chip${company === c ? " on" : ""}`} onClick={() => setCompany(c)}>{c}</button>
              ))}
            </div>
          </div>
          <div className="stack gap-24">
            <div className="field">
              <span className="label">Starting difficulty</span>
              <div className="seg" role="group" aria-label="Difficulty">
                {LEVELS.map((l) => (
                  <button key={l} type="button" className={difficulty === l ? "on" : ""} onClick={() => setDifficulty(l)} style={{ textTransform: "capitalize" }}>{l}</button>
                ))}
              </div>
              <span className="tiny muted">It adapts as you answer. Strong answers raise it, weak ones lower it.</span>
            </div>
            <div className="field">
              <span className="label">Voice mode</span>
              <div className="seg" role="group" aria-label="Voice mode">
                <button type="button" className={!voice ? "on" : ""} onClick={() => setVoice(false)}>Text only</button>
                <button type="button" className={voice ? "on" : ""} onClick={() => setVoice(true)}>Read aloud</button>
              </div>
              <span className="tiny muted">Reads questions out loud. You can always dictate answers with the mic.</span>
            </div>
          </div>
        </div>
      </section>

      <div className="row between wrap gap-16 mt-32 rise d3">
        <span className="small muted row gap-8"><Icon name="file" size={16} /> Uploaded a resume? <a className="grad-text" href="#/resume" style={{ fontWeight: 600 }}>It personalises your first question.</a></span>
        <Button variant="primary" size="lg" icon="play" loading={busy} onClick={start}>Enter the room</Button>
      </div>
    </div>
  );
}
