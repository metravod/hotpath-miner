#!/usr/bin/env python3
"""score: turn raw session records into two kinds of candidate.

  sequence_candidates  recurring command n-grams (the compilable signal)
  intent_candidates    recurring user-prompt themes (frequency only — the
                        classify stage decides which are actually compilable)

Still no LLM: n-gram counting + substring keyword buckets.
Writes data/candidates.json.
"""
import json, math, os, sys, collections

from intent_lexicon import load as load_lexicon

IN = "data/records.json"
OUT = "data/candidates.json"
MIN_SESSIONS = int(os.environ.get("HPM_MIN_SESSIONS", "2"))  # rule-of-three-ish
# Deep co-occurrence clustering greed. Lower = merges more (fewer, fatter
# clusters), higher = keeps stacks apart. 0.4 fits one-infra-stack histories;
# raise it if a new stack gets absorbed into an old cluster.
JACCARD_DEEP = float(os.environ.get("HPM_JACCARD_DEEP", "0.4"))

# Single infra/action verbs distinctive enough to be a candidate on their own
# (deploy / provision / asset-build). Matched against the HEAD token of the
# verb, so MULTI forms count too ("docker build", "kubectl apply").
# Deliberately excludes generic verbs.
HIGH_VALUE = {"ssh", "scp", "rsync", "vite", "vhs", "ffmpeg", "zola", "hugo",
              "jekyll", "docker", "kubectl", "terraform", "ansible",
              "ansible-playbook", "helm", "aws", "gcloud", "az", "fly",
              "flyctl", "vercel", "netlify", "wrangler", "heroku", "certbot",
              "flutter"}

# Verbs that are too generic to define a hotpath by themselves — a candidate
# made *entirely* of these is dropped (curl-only, sqlite3-only, …).
GENERIC = {"curl", "wget", "sqlite3", "psql", "mysql", "redis-cli",
           "python3 -c", "python3 -", "git status",
           "git log", "git diff", "git show", "tail", "open", "gh run", "gh api"}

# Intent buckets: label -> substrings (lowercased) matched against prompts.
# Generic bilingual DEFAULTS live in scripts/intent_lexicon.py; a personal
# lexicon in data/intents.json (gitignored; same {label: [substrings]} shape)
# replaces them, or point HPM_INTENTS at another file. Themes the lexicon has
# no words for are invisible here — lexicon_gaps.py surfaces them, and the
# hotpath_miner_assisted pipeline asks the caller to name them.
INTENT, _intents_file = load_lexicon()
if _intents_file:
    print(f"score: intent lexicon from {_intents_file} ({len(INTENT)} buckets)", file=sys.stderr)


def ngrams(seq, n):
    return [tuple(seq[i:i + n]) for i in range(len(seq) - n + 1)]


def project_weight(pairs):
    """Diminishing-returns support: sum over projects of sqrt(sessions there).
    A project's 50th session adds far less than its 1st, so one busy project
    cannot drown a small cross-project hotpath in the ranking. MIN_SESSIONS
    still gates on the raw distinct-session count."""
    per = collections.Counter(p for p, _ in pairs)
    return round(sum(math.sqrt(n) for n in per.values()), 2)


