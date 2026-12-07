import { Logo, Icon } from "../ui";
import { useAuth } from "../auth";

const LINKS = [
  { to: "/dashboard", label: "Dashboard", route: "dashboard" },
  { to: "/setup", label: "Practice", route: "setup" },
  { to: "/roadmap", label: "Roadmap", route: "roadmap" },
  { to: "/resume", label: "Resume", route: "resume" },
];

export function Nav({ route }) {
  const { isAuthed, user, logout } = useAuth();
  const inInterview = route === "interview";
  const initial = (user ? (user.name || user.email || "?") : "?").trim().charAt(0).toUpperCase();

  return (
    <header className="nav">
      <div className="container nav-inner">
        <Logo />
        {isAuthed ? (
          <>
            {!inInterview && (
              <nav className="nav-links" aria-label="Main">
                {LINKS.map((l) => (
                  <a key={l.to} href={`#${l.to}`} className={`nav-link${route === l.route ? " active" : ""}`}>{l.label}</a>
                ))}
              </nav>
            )}
            <div className="row gap-12">
              {inInterview && <a className="btn btn-ghost btn-sm hide-sm" href="#/dashboard">Leave room</a>}
              <span className="avatar" title={user ? user.email : ""}>{initial}</span>
              <button className="btn btn-ghost btn-sm" onClick={logout} aria-label="Log out"><Icon name="logout" size={16} /><span className="hide-sm">Log out</span></button>
            </div>
          </>
        ) : (
          <div className="row gap-8">
            {route !== "login" && <a className="btn btn-ghost btn-sm" href="#/login">Log in</a>}
            {route !== "register" && <a className="btn btn-primary btn-sm" href="#/register">Get started</a>}
          </div>
        )}
      </div>
    </header>
  );
}
