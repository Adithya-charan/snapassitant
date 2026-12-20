import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api, setToken, type TokenOut, type User } from "./api";
import { setMonitorUser, startMonitor } from "./monitor";

interface Ctx {
  user: User | null;
  loading: boolean;
  /** true when this browser session belongs to the read-only Browser Agent (never shown to students). */
  diagnostic: boolean;
  login: (email: string, password: string) => Promise<User>;
  register: (name: string, email: string, password: string) => Promise<User>;
  logout: () => Promise<void>;
  patchUser: (p: Partial<User>) => void;
}
const AuthCtx = createContext<Ctx | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [diagnostic, setDiagnostic] = useState(false);

  const accept = (t: TokenOut) => { setToken(t.access_token); setUser(t.user); setDiagnostic(!!t.diagnostic); return t.user; };

  useEffect(() => { startMonitor(); }, []);
  useEffect(() => { setMonitorUser(user?.role ?? "guest", !!user?.diagnostics_consent, diagnostic); }, [user, diagnostic]);
  useEffect(() => {
    api<TokenOut>("/auth/refresh", { method: "POST" }, { quiet: true }).then(accept).catch(() => undefined).finally(() => setLoading(false));
  }, []);

  const value: Ctx = {
    user, loading, diagnostic,
    login: async (email, password) => accept(await api<TokenOut>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) })),
    register: async (name, email, password) => accept(await api<TokenOut>("/auth/register", { method: "POST", body: JSON.stringify({ name, email, password }) })),
    logout: async () => { await api("/auth/logout", { method: "POST" }, { quiet: true }).catch(() => undefined); setToken(null); setUser(null); setDiagnostic(false); },
    patchUser: p => setUser(u => (u ? { ...u, ...p } : u)),
  };
  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>;
}

export function useAuth() {
  const c = useContext(AuthCtx);
  if (!c) throw new Error("useAuth outside AuthProvider");
  return c;
}
