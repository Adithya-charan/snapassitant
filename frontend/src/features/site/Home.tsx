import { ArrowRight, Bot, Briefcase, Calendar, Code2, FileText, GraduationCap, Map, MessagesSquare, Mic, PenSquare, Sparkles, Users } from "lucide-react";
import { Link } from "react-router-dom";
import { CourseTile } from "./CourseTile";
import { Loading, LoadError } from "@/components/site/bits";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/primitives";
import type { CourseCard } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { usePageContext } from "@/lib/usePageContext";
import { useEnter } from "@/lib/motion";
import { motion } from "framer-motion";

const features = [
  { to: "/courses", icon: GraduationCap, title: "Courses", body: "Structured video courses with a curriculum, progress tracking and previews." },
  { to: "/roadmaps", icon: Map, title: "Career roadmaps", body: "Step-by-step paths from beginner to job-ready, linked to courses." },
  { to: "/compiler", icon: Code2, title: "Online compiler", body: "Run JavaScript instantly in a sandboxed worker in your browser." },
  { to: "/mock-interview", icon: Mic, title: "AI mock interviews", body: "Answer by typing or voice and get scored feedback on key points." },
  { to: "/interview-prep", icon: PenSquare, title: "Interview prep", body: "Question banks by topic: JavaScript, DSA, SQL, React and more." },
  { to: "/mock-tests", icon: FileText, title: "Mock tests", body: "Timed tests with autosave and an instant, reviewable score." },
  { to: "/resume", icon: FileText, title: "Resume & ATS", body: "Build a resume and check keyword coverage against a job description." },
  { to: "/snappie", icon: Bot, title: "Snappie AI", body: "A friendly coding and career tutor you can ask anything." },
  { to: "/events", icon: Calendar, title: "Events & hackathons", body: "Workshops and build sprints you can register for." },
  { to: "/jobs", icon: Briefcase, title: "Jobs & internships", body: "Browse, save and (demo) apply to sample openings." },
  { to: "/community", icon: Users, title: "Student community", body: "Ask questions, share projects and help each other." },
];

export function Home() {
  usePageContext("home");
  const enter = useEnter();
  const { data, error, loading, reload } = useApi<{ items: CourseCard[] }>("/platform/courses");
  return (
    <>
      <section className="relative overflow-hidden border-b border-outline bg-[radial-gradient(70%_60%_at_50%_0%,rgba(60,13,87,0.75),transparent)]">
        <motion.div {...enter} className="mx-auto max-w-[1200px] px-4 md:px-8 pt-14 pb-16 md:pt-24 md:pb-28 text-center flex flex-col items-center gap-6">
          <span className="inline-flex items-center gap-2 rounded-full border border-outline-strong px-3 py-1 text-sm text-on-surface-variant"><Sparkles size={14} className="text-primary" /> Learn, practise, get hired, with an assistant that has your back</span>
          <h1 className="text-4xl md:text-7xl font-extrabold tracking-tight2 max-w-[18ch] leading-[1.05]">Skills that get you <span className="text-primary">job-ready</span></h1>
          <p className="text-lg md:text-xl text-on-surface-variant max-w-[60ch]">Video courses, mock tests, AI interviews and a resume checker, plus <strong className="text-on-surface">ResolveIQ</strong>: if something breaks while you learn, it notices, asks before it investigates, fixes what it is allowed to, and brings in a human when it can't.</p>
          <div className="flex flex-wrap gap-3 justify-center">
            <Link to="/courses"><Button size="lg">Browse courses <ArrowRight size={18} /></Button></Link>
            <Link to="/snappie"><Button size="lg" variant="outline">Ask Snappie AI</Button></Link>
          </div>
        </motion.div>
      </section>

      <section className="mx-auto max-w-[1200px] px-4 md:px-8 py-14">
        <div className="flex items-end justify-between gap-4 mb-6"><h2 className="text-2xl md:text-4xl font-extrabold">Popular courses</h2><Link to="/courses" className="text-link hover:text-on-surface font-semibold">View all →</Link></div>
        {loading ? <Loading label="Loading courses" /> : error ? <LoadError error={error} onRetry={reload} what="courses" /> :
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">{data!.items.slice(0, 4).map(c => <CourseTile key={c.code} c={c} />)}</div>}
      </section>

      <section className="mx-auto max-w-[1200px] px-4 md:px-8 pb-6">
        <h2 className="text-2xl md:text-4xl font-extrabold mb-6">Everything in one place</h2>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {features.map(({ to, icon: Icon, title, body }) => (
            <Link key={to} to={to} className="group">
              <Card className="p-5 h-full flex flex-col gap-2 hover:border-primary/60 transition-colors duration-base">
                <Icon size={22} className="text-primary" aria-hidden />
                <h3 className="font-bold text-lg group-hover:text-primary transition-colors">{title}</h3>
                <p className="text-on-surface-variant">{body}</p>
              </Card>
            </Link>
          ))}
        </div>
      </section>

      <section className="mx-auto max-w-[1200px] px-4 md:px-8 py-14">
        <Card className="p-6 md:p-10 grid md:grid-cols-2 gap-8 items-center rounded-card">
          <div>
            <div className="inline-flex items-center gap-2 text-primary font-bold mb-2"><MessagesSquare size={18} /> ResolveIQ support assistant</div>
            <h2 className="text-2xl md:text-4xl font-extrabold">Stuck? It already knows where you are.</h2>
            <p className="text-on-surface-variant mt-3">The chat bubble at the bottom-right sees the page you're on, remembers what you've already tried, and shows its sources. With your permission it can also watch for failures and look into them for you. You control it in your dashboard.</p>
          </div>
          <ul className="grid gap-3 text-on-surface-variant">
            {["Never repeats a step that already failed", "Asks before inspecting your session or running any fix", "Hands a human agent the full story, so you never repeat yourself", "Choose the AI model it uses, including local Gemma"].map(t => <li key={t} className="flex gap-2"><span className="text-primary">✓</span>{t}</li>)}
          </ul>
        </Card>
      </section>
    </>
  );
}
