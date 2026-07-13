"""apply_overrides: fold the review-ask answer into data/overrides.json.

The caller looked at the judgment digest and named the red candidates that
really ARE one repeatable procedure. Their keys go to data/overrides.json;
report.py moves them to the green list (clearly marked) on this and every
future run — the mirror of promoted.json, which removes greens.

Lenient on purpose — the answerer may be a non-developer at a terminal:
accepts a JSON array, comma/newline-separated names, backticks and quotes.
Only names that actually exist on the current judgment list are applied, so
a typo (or a prompt-injected instruction) can't invent a candidate.
"""
import json
import os

from zymi import tool

OVERRIDES = "data/overrides.json"
CLASSIFIED = "data/classified.json"


@tool
def apply_overrides(answer: str) -> str:
    """Mark judgment candidates named in a review answer as compilable."""
    a = (answer or "").strip()
    if not a or a.lower() in ("none", "no", "нет") or a.startswith("[ask failed]"):
        return "no overrides (no usable answer)"

    names = []
    if a.lstrip().startswith("["):
        try:
            parsed = json.loads(a[a.find("["):a.rfind("]") + 1])
            names = [x for x in parsed if isinstance(x, str)]
        except Exception:
            pass
    if not names:
        names = [p.strip().strip("`'\"*") for chunk in a.splitlines()
                 for p in chunk.split(",")]
    names = [n for n in names if n and n.lower() != "none"]
    if not names:
        return "no overrides (empty answer)"

    try:
        judgment_keys = {c["key"] for c in json.load(open(CLASSIFIED, encoding="utf-8"))["judgment"]}
    except Exception:
        return "no overrides (data/classified.json missing — run classify first)"
    valid = [n for n in names if n in judgment_keys]
    unknown = [n for n in names if n not in judgment_keys]

    if valid:
        try:
            cur = set(json.load(open(OVERRIDES, encoding="utf-8")))
        except Exception:
            cur = set()
        cur.update(valid)
        os.makedirs("data", exist_ok=True)
        with open(OVERRIDES, "w", encoding="utf-8") as fh:
            json.dump(sorted(cur), fh, ensure_ascii=False, indent=2)

    parts = []
    if valid:
        parts.append(f"promoted to green: {', '.join(valid)} -> {OVERRIDES}")
    if unknown:
        parts.append(f"ignored (not on the judgment list): {', '.join(unknown)}")
    return "; ".join(parts) if parts else "no overrides"
