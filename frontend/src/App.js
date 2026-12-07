import { useCallback, useEffect } from "react";
import { AuthProvider, useAuth } from "./auth";
import { Ambient, ToastProvider, useToast } from "./ui";
import { match, navigate, usePath } from "./router";
import { Nav } from "./pages/Nav";
import Landing from "./pages/Landing";
import AuthPage from "./pages/AuthPage";
import Dashboard from "./pages/Dashboard";
import Setup from "./pages/Setup";
import Interview from "./pages/Interview";
import Report from "./pages/Report";
import Roadmap from "./pages/Roadmap";
import Resume from "./pages/Resume";

const PUBLIC = new Set(["landing", "login", "register", "notfound"]);

const STATIC = {
  "/": "landing", "/login": "login", "/register": "register", "/dashboard": "dashboard",
  "/setup": "setup", "/roadmap": "roadmap", "/resume": "resume",
};

function resolve(path) {
  if (STATIC[path]) return { name: STATIC[path], params: {} };
  const interview = match("/interview/:id", path);
  if (interview) return { name: "interview", params: interview };
  const report = match("/report/:id", path);
  if (report) return { name: "report", params: report };
  return { name: "notfound", params: {} };
}

function Routes() {
  const path = usePath();
  const { isAuthed } = useAuth();
  const { name, params } = resolve(path);
  const needsAuth = !PUBLIC.has(name);

  // Route guards live in an effect so we never navigate during render.
  useEffect(() => {
    if (needsAuth && !isAuthed) navigate("/login");
    if ((name === "login" || name === "register") && isAuthed) navigate("/dashboard");
  }, [name, needsAuth, isAuthed]);

  if (needsAuth && !isAuthed) return null;

  let view = null;
  switch (name) {
    case "landing": view = <Landing />; break;
    case "login": view = <AuthPage mode="login" />; break;
    case "register": view = <AuthPage mode="register" />; break;
    case "dashboard": view = <Dashboard />; break;
    case "setup": view = <Setup />; break;
    case "roadmap": view = <Roadmap />; break;
    case "resume": view = <Resume />; break;
    case "interview": view = <Interview key={params.id} sessionId={params.id} />; break;
    case "report": view = <Report key={params.id} sessionId={params.id} />; break;
    default:
      view = (
        <div className="container page" style={{ textAlign: "center", paddingTop: 120 }}>
          <div className="eyebrow">404</div>
          <h1 className="h1 mt-16">That page doesn't exist.</h1>
          <p className="muted mt-16"><a className="grad-text" href="#/">Take me home</a></p>
        </div>
      );
  }

  return (
    <>
      <Nav route={name} />
      <main>{view}</main>
    </>
  );
}

function ExpiredWatcher({ children }) {
  const toast = useToast();
  const onExpired = useCallback(() => toast.push("Your session expired. Please log in again.", "error"), [toast]);
  return <AuthProvider onExpired={onExpired}>{children}</AuthProvider>;
}

export default function App() {
  return (
    <ToastProvider>
      <Ambient />
      <ExpiredWatcher>
        <Routes />
      </ExpiredWatcher>
    </ToastProvider>
  );
}
