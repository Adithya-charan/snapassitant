import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useSearchParams } from "react-router-dom";
import { Logo } from "@/components/shell/AppShell";
import { Button } from "@/components/ui/button";
import { Card, ErrorNote } from "@/components/ui/primitives";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useEnter } from "@/lib/motion";
import { motion } from "framer-motion";

export function homeFor(role: string) { return role === "student" ? "/dashboard" : "/agent"; }

const input = "w-full h-12 rounded-sm bg-surface-low border border-outline-strong px-4 text-base text-on-surface placeholder:text-on-surface-muted focus:border-primary transition-colors duration-base outline-none";

export function LoginPage() {
  const { user, login, register } = useAuth();
  const [params] = useSearchParams();
  const from = (useLocation().state as { from?: string } | null)?.from;
  const [mode, setMode] = useState<"login" | "register">(params.get("register") ? "register" : "login");
  const [name, setName] = useState(""); const [email, setEmail] = useState(""); const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false); const [err, setErr] = useState<string | null>(null);
  const enter = useEnter();
  if (user) return <Navigate to={from && user.role === "student" ? from : homeFor(user.role)} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null);
    try { mode === "login" ? await login(email, password) : await register(name, email, password); }
    catch (x) { setErr(x instanceof ApiError ? x.message : "Something went wrong."); }
    finally { setBusy(false); }
  }

  return (
    <div className="min-h-full grid place-items-center p-6 bg-[radial-gradient(60%_50%_at_50%_0%,rgba(60,13,87,0.6),transparent)]">
      <motion.div {...enter} className="w-full max-w-[440px]">
        <div className="flex justify-center mb-6"><Logo /></div>
        <Card className="p-6 md:p-8 rounded-xl shadow-card">
          <h1 className="text-2xl font-bold">{mode === "login" ? "Sign in to support" : "Create your student account"}</h1>
          <p className="text-on-surface-variant mt-1 mb-6">Students and Techsnap support agents sign in here.</p>
          <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
            {mode === "register" && (<label className="text-sm font-semibold">Name<input className={input + " mt-1"} value={name} onChange={e => setName(e.target.value)} autoComplete="name" required /></label>)}
            <label className="text-sm font-semibold">Email<input className={input + " mt-1"} type="email" value={email} onChange={e => setEmail(e.target.value)} autoComplete="email" required /></label>
            <label className="text-sm font-semibold">Password<input className={input + " mt-1"} type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete={mode === "login" ? "current-password" : "new-password"} minLength={8} required /></label>
            {err && <ErrorNote>{err}</ErrorNote>}
            <Button type="submit" size="lg" disabled={busy || !email || !password || (mode === "register" && !name)} className="mt-2">{busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}</Button>
          </form>
          <button className="mt-4 text-sm text-link hover:text-on-surface underline-offset-4 hover:underline" onClick={() => { setMode(mode === "login" ? "register" : "login"); setErr(null); }}>
            {mode === "login" ? "New student? Create an account" : "Already registered? Sign in"}
          </button>
        </Card>
      </motion.div>
    </div>
  );
}
