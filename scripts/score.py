#!/usr/bin/env python3
"""score: turn raw session records into two kinds of candidate.

  sequence_candidates  recurring command subsequences (the compilable signal)
  intent_candidates    recurring user-prompt themes (frequency only — the
                        classify stage decides which are actually compilable)

Still no LLM: sequential-pattern counting (seqmine) + prompt clustering
(intent_cluster). Writes data/candidates.json.
"""
import json, math, os, sys, collections

from intent_lexicon import load as load_lexicon
from intent_cluster import cluster_prompts
from seqmine import mine

IN = "data/records.json"
OUT = "data/candidates.json"
MIN_SESSIONS = int(os.environ.get("HPM_MIN_SESSIONS", "2"))  # rule-of-three-ish
# Gap tolerance for sequence mining: how many foreign commands may sit
# between two steps of a pattern. 2 lets `add -> commit -> push` survive a
# test run in the middle; raising it starts connecting coincidences.
MAXGAP = int(os.environ.get("HPM_MAXGAP", "2"))
# An UNNAMED cluster (no lexicon bucket vouches for it) needs more support
# than a named one to become a candidate: a ~theme costs caller attention to
# name, so it must earn it. Same knob as the gaps digest — same semantics.
UNNAMED_MIN = max(MIN_SESSIONS, int(os.environ.get("HPM_GAPS_MIN_SESSIONS", "3")))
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

# Intent themes are FOUND by clustering the prompts (intent_cluster.py — any
# language, no vocabulary needed); the lexicon only NAMES clusters it has
# words for. Generic bilingual DEFAULTS live in scripts/intent_lexicon.py; a
# personal lexicon in data/intents.json (gitignored; {label: [substrings]})
# replaces them, or point HPM_INTENTS at another file. Clusters no bucket can
# name come out as ~provisional candidates — lexicon_gaps.py digests them,
# and the hotpath_miner_assisted pipeline asks the caller to name them.
INTENT, _intents_file = load_lexicon()
if _intents_file:
    print(f"score: intent lexicon from {_intents_file} ({len(INTENT)} buckets)", file=sys.stderr)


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
    # Closed sequential patterns with a gap cap (seqmine.py): a hotpath is
    # found even when sessions interleave it with other work. Consecutive
    # repeats are collapsed first — rerunning a failing command is retry
    # noise, the skeleton is the distinct action.
    seq_input = []
    uni_sessions = collections.defaultdict(set)   # high-value unigrams as before
    for s in sessions:
        key = (s["project"], s["session"])
        verbs = [v for i, v in enumerate(s["verbs"])
                 if i == 0 or v != s["verbs"][i - 1]]
        seq_input.append((key, verbs))
        for v in set(verbs):
            if v.split()[0] in HIGH_VALUE:
                uni_sessions[(v,)].add(key)

    patterns = {g: (sess, cnt) for g, sess, cnt
                in mine(seq_input, min_support=MIN_SESSIONS, maxgap=MAXGAP)}
    for g, sess in uni_sessions.items():
        if len(sess) >= MIN_SESSIONS and g not in patterns:
            patterns[g] = (sess, len(sess))

    seq_candidates = []
    for g, (sess, cnt) in patterns.items():
        if all(v in GENERIC for v in g):   # drop all-generic patterns (curl-only…)
            continue
        seq_candidates.append({
            "pattern": list(g),
            "sessions": len(sess),
            "weight": project_weight(sess),
            "projects": sorted({p for p, _ in sess}),
            "count": cnt,
            "session_keys": [f"{p}:{s}" for p, s in sorted(sess)],
        })
    seq_candidates.sort(key=lambda c: (-c["weight"], -len(c["pattern"]), -c["count"]))

    # --- intent candidates ---------------------------------------------------
    # Themes come from clustering the prompts (language-agnostic); the
    # lexicon names the clusters it can. Direct substring matching still runs
    # as a recall floor for named buckets: a session whose prompt says
    # "deploy" belongs to `deploy` even if its wording clustered elsewhere.
    clusters = {c["label"]: c for c in cluster_prompts(sessions, INTENT)}

    for s in sessions:
        key = (s["project"], s["session"])
        joined = " || ".join(s["prompts"]).lower()
        for label, subs in INTENT.items():
            if not any(sub in joined for sub in subs):
                continue
            c = clusters.setdefault(label, {
                "label": label, "named": True, "hints": [],
                "sessions": set(), "projects": set(), "examples": []})
            if key not in c["sessions"]:
                c["sessions"].add(key)
                c["projects"].add(s["project"])
                if len(c["examples"]) < 4:
                    for p in s["prompts"]:
                        if any(sub in p.lower() for sub in subs):
                            c["examples"].append(f"[{s['project']}] {p}")
                            break

    intent_candidates = []
    for c in clusters.values():
        if len(c["sessions"]) < (MIN_SESSIONS if c["named"] else UNNAMED_MIN):
            continue
        intent_candidates.append({
            "label": c["label"],
            "named": c["named"],
            "hints": c["hints"],
            "sessions": len(c["sessions"]),
            "weight": project_weight(c["sessions"]),
            "projects": sorted(c["projects"]),
            "examples": c["examples"],
            "session_keys": [f"{p}:{s}" for p, s in sorted(c["sessions"])],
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
