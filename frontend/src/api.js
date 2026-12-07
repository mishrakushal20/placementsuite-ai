// Thin fetch wrapper around the FastAPI backend. No secrets live here:
// the bearer token comes from a real /login call and is kept in
// localStorage so a page refresh doesn't log the user out (the token
// itself expires server-side after 30 minutes).

export const API_BASE_URL =
  process.env.REACT_APP_API_BASE_URL || "http://127.0.0.1:8000";

const TOKEN_KEY = "ps:token";
let unauthorizedHandler = null;

export function getToken() {
  try { return localStorage.getItem(TOKEN_KEY); } catch { return null; }
}
export function setToken(token) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch { /* storage unavailable: session just won't persist */ }
}
export function onUnauthorized(fn) { unauthorizedHandler = fn; }

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function describe(detail, fallback) {
  if (!detail) return fallback;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
  }
  return fallback;
}

async function request(path, { method = "GET", body, form, auth = true } = {}) {
  const headers = {};
  const token = getToken();
  if (auth && token) headers.Authorization = `Bearer ${token}`;
  let payload;
  if (form) {
    payload = form;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }

  let res;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, { method, headers, body: payload });
  } catch {
    throw new ApiError(0, "Can't reach the server. Is the backend running?");
  }

  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }

  if (!res.ok) {
    // A 401 on a protected call means the token expired. (Login itself
    // also returns 401 for a wrong password, which is why auth=false
    // requests skip this.)
    if (res.status === 401 && auth && unauthorizedHandler) unauthorizedHandler();
    throw new ApiError(res.status, describe(data && data.detail, `Request failed (${res.status})`));
  }
  return data;
}

export const api = {
  login: (email, password) => request("/login", { method: "POST", body: { email, password }, auth: false }),
  register: (name, email, password) => request("/register", { method: "POST", body: { name, email, password }, auth: false }),
  profile: () => request("/profile"),
  roadmap: () => request("/roadmap"),
  report: () => request("/report"),
  sessions: () => request("/interview/sessions"),
  session: (id) => request(`/interview/session/${id}`),
  start: (role, company, difficulty) => request("/interview/start", { method: "POST", body: { role, company, difficulty } }),
  answer: (question_id, answer) => request("/interview/answer", { method: "POST", body: { question_id, answer } }),
  complete: (id) => request(`/interview/complete?session_id=${id}`),
  uploadResume: (file) => {
    const form = new FormData();
    form.append("file", file);
    return request("/resume/upload", { method: "POST", form });
  },
};
