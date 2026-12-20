"""Post-generation grounding checks. Mostly deterministic; a pass is NOT proof of correctness."""
from __future__ import annotations

import re
from dataclasses import dataclass

NO_INFO = re.compile(r"i (do not|don'?t) have (that|this|enough)? ?information", re.I)
_STOP = set("the a an and or but if then than that this these those with from your you are was were will can could should would have has had not for into onto about over under after before when what which who how why its it's their there here they them our out off all any some more most such only also just very".split())


@dataclass
class Grounding:
    ok: bool
    reason: str = ""


def _nums(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)?", text))


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-zA-Z]{4,}", text.lower()) if w not in _STOP}


def check(answer: str, context_chunks: list[str], question: str = "") -> Grounding:
    if not answer.strip():
        return Grounding(False, "empty")
    if NO_INFO.search(answer):
        return Grounding(False, "model_abstained")
    ctx = "\n".join(context_chunks)
    cites = {int(c) for c in re.findall(r"\[(\d+)\]", answer)}
    if any(c < 1 or c > len(context_chunks) for c in cites):
        return Grounding(False, "invalid_citation")
    bare = re.sub(r"\[\d+\]", "", answer)
    bare = re.sub(r"(?m)^\s*\d+[.)]\s+", "", bare)  # list markers are not factual numbers
    stray = _nums(bare) - _nums(ctx) - _nums(question)
    if stray:
        return Grounding(False, f"ungrounded_numbers:{sorted(stray)[:3]}")
    aw = _words(bare)
    if aw:
        overlap = len(aw & (_words(ctx) | _words(question))) / len(aw)
        if overlap < 0.55:
            return Grounding(False, f"low_overlap:{overlap:.2f}")
    return Grounding(True)
