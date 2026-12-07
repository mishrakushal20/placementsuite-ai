import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, getToken, onUnauthorized, setToken } from "./api";
import { navigate } from "./router";

const AuthCtx = createContext(null);
export const useAuth = () => useContext(AuthCtx);

export function AuthProvider({ children, onExpired }) {
  const [token, setTok] = useState(getToken);
  const [user, setUser] = useState(null);

  const logout = useCallback(() => {
    setToken(null);
    setTok(null);
    setUser(null);
    navigate("/");
  }, []);

  // Any protected call that returns 401 means the 30-minute token expired.
  useEffect(() => {
    onUnauthorized(() => {
      setToken(null);
      setTok(null);
      setUser(null);
      if (onExpired) onExpired();
      navigate("/login");
    });
  }, [onExpired]);

  useEffect(() => {
    if (!token) return undefined;
    let cancelled = false;
    api.profile().then((p) => { if (!cancelled) setUser({ email: p.email, name: p.name }); }).catch(() => {});
    return () => { cancelled = true; };
  }, [token]);

  const login = useCallback(async (email, password) => {
    const res = await api.login(email, password);
    setToken(res.access_token);
    setTok(res.access_token);
  }, []);

  const register = useCallback(async (name, email, password) => {
    await api.register(name, email, password);
    await login(email, password);
  }, [login]);

  const value = useMemo(
    () => ({ token, user, isAuthed: Boolean(token), login, register, logout }),
    [token, user, login, register, logout]
  );
  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>;
}
