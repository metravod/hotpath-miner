"""merge_intents: fold the assisted-run answer into the personal lexicon.

A zymi Python tool (auto-discovered from tools/*.py) rather than a shell
command_template on purpose: the answer is free-form caller text and goes
through as a plain function argument — no shell quoting surface.

The merged file always contains the FULL resolved lexicon (defaults/personal
+ new buckets), because score.py treats data/intents.json as a replacement
for the defaults, not an overlay. Refusals ("none"), failed asks and
unparseable answers all no-op: the assisted pipeline degrades to the plain
deterministic run.
"""
import json
import os
import re
import sys

from zymi import tool


@tool
def merge_intents(answer: str) -> str:
    """Merge {label: [substrings]} buckets from an assisted-run answer into
    the intent lexicon file."""
    a = (answer or "").strip()
    if not a or a.lower() in ("none", "no", "нет") or a.startswith("[ask failed]"):
        return "lexicon unchanged (no usable answer)"
    start, end = a.find("{"), a.rfind("}")
    if 0 <= start < end:
        try:
            new = json.loads(a[start:end + 1])
        except Exception as e:
            return f"lexicon unchanged (bad JSON in answer: {e})"
        if not isinstance(new, dict):
            return "lexicon unchanged (answer JSON is not an object)"
    else:
        # no JSON — accept the plain-text form a human types at the terminal:
        # one bucket per line, "label: word, word". Deliberately strict:
        # without this, any colon-bearing prose ("Sure: adding spark",
        # an engine error message) would silently become a lexicon bucket.
        # A label is a single token; a substring is what a user actually
        # types in a prompt — one or two words, like the gap digest mines.
        label_re = re.compile(r"[a-zа-яё0-9][a-zа-яё0-9_.-]*", re.IGNORECASE)
        new = {}
        for line in a.splitlines():
            label, sep, rest = line.partition(":")
            label = label.strip().strip("`'\"*-")
            if not sep or not label_re.fullmatch(label):
                continue
            subs = [w.strip() for w in rest.split(",")]
            subs = [w for w in subs if w and len(w.split()) <= 2]
            if not subs:
                continue
            new[label] = subs
        if not new:
            return f"lexicon unchanged (could not parse answer: {a[:80]!r})"

    sys.path.insert(0, "scripts")
    from intent_lexicon import load as load_lexicon, lexicon_path

    lex, _src = load_lexicon()
    added = []
    for label, subs in new.items():
        if not isinstance(label, str) or not isinstance(subs, list):
            continue
        # substrings under 3 chars match half of every prompt — drop them
        subs = [s.strip().lower() for s in subs
                if isinstance(s, str) and len(s.strip()) >= 3]
        cur = lex.setdefault(label, [])
        fresh = [s for s in subs if s not in cur]
        cur.extend(fresh)
        if fresh:
            added.append(f"{label} (+{len(fresh)})")
    if not added:
        return "lexicon unchanged (answer had no new substrings)"

    path = lexicon_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(lex, fh, ensure_ascii=False, indent=2)
    return f"merged into {path}: {', '.join(added)}"
