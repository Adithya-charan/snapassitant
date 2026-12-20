/** What gets spoken aloud: plain text (no markdown marks), at most `max` characters, cut at a sentence end where possible. */
export function spokenText(text: string, max = 900): string {
  const plain = text
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/(\*\*|__|`)/g, "")
    .replace(/^\s*#{1,6}\s+/gm, "")
    .replace(/^\s*[-*•]\s+/gm, "")
    .replace(/\s+/g, " ")
    .trim();
  if (plain.length <= max) return plain;
  const cut = plain.slice(0, max);
  const end = Math.max(cut.lastIndexOf(". "), cut.lastIndexOf("? "), cut.lastIndexOf("! "), cut.lastIndexOf("। "));
  return (end > max * 0.5 ? cut.slice(0, end + 1) : cut).trim();
}

/** Resolves true as soon as a <video> shows a decoded frame, false after `ms`. A connected room is not proof the avatar is on screen. */
export function firstFrame(el: HTMLVideoElement, ms: number): Promise<boolean> {
  return new Promise(resolve => {
    const t0 = performance.now();
    const tick = () => {
      if (el.videoWidth > 0 && el.readyState >= 2) return resolve(true);
      if (performance.now() - t0 > ms) return resolve(false);
      setTimeout(tick, 150);
    };
    tick();
  });
}
