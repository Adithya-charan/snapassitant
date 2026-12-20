import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";

export function Card({ className, ...p }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("bg-surface rounded-lg border border-outline shadow-soft", className)} {...p} />;
}

type Tone = "neutral" | "primary" | "success" | "warning" | "danger";
const tones: Record<Tone, string> = {
  neutral: "bg-surface-high text-on-surface-variant",
  primary: "bg-secondary text-on-surface",
  success: "bg-success/15 text-success",
  warning: "bg-warning/15 text-warning",
  danger: "bg-danger/15 text-danger",
};
export function Badge({ tone = "neutral", children, className }: { tone?: Tone; children: ReactNode; className?: string }) {
  return <span className={cn("inline-flex items-center gap-1.5 rounded-sm px-2.5 py-1 text-sm font-semibold", tones[tone], className)}>{children}</span>;
}

export function EmptyState({ icon, title, body, action }: { icon?: ReactNode; title: string; body: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center text-center gap-3 p-10 min-h-[240px]">
      {icon && <div className="text-primary">{icon}</div>}
      <h2 className="text-xl font-bold">{title}</h2>
      <p className="text-on-surface-variant max-w-md">{body}</p>
      {action}
    </div>
  );
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return <div role="status" aria-label={label} className="h-6 w-6 rounded-full border-2 border-outline-strong border-t-primary animate-spin" />;
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return <div role="alert" className="rounded-sm bg-danger/10 border border-danger/30 text-danger px-3 py-2 text-sm">{children}</div>;
}
