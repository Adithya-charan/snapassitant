/** Lets any page open the floating ResolveIQ assistant (optionally with a prefilled message). */
export const openAssistant = (message?: string) => window.dispatchEvent(new CustomEvent("resolveiq:open", { detail: { message } }));

/** ResolveIQ verified a fix: pages that were broken can re-check themselves instead of waiting for the student to refresh. */
export const announceFixed = () => window.dispatchEvent(new CustomEvent("resolveiq:fixed"));
export const onFixed = (fn: () => void) => { window.addEventListener("resolveiq:fixed", fn); return () => window.removeEventListener("resolveiq:fixed", fn); };
