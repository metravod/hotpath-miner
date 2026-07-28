#!/usr/bin/env python3
"""lexicon_gaps: surface the recurring themes the lexicon cannot name.

Themes are found by clustering the prompts themselves (intent_cluster.py —
any language, no vocabulary needed), so nothing is invisible anymore; what
remains is that clusters no lexicon bucket matches carry a provisional
~label instead of a name. This step digests those unnamed clusters: their
session spread, example prompts, and naming-hint words (cluster-enriched
vocabulary — filler is dense everywhere, so it never clears the enrichment
bar). Naming is judgment, so it is delegated — either to you (edit
data/intents.json by hand) or to whoever answers the ask step in the
hotpath_miner_assisted pipeline; the hints are ready-made bucket substrings.

stdout = the digest (becomes the ask-step prompt body); also written to
data/lexicon_gaps.md so report.py and the skill can point at it later.
"""
import json, os, sys

try:  # Windows: piped stdout defaults to the locale code page; we emit UTF-8
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass


from intent_cluster import cluster_prompts
from intent_lexicon import load as load_lexicon

IN = "data/records.json"
OUT_MD = "data/lexicon_gaps.md"
# Deliberately NOT HPM_MIN_SESSIONS: that one gates command sequences over
# every session (rule-of-three), this one gates unnamed THEMES offered for
# naming. A theme worth a bucket should recur a little more than a sequence
# needs to — naming is caller attention, and attention is the scarce input.
MIN_SESSIONS = int(os.environ.get("HPM_GAPS_MIN_SESSIONS", "3"))
TOP = 10


def main():
    data = json.load(open(IN, encoding="utf-8"))
    lex, src = load_lexicon()

    clusters = cluster_prompts(data["sessions"], lex)
    named = [c for c in clusters if c["named"]]
    unnamed = [c for c in clusters if not c["named"]
               and len(c["sessions"]) >= MIN_SESSIONS]
    unnamed = unnamed[:TOP]

    src_label = src or "built-in defaults"
    L = [f"lexicon-gaps: {len(unnamed)} recurring themes no bucket can name "
         f"({len(named)} named; lexicon: {src_label})"]
    if not unnamed:
        L.append("")
        L.append("Every theme that recurs across enough sessions "
                 f"(threshold: {MIN_SESSIONS}) already has a lexicon name.")
    else:
        L.append("")
        L.append("Each theme below recurs but has no name yet — the hint "
                 "words are ready-made substrings for new "
                 "{label: [substrings]} buckets:")
        L.append("")
        for c in unnamed:
            spread = f"{len(c['sessions'])} sess / {len(c['projects'])} proj"
            hints = ", ".join(f"`{h}`" for h in c["hints"]) or "_none_"
            L.append(f"- **{c['label']}** — {spread} — hints: {hints}")
            for ex in c["examples"][:2]:
                L.append(f"  - e.g. {ex[:120]}")
    digest = "\n".join(L) + "\n"

    os.makedirs("data", exist_ok=True)
    with open(OUT_MD, "w", encoding="utf-8") as fh:
        fh.write(digest)
    print(f"lexicon_gaps: {len(unnamed)} unnamed / {len(named)} named themes "
          f"-> {OUT_MD}", file=sys.stderr)
    print(digest)


if __name__ == "__main__":
    main()
