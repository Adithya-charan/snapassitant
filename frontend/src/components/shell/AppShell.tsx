import { AlertTriangle, BarChart3, BookOpen, FlaskConical, Globe, Headset, History, LayoutDashboard, LogOut, MessageCircle, Ticket } from "lucide-react";
import { Link } from "react-router-dom";
import type { ReactNode } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/cn";

const studentNav = [
  { to: "/student", label: "Assistant", icon: MessageCircle, end: true },
  { to: "/student/history", label: "History", icon: History },
  { to: "/student/tickets", label: "My tickets", icon: Ticket },
];
const agentNav = [
  { to: "/agent", label: "Queue", icon: LayoutDashboard, end: true },
  { to: "/agent/tickets", label: "Tickets", icon: Ticket },
  { to: "/agent/calls", label: "Calls", icon: Headset },
  { to: "/agent/incidents", label: "Incidents", icon: AlertTriangle },
  { to: "/agent/knowledge", label: "Knowledge", icon: BookOpen },
  { to: "/agent/analytics", label: "Analytics", icon: BarChart3 },
];
const adminNav = [{ to: "/agent/dev", label: "Developer Mode", icon: FlaskConical, end: false }];

export function Logo() {
  return (
    <div className="flex items-center gap-2 font-extrabold text-lg tracking-tight2">
      <span className="grid place-items-center h-8 w-8 rounded-sm bg-primary text-on-primary">R</span>
      <span>Resolve<span className="text-primary">IQ</span></span>
    </div>
  );
}

export function AppShell({ children }: { children?: ReactNode }) {
  const { user, logout } = useAuth();
  const nav: { to: string; label: string; icon: typeof Ticket; end?: boolean }[] = user?.role === "student" ? studentNav : user?.role === "admin" ? [...agentNav, ...adminNav] : agentNav;
  return (
    <div className="h-full flex flex-col md:flex-row">
      <aside className="hidden md:flex w-[240px] shrink-0 flex-col gap-6 bg-surface-low border-r border-outline p-4">
        <div className="px-2 pt-2"><Logo /></div>
        <nav aria-label="Main" className="flex flex-col gap-1">
          {nav.map(({ to, label, icon: Icon, end }) => (
            <NavLink key={to} to={to} end={end}
              className={({ isActive }) => cn("flex items-center gap-3 rounded-sm px-3 h-11 text-[15px] font-bold transition-colors duration-base ease-ts",
                isActive ? "bg-secondary text-on-surface" : "text-on-surface-variant hover:bg-surface-high hover:text-on-surface")}>
              <Icon size={18} aria-hidden /> {label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto flex flex-col gap-2 border-t border-outline pt-4">
          <div className="px-2 min-w-0">
            <div className="text-sm font-semibold truncate">{user?.name}</div>
            <div className="text-xs text-on-surface-variant capitalize">{user?.role}</div>
          </div>
          <Link to="/"><Button variant="ghost" size="sm" className="justify-start w-full"><Globe size={16} /> Techsnap site (demo)</Button></Link>
          <Button variant="ghost" size="sm" onClick={logout} className="justify-start"><LogOut size={16} /> Sign out</Button>
        </div>
      </aside>

      <header className="md:hidden flex items-center justify-between px-4 h-14 bg-surface-low border-b border-outline">
        <Logo />
        <Button variant="ghost" size="sm" onClick={logout} aria-label="Sign out"><LogOut size={16} /></Button>
      </header>

      <main className="flex-1 min-w-0 min-h-0 overflow-hidden">{children ?? <Outlet />}</main>

      <nav aria-label="Main mobile" className="md:hidden grid auto-cols-fr grid-flow-col bg-surface-low border-t border-outline">
        {nav.map(({ to, label, icon: Icon, end }) => (
          <NavLink key={to} to={to} end={end}
            className={({ isActive }) => cn("flex flex-col items-center justify-center gap-0.5 h-14 text-xs font-semibold", isActive ? "text-primary" : "text-on-surface-variant")}>
            <Icon size={20} aria-hidden /> {label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