def main():
    data = json.load(open(IN, encoding="utf-8"))
    sessions = data["sessions"]

    # --- sequence candidates -------------------------------------------------
    seq_sessions = collections.defaultdict(set)   # ngram -> {(proj,sess)}
    seq_projects = collections.defaultdict(set)
    seq_count = collections.Counter()
    for s in sessions:
        key = (s["project"], s["session"])
        verbs = s["verbs"]
        # n=1 only for high-value infra verbs; n=2..4 for sequences, but skip
        # pure repetition (ssh->ssh->ssh) — the unigram already captures it.
        grams = [(v,) for v in set(verbs) if v.split()[0] in HIGH_VALUE]
        for n in (2, 3, 4):
            for g in ngrams(verbs, n):
                if len(set(g)) == 1:
                    continue
                grams.append(g)
        for g in grams:
            seq_count[g] += 1
        for g in set(grams):
            seq_sessions[g].add(key)
            seq_projects[g].add(s["project"])

    seq_candidates = []
    for g, sess in seq_sessions.items():
        if len(sess) < MIN_SESSIONS:
            continue
        if all(v in GENERIC for v in g):   # drop all-generic patterns (curl-only…)
            continue
        seq_candidates.append({
            "pattern": list(g),
            "sessions": len(sess),
            "weight": project_weight(sess),
            "projects": sorted(seq_projects[g]),
            "count": seq_count[g],
            "session_keys": [f"{p}:{s}" for p, s in sorted(sess)],
        })
    # drop n-grams fully contained in a broader equally-spread one (keep richest)
    seq_candidates.sort(key=lambda c: (-c["weight"], -len(c["pattern"]), -c["count"]))

    # --- intent candidates ---------------------------------------------------
    intent_sessions = collections.defaultdict(set)
    intent_projects = collections.defaultdict(set)
    intent_examples = collections.defaultdict(list)
    for s in sessions:
        key = (s["project"], s["session"])
        joined = " || ".join(s["prompts"]).lower()
        for label, subs in INTENT.items():
            if any(sub in joined for sub in subs):
                intent_sessions[label].add(key)
                intent_projects[label].add(s["project"])
                if len(intent_examples[label]) < 4:
                    for p in s["prompts"]:
                        if any(sub in p.lower() for sub in subs):
                            intent_examples[label].append(f"[{s['project']}] {p}")
                            break

    intent_candidates = []
    for label, sess in intent_sessions.items():
        if len(sess) < MIN_SESSIONS:
            continue
        intent_candidates.append({
            "label": label,
            "sessions": len(sess),
            "weight": project_weight(sess),
            "projects": sorted(intent_projects[label]),
            "examples": intent_examples[label],
            "session_keys": [f"{p}:{s}" for p, s in sorted(sess)],
        })
    intent_candidates.sort(key=lambda c: (-len(c["projects"]), -c["weight"]))

    # --- deep co-occurrence candidates (from inside command bodies) ----------
    # Cluster sessions by their infra-tag set: surfaces work that lives inside
    # heredocs (server bootstrap, panel ops) and is invisible to outer verbs.
    def jacc(a, b):
        return len(a & b) / max(len(a | b), 1)

    dclusters = []
    deep = [(s, set(s.get("deep_tags", []))) for s in sessions if len(s.get("deep_tags", [])) >= 2]
    for s, tags in sorted(deep, key=lambda x: -len(x[1])):
        key = (s["project"], s["session"])
        for cl in dclusters:
            if jacc(tags, cl["tags"]) >= JACCARD_DEEP:
                cl["tags"] |= tags
                cl["sessions"].add(key)
                cl["projects"].add(s["project"])
                break
        else:
            dclusters.append({"tags": set(tags), "sessions": {key}, "projects": {s["project"]}})

    cooccurrence_candidates = []
    for cl in dclusters:
        if len(cl["sessions"]) < MIN_SESSIONS:
            continue
        cooccurrence_candidates.append({
            "tags": sorted(cl["tags"]),
            "sessions": len(cl["sessions"]),
            "weight": project_weight(cl["sessions"]),
            "projects": sorted(cl["projects"]),
            "session_keys": [f"{p}:{s}" for p, s in sorted(cl["sessions"])],
        })
    cooccurrence_candidates.sort(key=lambda c: (-len(c["projects"]), -c["weight"]))

    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump({
            "min_sessions": MIN_SESSIONS,
            "sequence_candidates": seq_candidates,
            "intent_candidates": intent_candidates,
            "cooccurrence_candidates": cooccurrence_candidates,
        }, fh)
    print(f"score: {len(seq_candidates)} seq / {len(intent_candidates)} intent / "
          f"{len(cooccurrence_candidates)} deep candidates (>= {MIN_SESSIONS} sessions) -> {OUT}",
          file=sys.stderr)
    print(OUT)


if __name__ == "__main__":
    main()
