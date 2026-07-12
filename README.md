# hotpath-miner

The **hotpath counter** of an "LLM-as-compiler" loop: it mines your Claude Code
session transcripts (all projects under `~/.claude/projects/`) for
**rule-of-three** work — procedures you (or the agent) keep re-deriving from
scratch that could be *compiled* once into a deterministic
[zymi](https://github.com/metravod/zymi-core) pipeline and just called
thereafter.

Companion repo to the essay *"Compile, don't emerge"*. The thesis in one line:
**emergence is the discovery phase, compilation is the production phase** — and
detecting when a procedure has converged is parsing + counting, not a model.
The miner is itself a zymi pipeline of deterministic shell steps. **No LLM in
the loop, no API key, nothing leaves your machine.** Only the *promote* step
(turn a green candidate into a pipeline) needs a model — and that lives in your
interactive agent, driven by a skill.

```
scan ──▶ score ──▶ classify ──▶ report
 │         │          │            └─ rank, diff vs last run, suppress promoted
 │         │          └─ the determinism filter: compilable only if the work
 │         │             has a stable command sequence (else: judgment → LLM)
 │         └─ recurring command n-grams + recurring prompt themes
 └─ extract per-session command skeleton + user prompts
```

## Quickstart — as a Claude Code skill

This repo **is** a Claude Code skill. One command:

```bash
git clone https://github.com/metravod/hotpath-miner ~/.claude/skills/hotpath-miner
```

Then, in any Claude Code session:

> find my hotpaths

Claude takes it from there: installs the zymi engine if it's missing
(`uv tool install zymi-core` — no API key needed, the miner has no LLM step),
runs the miner over your own session history, and walks you through the report —
🟢 what's worth compiling, 🔴 what should stay with the live model. When you pick
a candidate ("promote deploy"), it distils the converged procedure out of your
sessions and drafts the pipeline; you approve and run the first invocation.

Everything is local: the miner parses `~/.claude/projects/*.jsonl` on your disk
and writes `data/` inside the skill dir (gitignored — the report quotes your
own prompts, treat it as private). Nothing leaves your machine.

## Quickstart — plain CLI

The detection half needs no Claude at all:

```bash
uv tool install zymi-core        # puts `zymi` on PATH (or: pip install zymi-core)
git clone https://github.com/metravod/hotpath-miner && cd hotpath-miner

zymi run hotpath_miner           # deterministic, local, no key needed
cat data/report.md               # 🟢 compile these / 🔴 keep these interpreted
```

Tuning:

```bash
HPM_MIN_SESSIONS=3 zymi run hotpath_miner   # stricter rule-of-three
HPM_ROOT=~/.claude/projects                  # where transcripts live (default)
```

The prompt-theme buckets (`deploy`, `release/tag`, …) are substring lexicons —
generic bilingual defaults live in `scripts/score.py`. Your recurring asks have
your vocabulary: drop a personal `{label: [substrings]}` dict into
`data/intents.json` (or point `HPM_INTENTS` at a file) and it replaces the
defaults.

## The filter (why frequency ≠ compilability)

Two signals are mined, then split by one rule — **does the recurring work have
a stable, observable command sequence?**

- 🟢 **Compilable**: recurring command n-grams (`npm run -> tar -> ssh`,
  `git status -> git add`) and intents *backed* by such a sequence covering
  ≥60% of their sessions (e.g. `vpn-provision` → `ssh`, `deploy` → `npm run -> tar`).
- 🔴 **Judgment**: frequent asks with no stable command sequence
  (`research-repo`, `write-content`). Hot, but every run does different things —
  keep them interpreted. This section existing is the proof the filter bites.

A third detector looks *inside* command bodies (heredocs, `ssh host 'bash -s'`)
and tags infra actions — otherwise a whole server-bootstrap collapses to a
single outer `ssh` and vanishes.

## Promote — compile a candidate into a pipeline

Detection is deterministic; distilling the *correct* procedure out of the messy
session history is judgement, so it lives in an interactive agent, not a
headless LLM step. Two pieces:

- `scripts/dossier.py <candidate>` — deterministic grounding: pulls the
  candidate's source sessions and prints their ordered trajectory (user anchors +
  full commands incl. heredocs + result tails).
- [`skills/promote-hotpath/`](skills/promote-hotpath/SKILL.md) — the rubric
  that drives the agent: **distillation** (anchor on outcome not frequency,
  walk back from success, drop dead-ends, keep load-bearing fallbacks) and
  **safety** (secrets→env, mutating step approval-gated + `no_resume`,
  authed preflight, backup + loud polling verify, target-specifics→inputs).

If you installed the repo as a skill (first quickstart), this is already wired:
the root `SKILL.md` pulls in the promote rubric when you say "promote X". For
richer pipeline authoring, also install the
[zymi-skill](https://github.com/metravod/zymi-skill).

The loop:

```
"find my hotpaths"                     # 1. mine (Claude runs zymi run hotpath_miner)
# pick a 🟢 candidate from the report
"promote <candidate>"                  # 2. distil + draft pipelines/<name>.yml
#    → you review the diff; YOU run the first invocation (approval-gated)
zymi run <name> …                      # 3. execute forever after
```

The compiled pipeline can then be exposed as an MCP tool (`expose.mcp` +
`claude mcp add`), so the same agent *calls* the procedure instead of
re-deriving it. That closes the loop: explore the hard way once — after that,
execute.

## Worked example: the first real compile

[`pipelines/vpn_provision.yml`](pipelines/vpn_provision.yml) (+
`tools/vpn_*.yml`, `scripts/vpn_*.py`) is the first candidate that went through
this loop for real: 5 mined sessions of VPN-client thrash (panel-API 404s,
locked-database direct-sqlite writes, phantom clients, reverts) distilled into
a 2-step pipeline — authed read-only preflight, then an approval-gated
add → restart → polling verify. It targets the author's specific server, so it
won't run for you — it's in the repo as an honest sample of what a promote
produces: secrets in `.env` (see `.env.example`), target-specifics as inputs,
the dangerous step gated.

## Feedback loop

- `data/state.json` — last run's candidate sizes, so new / heating-up
  candidates are tagged (`🆕`, `↑`).
- `data/promoted.json` — list of candidate keys you've already compiled;
  they drop out of the green list into ⚪ Suppressed (the de-opt hook).

## Status

**Alpha.** Detection works end-to-end (outer-verb sequences + intent themes +
heredoc-deep infra co-occurrence), diff is stable, the filter bites, and the
full loop — mine → distil → compile → expose over MCP → invoke under human
approval — has been run for real once (the VPN example above). Honest edges:
single-project n-gram fragments leak into the tail below cross-project
hotpaths; the deep-scan clustering is greedy (Jaccard 0.4); the intent lexicon
is keyword-based, so themes it has no words for are invisible. Only tested
against Claude Code transcript format.

## License

[MIT](LICENSE)
