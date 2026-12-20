import { Loader2, Mic, Square } from "lucide-react";
import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { api, ApiError } from "@/lib/api";
import { emit } from "@/lib/monitor";
import { micErrorMessage, startRecording, type Recording } from "@/lib/recorder";

/** Dictation: speak → Sarvam STT → text lands in the message box for the student to review and send. */
export function VoiceButton({ lang, disabled, onTranscript, onError }: { lang: string; disabled?: boolean; onTranscript: (t: string) => void; onError: (m: string) => void }) {
  const [state, setState] = useState<"idle" | "rec" | "busy">("idle");
  const rec = useRef<Recording | null>(null);

  async function toggle() {
    if (state === "busy") return;
    if (state === "idle") {
      try { rec.current = await startRecording(25, () => void finish()); setState("rec"); emit("mic_ok"); }
      catch (e) { emit("mic_error", { name: (e as { name?: string })?.name ?? "Error" }, "warning"); onError(micErrorMessage(e)); }
      return;
    }
    await finish();
  }
  async function finish() {
    const r = rec.current; if (!r) return;
    rec.current = null; setState("busy");
    try {
      const blob = await r.stop();
      const fd = new FormData(); fd.append("file", blob, "speech.wav"); fd.append("language", lang);
      const out = await api<{ transcript: string }>("/voice/transcribe", { method: "POST", body: fd });
      onTranscript(out.transcript);
    } catch (e) { onError(e instanceof ApiError ? e.message : "Voice input failed. Please type instead."); }
    finally { setState("idle"); }
  }
  return (
    <Button type="button" variant={state === "rec" ? "danger" : "outline"} size="icon" disabled={disabled || state === "busy"} onClick={toggle}
      aria-label={state === "rec" ? "Stop recording" : "Speak your message"} title={state === "rec" ? "Stop recording" : "Speak your message"} aria-pressed={state === "rec"}>
      {state === "busy" ? <Loader2 size={18} className="animate-spin" /> : state === "rec" ? <Square size={16} /> : <Mic size={18} />}
    </Button>
  );
}
