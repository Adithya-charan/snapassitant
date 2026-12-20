"""Structure-aware chunking: split on headings, then size-limit with paragraph overlap."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_TOKENS = 450
OVERLAP_PARAS = 1
_STEP = re.compile(r"\s*\{#([A-Za-z0-9_-]+)\}\s*$")
_FM = re.compile(r"\A---\n(.*?)\n---\n", re.S)


@dataclass
class Chunk:
    ordinal: int
    heading_path: str
    text: str
    step_id: str | None
    token_count: int


@dataclass
class ParsedDoc:
    meta: dict = field(default_factory=dict)
    body: str = ""


def est_tokens(text: str) -> int:
    return int(len(text.split()) * 1.3) + 1


def split_frontmatter(text: str) -> ParsedDoc:
    m = _FM.match(text)
    if not m:
        return ParsedDoc({}, text)
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return ParsedDoc(meta, text[m.end():])


def chunk_markdown(body: str, doc_title: str = "") -> list[Chunk]:
    sections: list[tuple[list[str], str | None, list[str]]] = []  # (path, step_id, lines)
    stack: list[tuple[int, str]] = []
    cur_lines: list[str] = []
    cur_path: list[str] = [doc_title] if doc_title else []
    cur_step: str | None = None

    def flush():
        if any(l.strip() for l in cur_lines):
            sections.append((list(cur_path), cur_step, list(cur_lines)))

    for line in body.splitlines():
        h = re.match(r"^(#{1,4})\s+(.*)$", line)
        if h:
            flush()
            cur_lines = []
            level, title = len(h.group(1)), h.group(2).strip()
            step = _STEP.search(title)
            cur_step = step.group(1) if step else None
            title = _STEP.sub("", title).strip()
            stack = [(l, t) for l, t in stack if l < level] + [(level, title)]
            cur_path = ([doc_title] if doc_title else []) + [t for _, t in stack]
        else:
            cur_lines.append(line)
    flush()

    chunks: list[Chunk] = []
    for path, step, lines in sections:
        heading = " > ".join(p for p in path if p)
        paras = [p.strip() for p in "\n".join(lines).split("\n\n") if p.strip()]
        paras = [p for p in paras if not p.startswith("> SAMPLE")]  # banner is not content
        if not paras:
            continue
        group: list[str] = []
        for para in paras:
            if group and est_tokens("\n\n".join(group + [para])) > MAX_TOKENS:
                chunks.append(_mk(len(chunks), heading, step, group))
                group = group[-OVERLAP_PARAS:] if OVERLAP_PARAS else []
            group.append(para)
        if group:
            chunks.append(_mk(len(chunks), heading, step, group))
    return chunks


def _mk(i: int, heading: str, step: str | None, paras: list[str]) -> Chunk:
    text = "\n\n".join(paras)
    return Chunk(i, heading, text, step, est_tokens(text))
