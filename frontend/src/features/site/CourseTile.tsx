import { Clock, Star, Users } from "lucide-react";
import { Link } from "react-router-dom";
import { inr } from "@/components/site/bits";
import { Badge, Card } from "@/components/ui/primitives";
import type { CourseCard } from "@/lib/types";

export function CourseTile({ c }: { c: CourseCard }) {
  return (
    <Link to={`/courses/${c.code}`} className="group h-full">
      <Card className="h-full flex flex-col overflow-hidden hover:border-primary/60 transition-colors duration-base">
        <div className="h-28 bg-[linear-gradient(135deg,#3C0D57,#160D29_60%,#EE11BD33)] p-4 flex items-end"><Badge tone="primary">{c.level}</Badge></div>
        <div className="p-4 flex flex-col gap-2 flex-1">
          <h3 className="font-bold text-lg leading-snug group-hover:text-primary transition-colors">{c.title}</h3>
          <p className="text-sm text-on-surface-variant line-clamp-2">{c.tagline}</p>
          <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-on-surface-variant pt-2">
            <span className="inline-flex items-center gap-1"><Star size={14} className="text-warning" /> {c.rating}</span>
            <span className="inline-flex items-center gap-1"><Clock size={14} /> {c.weeks} wk</span>
            <span className="inline-flex items-center gap-1"><Users size={14} /> {c.learners.toLocaleString("en-IN")}</span>
            <span className="ml-auto font-bold text-on-surface">{inr(c.price_inr)}</span>
          </div>
        </div>
      </Card>
    </Link>
  );
}
