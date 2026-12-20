"""Retrieval evaluation: recall@k, MRR and abstention across similarity thresholds.
Run: python tests/eval/run_eval.py   (needs Neon + Ollama embeddings)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.db.session import SessionLocal  # noqa: E402
from app.rag.retriever import retrieve  # noqa: E402

DATA = [json.loads(l) for l in (Path(__file__).parent / "rag_eval.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
THRESHOLDS = [0.0, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60]


def evaluate(thr: float, db):
    in_kb = [d for d in DATA if d["expected"]]
    ood = [d for d in DATA if not d["expected"]]
    hit5 = rr = kept = 0
    for d in in_kb:
        res = retrieve(db, d["q"], top_k=5, min_similarity=thr)
        titles = [r.doc_title for r in res]
        pos = next((i for i, t in enumerate(titles) if d["expected"].lower() in t.lower()), None)
        if res: kept += 1
        if pos is not None:
            hit5 += 1
            rr += 1 / (pos + 1)
    abstained = sum(1 for d in ood if not retrieve(db, d["q"], top_k=5, min_similarity=thr))
    return {"thr": thr, "recall@5": hit5 / len(in_kb), "mrr": rr / len(in_kb),
            "answerable_kept": kept / len(in_kb), "ood_abstain": abstained / len(ood)}


if __name__ == "__main__":
    with SessionLocal() as db:
        print(f"{len(DATA)} questions  ({sum(1 for d in DATA if d['expected'])} in-KB, {sum(1 for d in DATA if not d['expected'])} out-of-KB)")
        print(f"{'thr':>5} {'recall@5':>9} {'MRR':>6} {'kept':>6} {'OOD abstain':>12}")
        for t in THRESHOLDS:
            r = evaluate(t, db)
            print(f"{r['thr']:5.2f} {r['recall@5']:9.2f} {r['mrr']:6.2f} {r['answerable_kept']:6.2f} {r['ood_abstain']:12.2f}")
