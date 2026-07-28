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
 │  │      │          │            └─ rank, diff vs last run, suppress promoted
 │  │      │          └─ the determinism filter: compilable only if the work
 │  │      │             has a stable command sequence (else: judgment → LLM)
 │  │      └─ recurring command subsequences (gap-tolerant) + prompt themes
 │  │         found by clustering — any language, no vocabulary needed
 │  └────▶ gaps ─ recurring themes the lexicon can't NAME yet (blind spots)
 └─ extract per-session command skeleton + user prompts
```

A second pipeline, `hotpath_miner_assisted`, inserts exactly two `ask:` steps
(zymi ≥ 0.9): the caller — you, or the driving agent — names the lexicon's
blind spots before scoring, and reviews the red list's evidence after
classifying. See [Assisted run](#assisted-run--two-questions-to-the-caller).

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
HPM_MAXGAP=2           # sequence mining: foreign commands allowed between two
                       # steps of a pattern (higher connects coincidences)
HPM_SIM=0.25           # prompt-clustering bar: lower = fatter, noisier themes
HPM_MIN_PROMPT_CHARS=25  # prompts shorter than this are conversational glue
HPM_JACCARD_SEQ=0.5    # verb-set clustering greed (classify): lower merges more
HPM_JACCARD_DEEP=0.4   # deep-tag clustering greed (score): raise it if a new
                       # infra stack gets absorbed into an old cluster
HPM_GAPS_MIN_SESSIONS=3  # sessions an UNNAMED theme needs to be worth naming
HPM_GAPS_ENRICHMENT=2.0  # how much denser a naming-hint word must be inside
                         # its theme than outside it (1.0 = filter off)
```

Ranking weighs session support per project as `sum(sqrt(sessions))`, so a
single hyperactive project can't drown a small cross-project hotpath — the
raw distinct-session count still gates `HPM_MIN_SESSIONS`.

Prompt themes are **found by clustering the prompts themselves** — char-ngram
TF-IDF, greedy centroids, stdlib-only — so any language and any usage profile
works with zero configuration: a non-developer talking to Claude in Turkish
gets their recurring asks surfaced just like a developer's `deploy`. The
lexicon's job is *naming*, not finding: the substring buckets (`deploy`,
`release/tag`, … — generic bilingual defaults in `scripts/intent_lexicon.py`)
label the clusters they have words for, and they are the bridge across
languages ("deploy" and "выкати" cluster apart; one bucket names them into
one theme). Your recurring asks have your vocabulary: drop a personal
`{label: [substrings]}` dict into `data/intents.json` (or point `HPM_INTENTS`
at a file) and it replaces the defaults.

Clusters no bucket can name still surface — under a provisional `~hint-hint`
label — and `data/lexicon_gaps.md` digests them with ready-made naming hints;
that digest is what the assisted run below asks the caller to name. Hints
can't just be a cluster's most recurrent words: the most recurrent words in
any corpus are filler, and filler recurs *because* it is topic-independent.
So the prompts outside the cluster serve as a control group — a word is only
offered as a naming hint if it is `HPM_GAPS_ENRICHMENT` times denser inside
the theme than outside it. Still pure counting; no model in the loop.

## Privacy — verify, don't trust

The miner analyses your interaction history, so the guarantees should be
checkable, not vibes:

- **Reads**: `~/.claude/projects/**/*.jsonl` (or `HPM_ROOT`) — read-only.
- **Writes**: only `data/` inside this directory, plus the engine's local
  event log `.zymi/`. Both are gitignored (a `git push` cannot leak them)
  and disposable — delete them any time; every file regenerates on the next
  run.
- **Network: none.** The mining path (`scan → gaps → score → classify →
  digest → report`) is ~1100 lines of stdlib-only Python with zero network
  code — no HTTP client, no sockets, no telemetry. Check for yourself:

  ```bash
  grep -rn "urlopen\|requests\|socket\|http" scripts/*.py tools/*.py
  ```

  Expected output: nothing. The bluntest verification: turn Wi-Fi off —
  the miner runs fine.
- **Engine policy**: `project.yml` restricts the engine to executing
  `python3 scripts/*` — a step cannot quietly become a `curl`.
- **Minimisation**: prompts are truncated to 160 chars at scan time, and
  secret-looking spans (API keys, JWTs, `password=…`) are masked before they
  reach `data/`. Commands are reduced to their verb skeleton (`ssh`,
  `npm run`) — arguments are dropped entirely.
