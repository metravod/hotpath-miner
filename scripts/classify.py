#!/usr/bin/env python3
"""classify: the determinism filter — the heart of the miner.

A candidate is COMPILABLE only if the recurring work has a stable, observable
command sequence. Frequency alone is not enough:

  * sequence candidates  -> compilable by construction (they ARE a command seq)
  * intent candidates    -> compilable ONLY if their sessions also share a
                            stable command n-gram; otherwise it's judgement
                            (e.g. "analyse this repo" — frequent, never the
                            same actions twice) and stays interpreted (LLM).

No LLM here either: it's a set-overlap test. Writes data/classified.json.
"""
import json, math, os, sys, collections

IN = "data/candidates.json"
OUT = "data/classified.json"
# An intent counts as compilable only if a single command sequence DOMINATES
# its sessions — touching a couple of them via a generic verb is not enough.
COVERAGE_MIN = 0.6   # backing must cover >= 60% of the intent's sessions
OVERLAP_MIN = 2      # and at least this many sessions in absolute terms
# Verb-set clustering greed. 0.5 merges the deploy fragments
# {npm run,tar,ssh,curl} but keeps a bare `ssh` (J=0.25) standalone. Lower it
# and unrelated combos start fusing; raise it and orderings of the same
# hotpath stay split.
JACCARD_SEQ = float(os.environ.get("HPM_JACCARD_SEQ", "0.5"))


def project_weight(session_keys):
    """Same diminishing-returns support as score.py, recomputed here because
    clustering unions session sets: sum over projects of sqrt(sessions)."""
    per = collections.Counter(k.split(":", 1)[0] for k in session_keys)
    return round(sum(math.sqrt(n) for n in per.values()), 2)


def main():
    data = json.load(open(IN, encoding="utf-8"))
    seq = data["sequence_candidates"]
    intent = data["intent_candidates"]

    rows = []

    # Collapse the n-gram explosion: a real hotpath is a *combo of verbs*, not
    # one exact ordering. Cluster sequence candidates by verb-SET Jaccard (the
    # order drifts run to run, the set is the identity) — a bare `ssh` stays
    # standalone as a cross-project signal in its own right.
    def jacc(a, b):
        return len(a & b) / max(len(a | b), 1)

    clusters = []
    for c in sorted(seq, key=lambda x: (-len(set(x["pattern"])), -x["sessions"])):
        vs = set(c["pattern"])
        for cl in clusters:
            if jacc(vs, cl["vset"]) >= JACCARD_SEQ:
                cl["vset"] |= vs
                cl["variants"] += 1
                cl["sessions"] = max(cl["sessions"], c["sessions"])
                cl["projects"] |= set(c["projects"])
                cl["count"] += c["count"]
                cl["skeys"] |= set(c["session_keys"])
                if c["count"] > cl["rep"]["count"]:   # label = most frequent ordering
                    cl["rep"] = c
                break
        else:
            clusters.append({"rep": c, "vset": set(vs), "variants": 1,
                             "sessions": c["sessions"], "projects": set(c["projects"]),
                             "count": c["count"], "skeys": set(c["session_keys"])})

    for cl in clusters:
        extra = f" (+{cl['variants'] - 1} variant orderings)" if cl["variants"] > 1 else ""
        rows.append({
            "kind": "sequence",
            "key": "{" + " + ".join(sorted(cl["vset"])) + "}",   # stable identity
            "label": " -> ".join(cl["rep"]["pattern"]),           # one ordering, for display
            "verdict": "compilable",
            "sessions": cl["sessions"],                            # breadth of the whole combo
            "weight": project_weight(cl["skeys"]),
            "projects": sorted(cl["projects"]),
            "count": cl["count"],
            "session_keys": sorted(cl["skeys"]),
            "rationale": f"recurring command combo across sessions{extra}",
        })

    # deep co-occurrence candidates: concrete infra actions found inside
    # command bodies (server bootstrap, panel ops) — compilable by nature.
    for c in data.get("cooccurrence_candidates", []):
        rows.append({
            "kind": "cooccurrence",
            "key": "deep{" + " + ".join(c["tags"]) + "}",
            "label": "🔧 " + " + ".join(c["tags"]),
            "verdict": "compilable",
            "sessions": c["sessions"],
            "weight": project_weight(c["session_keys"]),
            "projects": c["projects"],
            "count": c["sessions"],
            "session_keys": c["session_keys"],
            "rationale": "infra actions co-occurring inside command bodies (heredoc-deep)",
        })

    # intent candidates: green iff backed by a shared command sequence
    for c in intent:
        ikeys = set(c["session_keys"])
        backing = None
        best = 0
        for s in seq:
            shared = len(ikeys & set(s["session_keys"]))
            if shared > best:
                best, backing = shared, s
        coverage = best / max(len(ikeys), 1)
        if backing and best >= OVERLAP_MIN and coverage >= COVERAGE_MIN:
            rows.append({
                "kind": "intent+seq",
                "key": c["label"],
                "verdict": "compilable",
                "sessions": c["sessions"],
                "weight": project_weight(c["session_keys"]),
                "projects": c["projects"],
                "count": best,
                "examples": c["examples"],
                "session_keys": c["session_keys"],
                "backing_pattern": " -> ".join(backing["pattern"]),
                "rationale": f"intent backed by stable sequence "
                             f"`{' -> '.join(backing['pattern'])}` covering "
                             f"{best}/{len(ikeys)} ({coverage:.0%}) of its sessions",
            })
        else:
            rows.append({
                "kind": "intent",
                "key": c["label"],
                "verdict": "judgment",
                "sessions": c["sessions"],
                "weight": project_weight(c["session_keys"]),
                "projects": c["projects"],
                "count": c["sessions"],
                "examples": c["examples"],
                "session_keys": c["session_keys"],
                "rationale": "frequent ask, no stable command sequence — keep interpreted (LLM)",
            })

    # rank by breadth first, then project-weighted support (sqrt per project),
    # so one hyperactive project cannot outrank a genuine cross-project hotpath
    compilable = sorted([r for r in rows if r["verdict"] == "compilable"],
                        key=lambda r: (-len(r["projects"]), -r["weight"], -r["count"]))
    judgment = sorted([r for r in rows if r["verdict"] == "judgment"],
                      key=lambda r: (-len(r["projects"]), -r["weight"]))

    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump({"compilable": compilable, "judgment": judgment}, fh)
    print(f"classify: {len(compilable)} compilable / {len(judgment)} judgment -> {OUT}",
          file=sys.stderr)
    print(OUT)


if __name__ == "__main__":
    main()
