---
name: hotpath-miner
description: >
  Find the user's Claude Code hotpaths — recurring procedures they and the agent
  keep re-deriving from scratch — and compile the converged ones into
  deterministic zymi pipelines. Use when the user asks to "find my hotpaths",
  "mine my sessions", "what do I keep doing over and over", "что я делаю по
  кругу", asks for a hotpath report, or wants to turn a recurring workflow into
  a reusable pipeline ("promote X", "compile this"). Detection is a local,
  deterministic miner over ~/.claude/projects — no LLM call, no API key,
  nothing leaves the machine.
metadata:
  version: "0.2-alpha"
---

# hotpath-miner

You drive a two-phase loop: **mine** (deterministic — a zymi pipeline counts
what recurs in the user's own session transcripts) and **promote** (judgment —
you distil a converged procedure into a pipeline, using the bundled rubric).

`SKILL_DIR` below means the directory this SKILL.md lives in. Run everything
from there: the miner writes its output to `SKILL_DIR/data/` (gitignored,
private — the report quotes the user's own prompts; never paste it anywhere
public).

## 1. Preflight — the engine

The miner runs on [zymi](https://github.com/metravod/zymi-core) (>= 0.9):

```bash
zymi --version
```

If missing, install it (tell the user what you're doing and why — many users
of this skill are not developers):

```bash
uv tool install zymi-core     # preferred; puts `zymi` on PATH
# no uv? → pip install zymi-core   (or install uv first)
```

No API key is needed — the miner has no LLM step.

## 2. Mine

```bash
cd SKILL_DIR && zymi run hotpath_miner
```

Then read `data/report.md` and explain it in the user's language, briefly:

- 🟢 **Compilable** — recurring work *with a stable command sequence*. These
  are worth freezing into a pipeline. Call out `🆕` (new since last run) and
  `↑` (heating up).
- 🔴 **Judgment** — frequent asks with *no* stable sequence (research, writing).
  Correctly left to a live model; do NOT offer to compile these.
- ⚪ **Suppressed** — already promoted, hidden from the green list.

Recommend at most 1–2 candidates actually worth promoting (breadth across
projects beats raw session count). Don't oversell fragments like
`git status -> git add` — a good candidate is a *procedure*, not a tic.

Tuning, if the user's history is small or the report is noisy:

- `HPM_MIN_SESSIONS=3 zymi run hotpath_miner` — stricter rule-of-three
  (default 2; raise for busy histories, keep 2 for small ones).
- `HPM_JACCARD_SEQ` (default 0.5) / `HPM_JACCARD_DEEP` (default 0.4) —
  clustering greed for verb-sets / deep infra tags; raise if unrelated work
  is fusing into one candidate, lower if one hotpath splits into several.
- The prompt-theme buckets are substring lexicons: generic defaults live in
  `scripts/intent_lexicon.py`; a personal `{label: [substrings]}` dict in
  `data/intents.json` replaces them.

### Naming the lexicon's blind spots (you are the brains here)

The report's **🕳 Lexicon blind spots** footer says how many sessions matched
no theme bucket. If that number is large (or the intent section looks empty /
wrong), read `data/lexicon_gaps.md` — recurring words from the uncovered
sessions. Draft new buckets **from the user's own vocabulary**, confirm the
labels with the user, then feed your answer to the assisted pipeline, which
merges it into `data/intents.json` and re-mines in one go:

```bash
printf '%s' '{"spark-job": ["spark", "airflow"]}' | zymi run hotpath_miner_assisted
```

(Interactive humans can just run `zymi run hotpath_miner_assisted` and answer
the question at the terminal; answering `none` is always safe.) Substrings
must be lowercased, ≥ 3 chars, and words the user actually types — not
descriptions of the theme.

If `~/.claude/projects` is empty or missing, say so — there is nothing to mine
until the user has some Claude Code history.

## 3. Promote — when the user picks a candidate

Read `skills/promote-hotpath/SKILL.md` (bundled, relative to SKILL_DIR) and
follow it exactly. In short: `python3 scripts/dossier.py <candidate>` for the
grounding, distil the converged procedure (anchor on outcome, drop dead-ends,
keep load-bearing fallbacks), draft a safe parameterised pipeline
(secrets → `.env`, mutating steps approval-gated, loud verify), validate it
loads — and **the user runs the first real invocation, never you**.

A promoted pipeline can then be exposed as an MCP tool (`expose.mcp` in the
pipeline + `claude mcp add`), so future sessions *call* the procedure instead
of re-deriving it. After a successful promote, append the candidate's key to
`data/promoted.json` so the miner suppresses it.

## Guardrails

- Never run a freshly compiled pipeline against the user's live systems —
  build + validate-load only; the first invocation is theirs.
- Never put a secret in YAML or in the report; secrets go to a gitignored `.env`.
- The report is private data. Quote single lines to discuss, don't export it.