- **The one honest caveat**: the report and the assisted-run digests quote
  short (truncated, masked) excerpts of your own prompts — that's what makes
  the verdicts auditable. If an *agent* drives the miner, those excerpts
  enter its model context like any file it reads: the same trust boundary as
  the rest of your Claude Code session, nothing extra. Treat `data/` as
  private and don't paste it anywhere public.

## Assisted run — two questions to the caller

Two of the miner's decisions were always judgment, not counting: *naming* a
theme the lexicon has no words for, and *overruling* the filter when a real
procedure falls just short of the 60% bar. Instead of hardcoding more
keywords or bolting on a headless LLM call, the assisted pipeline uses zymi
≥ 0.9 `ask:` steps to delegate exactly those two decisions to whoever ran it:

```bash
zymi run hotpath_miner_assisted
```

The run **parks twice and asks the caller** — you at the terminal, or the
connected agent under `zymi mcp serve`:

1. after the gap digest: name new theme buckets for what the lexicon missed —
   `{"label": ["substring", ...]}` or plain `label: word, word` (or `none`);
   merged into `data/intents.json`, scoring continues enriched.
2. after classifying: the red list's evidence sheet (closest sequence vs the
   60% bar, commands shared across sessions) — vouch for candidates that
   really are one repeatable procedure, comma-separated (or `none`); saved to
   `data/overrides.json` and lifted to the green list, marked ⚠️
   caller-vouched, on this and every future run. To retract a vouch, remove
   its name from `data/overrides.json`.

`none` is always a safe answer to both. An agent driving the miner
non-interactively pipes its answers, one line per question — vouching only
for names it saw in the *previous* run's evidence sheet, never for a bucket
line 1 is only now creating:

```bash
printf '%s\n%s\n' '{"spark-job": ["spark", "airflow"]}' 'deploy-docs' \
  | zymi run hotpath_miner_assisted
```

Counting stays deterministic and keyless. Run it with no one to answer and
the ask steps fail loudly while the rest degrades to the plain deterministic
run.

## The filter (why frequency ≠ compilability)

Two signals are mined, then split by one rule — **does the recurring work have
a stable, observable command sequence?**

- 🟢 **Compilable**: recurring command subsequences (`npm run -> tar -> ssh`,
  found even when sessions interleave up to `HPM_MAXGAP` other commands
  between the steps) and intents *backed* by such a sequence covering
  ≥60% of their sessions (e.g. `deploy` → `npm run -> tar -> ssh`).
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

The first candidate that went through this loop for real was a VPN-client
provision procedure: 5 mined sessions of thrash (panel-API 404s,
locked-database direct-sqlite writes, phantom clients, reverts) distilled
into a 2-step pipeline — an authed read-only preflight, then an
approval-gated add → restart → polling verify. It targets one specific
server, so the pipeline itself stays out of the public repo — but its shape
is what every promote should produce: secrets in a gitignored `.env`,
target-specifics as pipeline inputs, the one mutating step approval-gated,
a loud polling verify at the end.

## Feedback loop

- `data/state.json` — last run's candidate sizes, so new / heating-up
  candidates are tagged (`🆕`, `↑`).
- `data/promoted.json` — list of candidate keys you've already compiled;
  they drop out of the green list into ⚪ Suppressed (the de-opt hook).
- `data/overrides.json` — judgment keys the caller vouched for in a review
  ask; they lift out of the red list into green, marked ⚠️ caller-vouched
  (the mirror hook: promoted removes greens, overrides promote reds).
- `data/intents.json` — the personal theme lexicon; grown by hand or by
  assisted-run answers.

## Status

**Alpha.** Detection works end-to-end (gap-tolerant command subsequences +
clustered intent themes + heredoc-deep infra co-occurrence), diff is stable,
the filter bites, and the full loop — mine → distil → compile → expose over
MCP → invoke under human approval — has been run for real once (the VPN
example above). Honest edges: the clustering is greedy (thresholds tunable
via `HPM_SIM` / `HPM_JACCARD_SEQ` / `HPM_JACCARD_DEEP`; defaults calibrated
on a bilingual dev history plus a synthetic non-dev Turkish corpus);
project-weighted ranking damps, not eliminates, single-project noise in the
tail; cross-language synonyms cluster apart until a lexicon bucket names
them into one theme. Only tested against Claude Code transcript format; the
format coupling and the `records.json` seam for adapting other agents are
documented in [`docs/transcript-schema.md`](docs/transcript-schema.md).

## License

[MIT](LICENSE)
