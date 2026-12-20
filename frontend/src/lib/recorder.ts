/** Records the mic and returns 16 kHz mono 16-bit WAV (accepted by Sarvam STT; avoids browser codec differences). */
export interface Recording { stop: () => Promise<Blob>; cancel: () => void }

export async function startRecording(maxSeconds = 25, onAutoStop?: () => void): Promise<Recording> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
  const ctx = new AudioContext();
  const src = ctx.createMediaStreamSource(stream);
  const proc = ctx.createScriptProcessor(4096, 1, 1);
  const chunks: Float32Array[] = [];
  proc.onaudioprocess = e => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
  src.connect(proc); proc.connect(ctx.destination);
  const timer = window.setTimeout(() => onAutoStop?.(), maxSeconds * 1000);
  const release = () => { window.clearTimeout(timer); proc.disconnect(); src.disconnect(); stream.getTracks().forEach(t => t.stop()); void ctx.close(); };
  return {
    cancel: release,
    stop: async () => { const rate = ctx.sampleRate; release(); return encodeWav(chunks, rate, 16000); },
  };
}

function encodeWav(chunks: Float32Array[], inRate: number, outRate: number): Blob {
  const len = chunks.reduce((n, c) => n + c.length, 0);
  const flat = new Float32Array(len); let o = 0;
  for (const c of chunks) { flat.set(c, o); o += c.length; }
  const ratio = inRate / outRate, n = Math.floor(len / ratio);
  const pcm = new Int16Array(n);
  for (let i = 0; i < n; i++) {   // box-filter downsample
    const a = Math.floor(i * ratio), b = Math.min(len, Math.floor((i + 1) * ratio));
    let sum = 0; for (let j = a; j < b; j++) sum += flat[j];
    const v = Math.max(-1, Math.min(1, sum / Math.max(1, b - a)));
    pcm[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
  }
  const buf = new ArrayBuffer(44 + pcm.length * 2), dv = new DataView(buf);
  const w = (p: number, s: string) => { for (let i = 0; i < s.length; i++) dv.setUint8(p + i, s.charCodeAt(i)); };
  w(0, "RIFF"); dv.setUint32(4, 36 + pcm.length * 2, true); w(8, "WAVE"); w(12, "fmt "); dv.setUint32(16, 16, true);
  dv.setUint16(20, 1, true); dv.setUint16(22, 1, true); dv.setUint32(24, outRate, true); dv.setUint32(28, outRate * 2, true);
  dv.setUint16(32, 2, true); dv.setUint16(34, 16, true); w(36, "data"); dv.setUint32(40, pcm.length * 2, true);
  new Int16Array(buf, 44).set(pcm);
  return new Blob([buf], { type: "audio/wav" });
}

export function micErrorMessage(e: unknown): string {
  const n = (e as { name?: string })?.name;
  if (n === "NotAllowedError" || n === "SecurityError") return "Microphone access is blocked. Allow it in your browser's address bar, or type instead.";
  if (n === "NotFoundError") return "No microphone found. You can still type your message.";
  return "Couldn't start recording. You can type your message instead.";
}
