import { Mic, MicOff, PhoneOff, Video, VideoOff } from "lucide-react";
import { Room, RoomEvent, Track, type RemoteTrack } from "livekit-client";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge, ErrorNote } from "@/components/ui/primitives";
import { api, ApiError } from "@/lib/api";
import { post } from "@/lib/types";

type Phase = "connecting" | "waiting" | "live" | "ended" | "error";

/** Real LiveKit connection: a student and a human agent in the same room. No simulated media. */
export function CallRoom({ callId, role, peerName, onEnded }: { callId: string; role: "student" | "agent"; peerName: string; onEnded: () => void }) {
  const [phase, setPhase] = useState<Phase>("connecting");
  const [err, setErr] = useState<string | null>(null);
  const [mic, setMic] = useState(true);
  const [cam, setCam] = useState(false);
  const room = useRef<Room | null>(null);
  const remoteVideo = useRef<HTMLDivElement>(null);
  const localVideo = useRef<HTMLVideoElement>(null);
  const audioHost = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;
    const r = new Room({ adaptiveStream: true });
    room.current = r;
    const attach = (t: RemoteTrack) => {
      const el = t.attach();
      if (t.kind === Track.Kind.Video) { el.className = "w-full h-full object-cover rounded-xl"; remoteVideo.current?.replaceChildren(el); }
      else audioHost.current?.appendChild(el);
    };
    r.on(RoomEvent.TrackSubscribed, attach)
      .on(RoomEvent.TrackUnsubscribed, t => t.detach().forEach(e => e.remove()))
      .on(RoomEvent.ParticipantConnected, () => { if (!cancelled) setPhase("live"); })
      .on(RoomEvent.ParticipantDisconnected, () => { if (!cancelled) setPhase("ended"); })
      .on(RoomEvent.Disconnected, () => { if (!cancelled) setPhase(p => (p === "error" ? p : "ended")); });
    (async () => {
      try {
        const t = await api<{ token: string; url: string; video: boolean }>(`/calls/${callId}/token`);
        await r.connect(t.url, t.token);
        if (cancelled) { r.disconnect(); return; }
        setPhase(r.remoteParticipants.size ? "live" : "waiting");
        r.remoteParticipants.forEach(p => p.trackPublications.forEach(pub => pub.track && attach(pub.track as RemoteTrack)));
        try { await r.localParticipant.setMicrophoneEnabled(true); }
        catch { setMic(false); setErr("Microphone is blocked. You can hear the other person, but they can't hear you. Allow the mic in your browser's address bar."); }
        if (t.video) { try { await r.localParticipant.setCameraEnabled(true); setCam(true); } catch { /* camera optional */ } }
      } catch (e) { if (!cancelled) { setPhase("error"); setErr(e instanceof ApiError ? e.message : "Could not join the call."); } }
    })();
    return () => { cancelled = true; r.disconnect(); };
  }, [callId]);

  useEffect(() => {  // local preview
    const pub = room.current?.localParticipant.getTrackPublication(Track.Source.Camera);
    if (cam && pub?.videoTrack && localVideo.current) pub.videoTrack.attach(localVideo.current);
  }, [cam, phase]);

  const toggleMic = async () => { try { await room.current?.localParticipant.setMicrophoneEnabled(!mic); setMic(!mic); } catch { setErr("Couldn't change microphone state."); } };
  const toggleCam = async () => { try { await room.current?.localParticipant.setCameraEnabled(!cam); setCam(!cam); } catch { setErr("Camera unavailable."); } };
  const end = async () => { room.current?.disconnect(); await api(`/calls/${callId}/end`, post()).catch(() => undefined); onEnded(); };

  const label = { connecting: "Connecting…", waiting: `Waiting for ${peerName} to join…`, live: `Connected with ${peerName}`, ended: "Call ended", error: "Couldn't connect" }[phase];
  return (
    <div className="rounded-card bg-surface border border-outline overflow-hidden shadow-card" aria-label="Call">
      <div className="relative aspect-video bg-surface-low grid place-items-center">
        <div ref={remoteVideo} className="absolute inset-0" />
        {phase !== "live" || !remoteVideo.current?.hasChildNodes() ? (
          <div className="relative text-center p-6">
            <div className="mx-auto mb-3 grid h-20 w-20 place-items-center rounded-full bg-secondary text-3xl font-extrabold">{peerName.slice(0, 1)}</div>
            <div className="font-bold text-lg">{peerName}</div>
            <div className="text-on-surface-variant text-sm">{label}</div>
          </div>
        ) : null}
        <div ref={audioHost} className="hidden" />
        {cam && <video ref={localVideo} muted playsInline className="absolute bottom-3 right-3 h-24 w-36 rounded-sm object-cover border border-outline-strong" />}
        <div className="absolute top-3 left-3"><Badge tone={phase === "live" ? "success" : phase === "error" ? "danger" : "warning"}>{phase === "live" ? "Live · real person" : label}</Badge></div>
      </div>
      {err && <div className="p-3"><ErrorNote>{err}</ErrorNote></div>}
      <div className="flex items-center justify-center gap-3 p-4">
        <Button variant="outline" size="icon" onClick={toggleMic} aria-label={mic ? "Mute microphone" : "Unmute microphone"} disabled={phase === "error" || phase === "ended"}>{mic ? <Mic size={18} /> : <MicOff size={18} />}</Button>
        <Button variant="outline" size="icon" onClick={toggleCam} aria-label={cam ? "Turn camera off" : "Turn camera on"} disabled={phase === "error" || phase === "ended"}>{cam ? <Video size={18} /> : <VideoOff size={18} />}</Button>
        <Button variant="danger" onClick={end}><PhoneOff size={18} /> {phase === "ended" || phase === "error" ? "Close" : "End call"}</Button>
      </div>
    </div>
  );
}
