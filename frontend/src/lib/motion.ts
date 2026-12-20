import { useReducedMotion } from "framer-motion";

export const ease = [0.22, 1, 0.36, 1] as const;

/** Enter animation <= 300ms; disabled when the user prefers reduced motion. */
export function useEnter() {
  const reduce = useReducedMotion();
  return reduce
    ? { initial: false as const }
    : { initial: { opacity: 0, y: 8 }, animate: { opacity: 1, y: 0 }, transition: { duration: 0.2, ease } };
}
