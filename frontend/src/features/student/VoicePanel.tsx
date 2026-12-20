import { Loader2, Mic, Square, UserRound, Volume2, VolumeX, X } from "lucide-react";
import { Room, RoomEvent, Track } from "livekit-client";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge, Card, ErrorNote } from "@/components/ui/primitives";
import { api, apiBlob, ApiError } from "@/lib/api";
import { micErrorMessage, startRecording, type Recording } from "@/lib/recorder";
import { firstFrame, spokenText } from "@/lib/speech";
import { post, type SendResult } from "@/lib/types";

type Phase = "idle" | "listening" | "thinking" | "speaking";
type AvatarState = "off" | "starting" | "on" | "unavailable";
type AvatarSession = { session_id: string; room: string; url: string; token: string; max_seconds: number };
type Live = { room: Room; sessionId: string; name: string };

const AVATAR_START_MS = 25000;

/** AI voice mode (not a human call): speech → Sarvam STT → grounded answer from the realtime LLM → Sarvam TTS.
 *  With the optional avatar on, the SAME speech is streamed to the Beyond Presence avatar, which speaks it with lip-sync; the local voice is
 *  then not played (one voice only). If the avatar is unavailable or drops, the ordinary voice is used. */
export function VoicePanel({ conversationId, lang, onResult, onClose }: { conversationId: string; lang: string; onResult: (r: SendResult) => void; onClose: () => void }) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [err, setErr] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [heard, setHeard] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [avatar, setAvatarState] = useState<AvatarState>("off");
  const [soundBlocked, setSoundBlocked] = useState(false);
  const [maxMinutes, setMaxMinutes] = useState(10);
  const avatarRef = useRef<AvatarState>("off");
  const rec = useRef<Recording | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);
  const live = useRef<Live | null>(null);
  const ending = useRef(false);
  const wait = useRef<{ timer: number; done: () => void } | null>(null);
  const videoHost = useRef<HTMLDivElement>(null);
  const audioHost = useRef<HTMLDivElement>(null);

  const setAvatar = (s: AvatarState) => { avatarRef.current = s; setAvatarState(s); };

  useEffect(() => () => { rec.current?.cancel(); audio.current?.pause(); clearWait(); void stopAvatar(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, []);

  function clearWait() { const w = wait.current; wait.current = null; if (w) { window.clearTimeout(w.timer); w.done(); } }

  async function begin() {
    setErr(null); setNotice(null); audio.current?.pause();
    try { rec.current = await startRecording(25, () => void finish()); setPhase("listening"); }
    catch (e) { setErr(micErrorMessage(e)); }
  }
  async function finish() {
    const r = rec.current; if (!r) return; rec.current = null; setPhase("thinking");
    try {
      const fd = new FormData(); fd.append("file", await r.stop(), "speech.wav"); fd.append("language", lang);
      const res = await api<SendResult>(`/voice/conversations/${conversationId}/turn`, { method: "POST", body: fd });
      onResult(res);
      setHeard(res.messages.find(m => m.role === "student")?.content ?? null);
      const reply = res.messages.find(m => m.role === "assistant");
      setSaid(reply?.content ?? null);
      if (reply) await deliver(reply.content); else setPhase("idle");
    } catch (e) { setErr(e instanceof ApiError ? e.message : "Voice turn failed. Please type instead."); setPhase("idle"); }
  }

  /** One voice only: the avatar when it is really on screen, otherwise the ordinary AI voice. */
  async function deliver(text: string) {
    if (avatarRef.current === "on" && live.current) {
      if (await speakWithAvatar(live.current, text)) return;
      setNotice("The avatar couldn't speak this answer, so the normal AI voice was used.");
    }
    await speak(text);
  }
  async function speakWithAvatar(cur: Live, text: string): Promise<boolean> {
    setPhase("speaking");
    try {
      const r = await api<{ audio_seconds: number }>(`/voice/avatar/session/${cur.sessionId}/speak`, post({ text: spokenText(text), language: lang }));
      await new Promise<void>(done => { wait.current = { timer: window.setTimeout(() => { wait.current = null; done(); }, r.audio_seconds * 1000 + 700), done }; });
      setPhase("idle");
      return true;
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) { dropAvatar("The avatar session has ended. The normal AI voice still works."); }
      return false;
    }
  }
  async function speak(text: string) {
    setPhase("speaking");
    try {
      const url = URL.createObjectURL(await apiBlob("/voice/speak", { method: "POST", body: JSON.stringify({ text: spokenText(text), language: lang }) }));
      const a = new Audio(url); audio.current = a;
      a.onended = () => { URL.revokeObjectURL(url); setPhase("idle"); };
      await a.play();
    } catch (e) { setErr(e instanceof ApiError ? `${e.message} The answer is shown in the chat.` : "Couldn't play audio. The answer is shown in the chat."); setPhase("idle"); }
  }
  async function stopSpeaking() {
    const cur = live.current;
    audio.current?.pause(); clearWait(); setPhase("idle");
    if (cur && avatarRef.current === "on") await api(`/voice/avatar/session/${cur.sessionId}/interrupt`, post()).catch(() => undefined);
  }

  /** The avatar is gone (time limit, network, server restart): say so and keep the ordinary voice. */
  function dropAvatar(message: string) {
    live.current?.room.disconnect(); live.current = null; clearWait();
    videoHost.current?.replaceChildren(); audioHost.current?.replaceChildren();
    setAvatar("unavailable"); setNotice(message); setPhase(p => (p === "speaking" ? "idle" : p));
  }

  async function startAvatar() {
    setAvatar("starting"); setErr(null); setNotice(null); setSoundBlocked(false); ending.current = false;
    try {
      const s = await api<AvatarSession>("/voice/avatar/session", post());   // answers only once the avatar is really publishing video
      setMaxMinutes(Math.max(1, Math.round(s.max_seconds / 60)));
      const r = new Room();
      live.current = { room: r, sessionId: s.session_id, name: s.room };
      let onFrame!: (ok: boolean) => void;
      const frame = new Promise<boolean>(res => { onFrame = res; });
      r.on(RoomEvent.TrackSubscribed, t => {
        if (t.kind === Track.Kind.Video) {
          const el = t.attach() as HTMLVideoElement;
          el.className = "w-full h-full object-cover rounded-xl"; el.setAttribute("data-testid", "avatar-video");
          videoHost.current?.replaceChildren(el);
          void firstFrame(el, AVATAR_START_MS).then(onFrame);
        } else if (t.kind === Track.Kind.Audio) {
          const el = t.attach(); el.setAttribute("data-testid", "avatar-audio"); audioHost.current?.replaceChildren(el);
        }
      });
      r.on(RoomEvent.AudioPlaybackStatusChanged, () => setSoundBlocked(!r.canPlaybackAudio));
      r.on(RoomEvent.Disconnected, () => { if (!ending.current && live.current?.room === r) dropAvatar("The avatar session ended (time limit or connection). The normal AI voice still works."); });
      await r.connect(s.url, s.token);
      void r.startAudio().catch(() => setSoundBlocked(true));
      const giveUp = window.setTimeout(() => onFrame(false), AVATAR_START_MS);
      const ok = await frame; window.clearTimeout(giveUp);
      if (!ok) throw new Error("no-video");
      setSoundBlocked(!r.canPlaybackAudio);
      setAvatar("on");
    } catch (e) {
      await stopAvatar();
      setAvatar("unavailable");
      setErr(e instanceof ApiError ? e.message : "The avatar didn't appear in time. The normal AI voice still works.");
    }
  }
  async function stopAvatar() {
    const cur = live.current; live.current = null; ending.current = true; clearWait();
    if (!cur) return;
    cur.room.disconnect();
    await api(`/voice/avatar/session/${cur.sessionId}/end?room=${encodeURIComponent(cur.name)}`, post()).catch(() => undefined);
  }
  async function hideAvatar() { await stopAvatar(); setAvatar("off"); setPhase(p => (p === "speaking" ? "idle" : p)); }

  const showAvatar = avatar === "on" || avatar === "starting";
  const label = { idle: "Tap the mic and speak", listening: "Listening… tap to send", thinking: "Checking the help articles…", speaking: avatar === "on" ? "The avatar is speaking…" : "Speaking…" }[phase];
  return (
    <Card className="p-5 flex flex-col gap-4 border-primary/40" aria-label="AI voice assistant">
      <div className="flex items-center gap-2"><Badge tone="primary"><Volume2 size={12} className="mr-1" />AI voice</Badge><span className="text-sm text-on-surface-variant mr-auto">An AI assistant, not a person. Use “Talk to a human” for a real agent.</span>
        <Button size="icon" variant="ghost" aria-label="Close voice mode" onClick={() => { void stopAvatar(); onClose(); }}><X size={16} /></Button></div>
      {showAvatar && (
        <div className="relative aspect-video rounded-xl bg-surface-low overflow-hidden grid place-items-center text-sm text-on-surface-variant" data-testid="avatar-stage" data-avatar={avatar}>
          <div ref={videoHost} className="absolute inset-0" />
          <div ref={audioHost} className="hidden" />
          {avatar === "starting" ? <div className="relative flex flex-col items-center gap-2"><Loader2 className="animate-spin" /><span>Starting the avatar… up to 20 seconds</span></div> : <UserRound size={40} className="opacity-0" />}
          {avatar === "on" && soundBlocked && (
            <Button size="sm" variant="secondary" className="absolute bottom-3 left-3" onClick={() => void live.current?.room.startAudio().then(() => setSoundBlocked(false))}><VolumeX size={14} className="mr-1" />Tap to hear the avatar</Button>
          )}
        </div>
      )}
      {avatar === "on" && <p className="text-xs text-on-surface-variant" data-testid="avatar-note">The avatar speaks each answer. It stops by itself after {maxMinutes} minutes, or when you close this panel.</p>}
      <div className="flex items-center gap-3">
        {phase === "speaking" ? (
          <Button size="lg" variant="secondary" onClick={() => void stopSpeaking()} aria-label="Stop speaking"><Square size={16} /> Stop</Button>
        ) : (
          <Button size="lg" variant={phase === "listening" ? "danger" : "primary"} disabled={phase === "thinking"} onClick={phase === "listening" ? finish : begin} aria-label={phase === "listening" ? "Stop and send" : "Start speaking"}>
            {phase === "thinking" ? <Loader2 className="animate-spin" size={18} /> : phase === "listening" ? <Square size={16} /> : <Mic size={18} />} {phase === "listening" ? "Send" : "Speak"}
          </Button>
        )}
        <span className="text-sm text-on-surface-variant" role="status" aria-live="polite">{label}</span>
        {avatar === "on" ? <Button size="sm" variant="ghost" className="ml-auto" onClick={() => void hideAvatar()}>Hide avatar</Button>
          : avatar !== "starting" && <Button size="sm" variant="ghost" className="ml-auto" onClick={startAvatar}>Show avatar (beta)</Button>}
      </div>
      {heard && <div className="text-sm"><span className="text-on-surface-variant">You said: </span>{heard}</div>}
      {said && <div className="text-sm text-on-surface-variant line-clamp-3">{said}</div>}
      {notice && <p className="text-xs text-on-surface-variant" role="status">{notice}</p>}
      {err && <ErrorNote>{err}</ErrorNote>}
    </Card>
  );
}
