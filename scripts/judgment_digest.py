#!/usr/bin/env python3
"""judgment_digest: evidence sheet for the 🔴 list.

For every candidate the filter sent to "judgment" (frequent, but no dominant
command sequence), lay out WHY in plain language: how close the best backing
sequence came to the 60% bar, and which commands its sessions actually share.
Deterministic — it decides nothing, it just makes the red verdicts auditable
so the caller (you, or whoever answers the review ask step) can spot the rare
false negative: a real procedure whose sequence signal fell just short.

stdout = the digest (becomes the review ask prompt body); also written to
data/judgment_digest.md.
"""
import json, os, sys, collections

try:  # Windows: piped stdout defaults to the locale code page; we emit UTF-8
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass


CLASSIFIED = "data/classified.json"
CANDIDATES = "data/candidates.json"
RECORDS = "data/records.json"
OVERRIDES = "data/overrides.json"
OUT_MD = "data/judgment_digest.md"
TOP_VERBS = 5


def main():
    judgment = json.load(open(CLASSIFIED, encoding="utf-8"))["judgment"]
    seq = json.load(open(CANDIDATES, encoding="utf-8"))["sequence_candidates"]
    verbs_by_session = {}
    for s in json.load(open(RECORDS, encoding="utf-8"))["sessions"]:
        verbs_by_session[f"{s['project']}:{s['session']}"] = s["verbs"]
    # already-vouched keys stay in the digest — their evidence is what you
    # double-check during promote — but are marked so nobody re-reviews a
    # candidate that is already on the green list
    try:
        vouched = set(json.load(open(OVERRIDES, encoding="utf-8")))
    except Exception:
        vouched = set()
    pending = [c for c in judgment if c["key"] not in vouched]

    head = (f"judgment-digest: {len(pending)} frequent asks with no dominant "
            "command sequence")
    if len(pending) < len(judgment):
        head += (f" (+{len(judgment) - len(pending)} already caller-vouched, "
                 "kept below for their evidence)")
    L = [head]
    if not pending:
        L.append("")
        L.append("Nothing to review — every red candidate is either absent "
                 "or already vouched.")
    if judgment:
        L.append("")
        L.append("For each: the closest command sequence and how much of the "
                 "sessions it covers (the compile bar is 60%), plus the "
                 "commands the sessions share. A real procedure hides here "
                 "only if most sessions run the same commands.")
        L.append("")
        for c in pending + [c for c in judgment if c["key"] in vouched]:
            skeys = set(c["session_keys"])
            best, backing = 0, None
            for s in seq:
                shared = len(skeys & set(s["session_keys"]))
                if shared > best:
                    best, backing = shared, s
            shared_verbs = collections.Counter()
            for k in skeys:
                shared_verbs.update(set(verbs_by_session.get(k, [])))
            top = [f"`{v}` ({n}/{len(skeys)})" for v, n in
                   shared_verbs.most_common(TOP_VERBS)]
            mark = " — ✅ already caller-vouched (green)" if c["key"] in vouched else ""
            L.append(f"- **{c['key']}** — {c['sessions']} sess / "
                     f"{len(c['projects'])} proj{mark}")
            if backing:
                L.append(f"  - closest sequence: `{' -> '.join(backing['pattern'])}` "
                         f"covers {best}/{len(skeys)} sessions "
                         f"({best / max(len(skeys), 1):.0%} — bar is 60%)")
            else:
                L.append("  - closest sequence: none at all")
            if top:
                L.append(f"  - commands seen across its sessions: {', '.join(top)}")
            else:
                L.append("  - commands seen across its sessions: none recorded")
            if c.get("examples"):
                L.append(f"  - e.g. {c['examples'][0][:100]}")
    digest = "\n".join(L) + "\n"

    os.makedirs("data", exist_ok=True)
    with open(OUT_MD, "w", encoding="utf-8") as fh:
        fh.write(digest)
    print(f"judgment_digest: {len(pending)} pending / "
          f"{len(judgment) - len(pending)} vouched -> {OUT_MD}",
          file=sys.stderr)
    print(digest)


if __name__ == "__main__":
    main()
