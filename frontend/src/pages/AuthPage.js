import { useState } from "react";
import { useAuth } from "../auth";
import { navigate } from "../router";
import { Button, Icon, Orb } from "../ui";

export default function AuthPage({ mode }) {
  const isRegister = mode === "register";
  const { login, register } = useAuth();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    if (isRegister && name.trim().length < 2) return setError("Please enter your name.");
    if (!/^\S+@\S+\.\S+$/.test(email)) return setError("Enter a valid email address.");
    if (password.length < 8) return setError("Password must be at least 8 characters.");
    setBusy(true);
    try {
      if (isRegister) await register(name.trim(), email.trim(), password);
      else await login(email.trim(), password);
      navigate("/dashboard");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth">
      <aside className="auth-side">
        <Orb size={84} />
        <h1 className="h-display" style={{ fontSize: "clamp(2.4rem, 4vw, 3.6rem)" }}>
          {isRegister ? <>Walk in <span className="grad-text">prepared.</span></> : <>Welcome <span className="grad-text">back.</span></>}
        </h1>
        <p className="quote">
          {isRegister
            ? "Create a free account to save your sessions, track weak topics and get a roadmap that updates after every interview."
            : "Pick up where you left off. Your history, scores and roadmap are waiting."}
        </p>
        <ul className="bullet-list">
          {["Adaptive questions and follow-ups", "Instant AI feedback with a model answer", "Progress tracked across sessions"].map((t) => (
            <li key={t}><Icon name="check" size={16} style={{ color: "var(--green)" }} />{t}</li>
          ))}
        </ul>
      </aside>
      <div className="auth-form-wrap">
        <form className="card pad-lg auth-card rise" onSubmit={submit} noValidate>
          <h2 className="h2">{isRegister ? "Create your account" : "Log in"}</h2>
          <p className="muted small" style={{ margin: "8px 0 24px" }}>
            {isRegister ? "It takes about ten seconds." : "Enter your details to continue."}
          </p>
          <div className="stack gap-16">
            {isRegister && (
              <div className="field">
                <label className="label" htmlFor="name">Full name</label>
                <input id="name" className="input" value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" placeholder="Asha Rao" />
              </div>
            )}
            <div className="field">
              <label className="label" htmlFor="email">Email</label>
              <input id="email" className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" placeholder="you@college.edu" />
            </div>
            <div className="field">
              <label className="label" htmlFor="password">Password</label>
              <input id="password" className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete={isRegister ? "new-password" : "current-password"} placeholder="At least 8 characters" />
            </div>
            {error && <div className="field-error" role="alert">{error}</div>}
            <Button variant="primary" size="lg" type="submit" loading={busy}>{isRegister ? "Create account" : "Log in"}</Button>
          </div>
          <p className="small muted mt-24" style={{ textAlign: "center", marginBottom: 0 }}>
            {isRegister ? "Already have an account? " : "New here? "}
            <a className="grad-text" href={isRegister ? "#/login" : "#/register"} style={{ fontWeight: 600 }}>{isRegister ? "Log in" : "Create an account"}</a>
          </p>
        </form>
      </div>
    </div>
  );
}
