import { ChevronDown, LogOut, Menu, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { Logo } from "@/components/shell/AppShell";
import { Button } from "@/components/ui/button";
import { FloatingAssistant } from "@/features/assistant/FloatingAssistant";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/cn";

const groups = [
  { label: "Learn", items: [{ to: "/courses", label: "Courses" }, { to: "/roadmaps", label: "Career roadmaps" }, { to: "/compiler", label: "Online compiler" }] },
  { label: "Practice", items: [{ to: "/mock-tests", label: "Mock tests" }, { to: "/mock-interview", label: "AI mock interview" }, { to: "/interview-prep", label: "Interview prep" }] },
  { label: "Career", items: [{ to: "/resume", label: "Resume & ATS" }, { to: "/jobs", label: "Jobs & internships" }, { to: "/events", label: "Events & hackathons" }] },
];
const link = ({ isActive }: { isActive: boolean }) => cn("px-3 h-10 inline-flex items-center rounded-sm text-[15px] font-semibold transition-colors duration-base", isActive ? "text-primary" : "text-on-surface-variant hover:text-on-surface");

function Dropdown({ label, items }: { label: string; items: { to: string; label: string }[] }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const loc = useLocation();
  useEffect(() => setOpen(false), [loc.pathname]);
  useEffect(() => {
    const off = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", off); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", off); document.removeEventListener("keydown", esc); };
  }, []);
  return (
    <div ref={ref} className="relative">
      <button aria-expanded={open} aria-haspopup="menu" onClick={() => setOpen(o => !o)} className="px-3 h-10 inline-flex items-center gap-1 rounded-sm text-[15px] font-semibold text-on-surface-variant hover:text-on-surface">
        {label} <ChevronDown size={14} className={cn("transition-transform duration-base", open && "rotate-180")} aria-hidden />
      </button>
      {open && (
        <div role="menu" className="absolute left-0 top-11 z-40 min-w-[220px] rounded-md bg-surface border border-outline-strong p-1.5 shadow-card">
          {items.map(i => <NavLink key={i.to} role="menuitem" to={i.to} className={({ isActive }) => cn("block rounded-xs px-3 py-2 text-[15px] font-semibold hover:bg-surface-high", isActive ? "text-primary" : "text-on-surface-variant hover:text-on-surface")}>{i.label}</NavLink>)}
        </div>
      )}
    </div>
  );
}

export function SiteLayout() {
  const { user, logout, diagnostic } = useAuth();
  const [menu, setMenu] = useState(false);
  const loc = useLocation();
  useEffect(() => { setMenu(false); window.scrollTo(0, 0); }, [loc.pathname]);
  const staff = user && user.role !== "student";
  return (
    <div className="min-h-full flex flex-col">
      <div className="bg-secondary/60 border-b border-outline-strong text-center text-xs md:text-sm py-1.5 px-3 text-on-surface-variant" data-testid="demo-banner">
        <strong className="text-on-surface">Demo prototype</strong> inspired by Techsnap. All courses, jobs and events are sample data. This is not an official Techsnap product.
      </div>
      <header className="sticky top-0 z-30 bg-background/90 backdrop-blur border-b border-outline">
        <div className="mx-auto max-w-[1200px] px-4 md:px-8 h-16 flex items-center gap-2">
          <Link to="/" aria-label="Home" className="mr-4"><Logo /></Link>
          <nav aria-label="Main" className="hidden md:flex items-center gap-0.5">
            {groups.map(g => <Dropdown key={g.label} {...g} />)}
            <NavLink to="/snappie" className={link}>Snappie AI</NavLink>
            <NavLink to="/community" className={link}>Community</NavLink>
          </nav>
          <div className="ml-auto flex items-center gap-2">
            {user ? (<>
              <Link to={staff ? "/agent" : "/dashboard"}><Button variant="outline" size="sm">{staff ? "Agent console" : "My dashboard"}</Button></Link>
              <Button variant="ghost" size="sm" onClick={logout} aria-label="Sign out" className="hidden md:inline-flex"><LogOut size={16} /></Button>
            </>) : (<>
              <Link to="/login"><Button variant="ghost" size="sm">Sign in</Button></Link>
              <Link to="/login?register=1" className="hidden sm:block"><Button size="sm">Join free</Button></Link>
            </>)}
            <button className="md:hidden h-10 w-10 grid place-items-center rounded-sm hover:bg-surface-high" onClick={() => setMenu(m => !m)} aria-label={menu ? "Close menu" : "Open menu"} aria-expanded={menu}>{menu ? <X size={20} /> : <Menu size={20} />}</button>
          </div>
        </div>
        {menu && (
          <nav aria-label="Mobile" className="md:hidden border-t border-outline bg-surface-low px-4 py-3 grid gap-4 max-h-[75vh] overflow-y-auto">
            {groups.map(g => <div key={g.label}><div className="text-xs uppercase tracking-wider text-on-surface-muted mb-1">{g.label}</div>{g.items.map(i => <NavLink key={i.to} to={i.to} className={link}>{i.label}</NavLink>)}</div>)}
            <div><NavLink to="/snappie" className={link}>Snappie AI</NavLink><NavLink to="/community" className={link}>Community</NavLink></div>
            {user && <Button variant="outline" onClick={logout}><LogOut size={16} /> Sign out</Button>}
          </nav>
        )}
      </header>
      <main className="flex-1"><Outlet /></main>
      <footer className="border-t border-outline bg-surface-low mt-16">
        <div className="mx-auto max-w-[1200px] px-4 md:px-8 py-10 grid gap-8 md:grid-cols-4 text-sm">
          <div className="md:col-span-2"><Logo /><p className="mt-3 text-on-surface-variant max-w-[44ch]">A hackathon prototype of a learning platform with <strong>ResolveIQ</strong>, an AI support assistant that notices problems, investigates with your permission, and hands off to a human with the full story.</p></div>
          {groups.slice(0, 2).map(g => <div key={g.label}><div className="font-bold mb-2">{g.label}</div><ul className="grid gap-1.5">{g.items.map(i => <li key={i.to}><Link className="text-on-surface-variant hover:text-on-surface" to={i.to}>{i.label}</Link></li>)}</ul></div>)}
        </div>
        <div className="border-t border-outline py-4 text-center text-xs text-on-surface-muted">Sample data only. Payments, jobs, events and certificates are simulated.</div>
      </footer>
      {!diagnostic && <FloatingAssistant />}
    </div>
  );
}
