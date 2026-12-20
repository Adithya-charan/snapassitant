import { AlertTriangle, RefreshCw } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Card, Spinner } from "@/components/ui/primitives";
import type { ApiError } from "@/lib/api";
import { cn } from "@/lib/cn";

export function Page({ title, intro, children, actions, className }: { title: string; intro?: string; children: ReactNode; actions?: ReactNode; className?: string }) {
  return (
    <div className={cn("mx-auto w-full max-w-[1200px] px-4 md:px-8 py-8 md:py-12", className)}>
      <div className="flex flex-wrap items-end gap-4 mb-8">
        <div className="mr-auto min-w-0">
          <h1 className="text-3xl md:text-5xl font-extrabold tracking-tight2">{title}</h1>
          {intro && <p className="text-on-surface-variant text-lg mt-2 max-w-[62ch]">{intro}</p>}
        </div>
        {actions}
      </div>
      {children}
    </div>
  );
}

/** Honest label for anything that isn't a real system. */
export function SimNote({ children }: { children: ReactNode }) {
  return <div className="inline-flex items-start gap-2 rounded-sm border border-warning/40 bg-warning/10 text-warning px-3 py-2 text-sm font-semibold"><span aria-hidden>◐</span><span>{children}</span></div>;
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return <div className="grid place-items-center py-16 gap-3 text-on-surface-variant"><Spinner label={label} /><span className="text-sm">{label}…</span></div>;
}

export function LoadError({ error, onRetry, what = "this page" }: { error: ApiError; onRetry?: () => void; what?: string }) {
  return (
    <Card className="p-6 flex flex-col items-start gap-3 border-danger/40" data-testid="load-error">
      <div className="flex items-center gap-2 font-bold text-danger"><AlertTriangle size={18} /> Couldn't load {what}</div>
      <p className="text-on-surface-variant">{error.message}</p>
      {onRetry && <Button variant="outline" onClick={onRetry}><RefreshCw size={16} /> Try again</Button>}
    </Card>
  );
}

export function SignInPrompt({ what }: { what: string }) {
  return (
    <Card className="p-8 text-center flex flex-col items-center gap-3">
      <h2 className="text-xl font-bold">Sign in to {what}</h2>
      <p className="text-on-surface-variant max-w-md">This is a demo prototype. Create a free student account to try it. Nothing here is a real Techsnap account.</p>
      <div className="flex gap-2"><Link to="/login"><Button>Sign in or register</Button></Link></div>
    </Card>
  );
}

export const field = "w-full h-12 rounded-sm bg-surface-low border border-outline-strong px-4 text-base text-on-surface placeholder:text-on-surface-muted focus:border-primary transition-colors duration-base outline-none";
export const area = "w-full rounded-sm bg-surface-low border border-outline-strong px-4 py-3 text-base text-on-surface placeholder:text-on-surface-muted focus:border-primary transition-colors duration-base outline-none";
export const inr = (n: number) => (n === 0 ? "Free" : `₹${n.toLocaleString("en-IN")}`);
