#!/usr/bin/env python3
"""report: rank, diff against the previous run, suppress already-promoted
candidates, and emit the markdown report (stdout = pipeline output).

State lives in data/state.json (key -> sessions, last run) so candidates that
"heat up" over runs are visible. Two feedback hooks, mirror images:
data/promoted.json (keys you've already compiled) removes greens into
⚪ Suppressed; data/overrides.json (judgment keys the caller vouched for in a
review ask) lifts reds into the green list, clearly marked.
"""
import json, os, sys, datetime

try:  # Windows: piped stdout defaults to the locale code page; we emit UTF-8
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass


IN = "data/classified.json"
STATE = "data/state.json"
PROMOTED = "data/promoted.json"
OVERRIDES = "data/overrides.json"
REPORT = "data/report.md"


def load(path, default):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return default


def delta_tag(key, sessions, prev):
    if key not in prev:
        return " 🆕"
    if sessions > prev[key]:
        return f" ↑ (was {prev[key]})"
    return ""


def main():
    data = json.load(open(IN, encoding="utf-8"))
    prev = load(STATE, {})
    promoted = set(load(PROMOTED, []))
    overrides = set(load(OVERRIDES, []))

    compilable = data["compilable"]
    judgment = data["judgment"]

    # caller-vouched reds: the review ask said these ARE one repeatable
    # procedure despite the filter — lift them to green, visibly marked, and
    # keep them there on future runs (until promoted, like any green).
    lifted = [c for c in judgment if c["key"] in overrides]
    judgment = [c for c in judgment if c["key"] not in overrides]
    for c in lifted:
        c["verdict"] = "compilable"
        c["override"] = True
        c["rationale"] = ("caller override: vouched as a repeatable procedure "
                          "despite no dominant sequence — double-check its "
                          "evidence in data/judgment_digest.md during promote")
    if lifted:
        compilable = sorted(compilable + lifted,
                            key=lambda r: (-len(r["projects"]), -r["weight"],
                                           -r.get("count", 0)))
    live = [c for c in compilable if c["key"] not in promoted]
    suppressed = [c for c in compilable if c["key"] in promoted]
    # cross-project hotpaths are the portable, valuable ones; single-project
    # patterns are real but lower-priority for a cross-project miner.
    cross = [c for c in live if len(c["projects"]) >= 2]
    local = [c for c in live if len(c["projects"]) < 2]

    def name(c):
        return c.get("label", c["key"])

    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    L = []
    L.append(f"# hotpath-miner report — {now}\n")
    L.append(f"{len(cross)} cross-project · {len(local)} project-local · "
             f"{len(judgment)} frequent-but-judgment · "
             f"{len(suppressed)} suppressed (already promoted)\n")

    L.append("## 🟢 Compilable hotpaths — promote to a zymi pipeline")
    L.append("_cross-project, ranked by breadth then recurrence_\n")
    if not cross:
        L.append("_none above threshold_\n")
    for c in cross[:15]:
        tag = delta_tag(c["key"], c["sessions"], prev)
        if c.get("override"):
            tag += " ⚠️ caller-vouched"
        breadth = f"{len(c['projects'])} proj / {c['sessions']} sess"
        L.append(f"- **`{name(c)}`** — {breadth}{tag}")
        L.append(f"  - projects: {', '.join(c['projects'])}")
        if c.get("backing_pattern"):
            L.append(f"  - backing sequence: `{c['backing_pattern']}`")
        if c.get("examples"):
            L.append(f"  - e.g. {c['examples'][0]}")
        L.append(f"  - _{c['rationale']}_")

    if local:
        L.append(f"\n### project-local hotpaths ({len(local)}) — lower priority")
        for c in local[:8]:
            tag = delta_tag(c["key"], c["sessions"], prev)
            if c.get("override"):
                tag += " ⚠️ caller-vouched"
            L.append(f"- `{name(c)}` — {c['projects'][0]} / {c['sessions']} sess{tag}")
        if len(local) > 8:
            L.append(f"- _…+{len(local) - 8} more_")

    L.append("\n## 🔴 Frequent but judgment — keep interpreted (do NOT compile)")
    L.append("_proof the determinism filter works: hot, but no stable command sequence_\n")
    if not judgment:
        L.append("_none_\n")
    for c in judgment[:12]:
        breadth = f"{len(c['projects'])} proj / {c['sessions']} sess"
        L.append(f"- **{c['key']}** — {breadth}")
        if c.get("examples"):
            L.append(f"  - e.g. {c['examples'][0]}")
        L.append(f"  - _{c['rationale']}_")
    if judgment and os.path.exists("data/judgment_digest.md"):
        L.append("\n_think one of these IS a repeatable procedure? evidence per "
                 "candidate: `data/judgment_digest.md` · vouch for it via "
                 "`zymi run hotpath_miner_assisted`_")

    if suppressed:
        L.append("\n## ⚪ Suppressed (already promoted)")
        for c in suppressed:
            L.append(f"- `{c['key']}`")

    # lexicon blind spots (written by the gaps step): the intent section above
    # only sees themes the lexicon has words for — say what it missed.
    gaps_head = ""
    try:
        gaps_head = open("data/lexicon_gaps.md", encoding="utf-8").readline().strip()
    except Exception:
        pass
    if gaps_head:
        L.append("\n## 🕳 Lexicon blind spots")
        L.append(f"_{gaps_head}_")
        L.append("- details: `data/lexicon_gaps.md` · name new buckets via "
                 "`zymi run hotpath_miner_assisted` or edit `data/intents.json`")

    report = "\n".join(L) + "\n"
    with open(REPORT, "w", encoding="utf-8") as fh:
        fh.write(report)

    # rotate state for next run's diff
    new_state = {c["key"]: c["sessions"] for c in compilable + judgment}
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump(new_state, fh)

    print(report)


if __name__ == "__main__":
    main()
