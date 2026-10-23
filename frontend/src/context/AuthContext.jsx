import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { clearListCache } from "../lib/api";

const AuthContext = createContext(null);
const STORAGE_KEY = "xras_auth";

export function AuthProvider({ children }) {
  const [session, setSession] = useState(() => {
    try {
      const raw = sessionStorage.getItem(STORAGE_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  });

  useEffect(() => {
    if (session) sessionStorage.setItem(STORAGE_KEY, JSON.stringify(session));
    else sessionStorage.removeItem(STORAGE_KEY);
  }, [session]);

  const login = useCallback((token, user) => {
    clearListCache();
    const next = { token, user };
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    setSession(next);
  }, []);
  const logout = useCallback(() => {
    clearListCache();
    sessionStorage.removeItem(STORAGE_KEY);
    setSession(null);
  }, []);

  const user = session?.user || null;
  const value = useMemo(() => ({ user, token: session?.token || null, login, logout,
    isAdmin: user?.role === "xras", customerId: user?.customer_id || null }), [user, session, login, logout]);

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
}

export const useAuth = () => useContext(AuthContext);
