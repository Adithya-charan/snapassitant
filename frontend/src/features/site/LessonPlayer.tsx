import { CheckCircle2, ChevronLeft, ChevronRight, LifeBuoy, Lock, PlayCircle, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Loading, LoadError, SignInPrompt } from "@/components/site/bits";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { onFixed, openAssistant } from "@/lib/assistantBus";
import { useAuth } from "@/lib/auth";
import { emit, setPageFacts } from "@/lib/monitor";
import { post, type CourseCard, type ModuleRef } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { usePageContext } from "@/lib/usePageContext";

interface LessonResp { course: CourseCard; lesson: { id: string; title: string; minutes: number }; modules: ModuleRef[] }
interface Playback { stream_url: string; title: string; minutes: number; demo_video: boolean }
const STALL_MS = 12000;     // a video that has not started/resumed after this long is reported as "buffering"

export function LessonPlayer() {
  const { course = "", lesson = "" } = useParams();
  const { user, loading: authLoading } = useAuth();
  usePageContext("lesson", lesson);
  const { data, error, loading, reload } = useApi<LessonResp>(user ? `/platform/lessons/${lesson}` : null, [lesson, user?.id]);
  const [pb, setPb] = useState<Playback | null>(null);
  const [pbErr, setPbErr] = useState<ApiError | null>(null);
  const [mediaErr, setMediaErr] = useState<string | null>(null);
  const [pbBusy, setPbBusy] = useState(false);
  const [done, setDone] = useState(false);
  const video = useRef<HTMLVideoElement>(null);
  const stall = useRef<{ timer?: number; since: number; reported: boolean }>({ since: 0, reported: false });

  const seq = useRef(0);        // only the latest playback request may update the screen (React StrictMode and quick retries send two)
  const uid = user?.id;
  const loadPlayback = useCallback(async () => {
    if (!uid) return;
    const mine = ++seq.current;
    setPbBusy(true); setPbErr(null); setMediaErr(null);
    try { const r = await api<Playback>(`/platform/lessons/${lesson}/playback`); if (mine === seq.current) setPb(r); }
    catch (e) { if (mine === seq.current) { setPb(null); setPbErr(e instanceof ApiError ? e : new ApiError(0, "Playback failed.")); } }
    finally { if (mine === seq.current) setPbBusy(false); }
  }, [lesson, uid]);
  useEffect(() => { setPb(null); setDone(false); void loadPlayback(); }, [loadPlayback]);

  // What this page is doing right now, for the assistant. Read lazily when the student sends a message, so it is always live.
  const live = useRef({ pb, pbErr, mediaErr, pbBusy, title: data?.lesson.title });
  live.current = { pb, pbErr, mediaErr, pbBusy, title: data?.lesson.title };
  useEffect(() => {
    setPageFacts(() => {
      const { pb: p, pbErr: pe, mediaErr: me, pbBusy: busy, title } = live.current;
      const v = video.current;
      let state = "idle";
      if (pe) state = "blocked";
      else if (me || v?.error) state = "error";
      else if (busy && !p) state = "loading";
      else if (p && v) state = v.ended ? "ended" : v.paused ? (v.readyState === 0 ? "loading" : "paused") : v.readyState < 3 ? "buffering" : "playing";
      else if (p) state = "loading";
      return {
        course, lesson, lesson_title: title, playback_state: state,
        stream_path: p ? new URL(p.stream_url, window.location.origin).pathname : undefined,   // the path only: the signed access token is never sent
        demo_video: p?.demo_video, api_status: pe?.status || undefined, api_code: pe?.code,
        ready_state: v?.readyState, network_state: v?.networkState, error_code: v?.error?.code, paused: v?.paused,
        position_s: v ? Math.round(v.currentTime) : undefined, duration_s: v && Number.isFinite(v.duration) ? Math.round(v.duration) : undefined,
      };
    });
    return () => setPageFacts(null);
  }, [course, lesson]);
  useEffect(() => onFixed(() => { if (!pb) void loadPlayback(); }), [pb, loadPlayback]);   // ResolveIQ verified a fix while this lesson was blocked

  // ---- video health reporting (state, not content): "buffering" only if it persists
  const clearStall = () => { window.clearTimeout(stall.current.timer); stall.current.timer = undefined; };
  const startStall = () => {
    if (stall.current.timer) return;
    stall.current.since = Date.now();
    stall.current.timer = window.setTimeout(() => {
      const v = video.current;
      stall.current.reported = true;
      emit("video_state", { state: "buffering", course, lesson, wait_ms: Date.now() - stall.current.since, ready_state: v?.readyState, network_state: v?.networkState }, "warning");
    }, STALL_MS);
  };
  const onPlaying = () => { clearStall(); if (stall.current.reported) { stall.current.reported = false; emit("video_state", { state: "playing", course, lesson }); } else emit("video_state", { state: "playing", course, lesson }); };
  useEffect(() => { if (pb) startStall(); return clearStall; /* eslint-disable-next-line */ }, [pb]);

  const markDone = async () => { try { await api("/platform/items", { method: "POST", body: JSON.stringify({ kind: "lesson_done", ref: lesson }) }); setDone(true); } catch { /* shown by next load */ } };

  if (authLoading) return <Loading />;
  if (!user) return <div className="mx-auto max-w-[800px] px-4 py-16"><SignInPrompt what="watch this lesson" /></div>;
  if (loading) return <Loading label="Loading lesson" />;
  if (error || !data) return <div className="mx-auto max-w-[800px] px-4 py-16"><LoadError error={error ?? new ApiError(404, "Lesson not found")} onRetry={reload} what="this lesson" /></div>;

  const flat = data.modules.flatMap(m => m.lessons);
  const idx = flat.findIndex(l => l.id === lesson);
  const prev = flat[idx - 1], next = flat[idx + 1];
  const failed = pbErr || mediaErr;
  return (
    <div className="mx-auto max-w-[1300px] px-4 md:px-8 py-6 md:py-10 grid gap-6 lg:grid-cols-[1fr_340px]" data-testid="lesson-page">
      <div className="min-w-0 grid gap-4 content-start">
        <nav aria-label="Breadcrumb" className="text-sm text-on-surface-variant"><Link to={`/courses/${course}`} className="hover:text-on-surface">{data.course.title}</Link> › {data.lesson.title}</nav>
        <h1 className="text-2xl md:text-4xl font-extrabold">{data.lesson.title}</h1>

        <div className="rounded-lg overflow-hidden border border-outline bg-surface-low aspect-video relative">
          {pbBusy && !pb && <div className="absolute inset-0 grid place-items-center"><Loading label="Loading video" /></div>}
          {failed && (
            <div data-testid="lesson-error" role="alert" className="absolute inset-0 grid place-items-center p-6 text-center">
              <div className="grid gap-3 justify-items-center max-w-[44ch]">
                <Lock className="text-warning" size={28} aria-hidden />
                <h2 className="text-xl font-bold">This lesson can't be played right now</h2>
                <p className="text-on-surface-variant">{pbErr?.message ?? mediaErr}</p>
                {pbErr?.code && <p className="text-xs text-on-surface-muted">Reason code: {pbErr.code}</p>}
                <div className="flex flex-wrap gap-2 justify-center">
                  <Button data-testid="retry-playback" variant="outline" onClick={loadPlayback} disabled={pbBusy}><RefreshCw size={16} /> Try again</Button>
                  <Button onClick={() => openAssistant("My lesson video isn't playing")}><LifeBuoy size={16} /> Ask ResolveIQ</Button>
                </div>
              </div>
            </div>)}
          {pb && !failed && (
            <div data-testid="lesson-player" className="absolute inset-0 bg-black">
              <video ref={video} src={pb.stream_url} controls playsInline preload="auto" className="w-full h-full" data-testid="lesson-video"
                onWaiting={startStall} onStalled={startStall} onPlaying={onPlaying} onCanPlay={() => { if (video.current?.paused) clearStall(); }} onEnded={() => { void markDone(); }}
                onError={() => {
                  const v = video.current; clearStall();
                  emit("video_state", { state: "error", course, lesson, error_code: v?.error?.code, ready_state: v?.readyState, network_state: v?.networkState }, "error");
                  setMediaErr("The video file couldn't be loaded. This is usually a connection or browser problem.");
                }} />
              {pb.demo_video && <span className="absolute top-2 left-2 rounded-xs bg-black/70 px-2 py-0.5 text-xs">Demo video: every lesson uses the same sample clip</span>}
            </div>)}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {prev ? <Link to={`/learn/${course}/${prev.id}`}><Button variant="outline" size="sm"><ChevronLeft size={16} /> Previous</Button></Link> : null}
          {next ? <Link to={`/learn/${course}/${next.id}`}><Button variant="outline" size="sm">Next <ChevronRight size={16} /></Button></Link> : null}
          <Button size="sm" variant={done ? "ghost" : "primary"} className="ml-auto" onClick={markDone} disabled={done || !!failed}>{done ? <><CheckCircle2 size={16} className="text-success" /> Completed</> : "Mark as complete"}</Button>
        </div>
      </div>

      <aside aria-label="Course content" className="grid gap-3 content-start">
        {data.modules.map(m => (
          <Card key={m.title} className="overflow-hidden">
            <div className="px-4 py-2.5 text-sm font-bold bg-surface-high/60">{m.title}</div>
            {m.lessons.map(l => (
              <Link key={l.id} to={`/learn/${course}/${l.id}`} aria-current={l.id === lesson ? "page" : undefined}
                className={"flex items-center gap-2 px-4 py-2.5 text-sm border-t border-outline hover:bg-surface-high/50 " + (l.id === lesson ? "text-primary font-bold" : "text-on-surface-variant")}>
                <PlayCircle size={16} aria-hidden /> <span className="flex-1">{l.title}</span><span>{l.minutes}m</span>
              </Link>))}
          </Card>))}
      </aside>
    </div>
  );
}
