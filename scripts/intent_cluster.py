#!/usr/bin/env python3
"""intent_cluster: language-agnostic recurring-theme detection (import-only).

Recall used to be the lexicon's job, and its weakness: substring buckets only
see themes somebody already wrote words for, in the languages they wrote them
in. Here the roles are split. Recurring themes are FOUND by clustering the
prompts themselves — char-3..5-gram TF-IDF vectors, greedy centroid
clustering, deterministic and stdlib-only — and the lexicon's only remaining
job is NAMING the clusters it has words for. Clusters no bucket can name stay
in the output under a provisional ~label; naming them is judgment, so it is
delegated (the assisted run's ask step, or edit data/intents.json by hand).

Char n-grams need no tokeniser, stemmer or stopword list, so any language
works out of the box — Turkish agglutination, Russian morphology, English —
with one honest limit: cross-language synonyms ("deploy" / "выкати") land in
separate clusters until a lexicon bucket names them into one label. The
lexicon is the bridge between languages; clustering removes its recall duty,
not its naming duty.
"""
import collections
import math
import os
import re

# Cosine similarity a prompt must reach to join an existing cluster's
# centroid. Lower = fatter, noisier themes; higher = one cluster per wording.
# 0.25 keeps morphological variants of one ask together across tested
# corpora (ru/en dev history, tr non-dev) without fusing distinct themes.
SIM = float(os.environ.get("HPM_SIM", "0.25"))
# Prompts shorter than this are conversational glue ("да, давай", "ok go") —
# they carry no theme and would only blur centroids.
MIN_PROMPT_CHARS = int(os.environ.get("HPM_MIN_PROMPT_CHARS", "25"))
# A naming hint must be this much denser inside its cluster than corpus-wide.
# Filler is dense EVERYWHERE, so it never clears the bar — this replaces an
# ever-growing multilingual stopword list with a measurement.
ENRICHMENT = float(os.environ.get("HPM_GAPS_ENRICHMENT", "2.0"))
# A lexicon bucket names a cluster only if its substrings hit this share of
# the cluster's prompts — one stray "deploy" in a 10-prompt cluster is not a
# name, it's noise.
NAME_SHARE = 0.4

CHAR_NS = (3, 4, 5)
HINTS_PER_CLUSTER = 5

# A word carried by more than this share of ALL prompts is corpus-generic
# ("давай", "the", "yap") — never a usable bucket substring, whatever its
# in-cluster enrichment says. Language-agnostic by construction: every
# language's filler is frequent in that user's own corpus.
GENERIC_RATE = 0.10

# Unicode-aware: any script's letters, 3+ chars ("ş", "ğ", "ı" included —
# the old Latin+Cyrillic class silently shredded everything else).
WORD_RE = re.compile(r"[^\W\d_]{3,}", re.UNICODE)
# URLs feed the char-gram vectors (same link = same topic, that helps), but
# their tokens make terrible naming hints ("https", "com") — strip them
# from the word stream only.
URL_RE = re.compile(r"(?:https?://|www\.)\S+")


def _words(text):
    return WORD_RE.findall(URL_RE.sub(" ", text))


def _norm(text):
    return " ".join(text.casefold().split())


def _vector(text, idf=None):
    """Sparse char-ngram vector (dict), L2-normalised. With idf, TF-IDF."""
    v = collections.Counter()
    for n in CHAR_NS:
        for i in range(len(text) - n + 1):
            v[text[i:i + n]] += 1
    if idf is not None:
        v = {g: c * idf[g] for g, c in v.items() if g in idf}
    norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
    return {g: x / norm for g, x in v.items()}


def _cos(a, b):
    if len(b) < len(a):
        a, b = b, a
    return sum(x * b[g] for g, x in a.items() if g in b)


def cluster_prompts(sessions, lexicon):
    """sessions: scan records ({project, session, prompts, ...}).
    Returns clusters as dicts:
      label      bucket name, or "~hint-hint" when no bucket names it
      named      True iff labelled by a lexicon bucket
      hints      naming-hint words (cluster-enriched, most frequent first)
      sessions   {(project, session), ...}
      projects   {project, ...}
      examples   up to 4 "[project] prompt" strings
      prompts    member count
    Clusters mapping to the same bucket label are merged. Deterministic:
    fixed prompt ordering, greedy centroid assignment, no randomness."""
    prompts = []   # (key, project, raw, normed)
    for s in sessions:
        key = (s["project"], s["session"])
        for p in s["prompts"]:
            if len(p.strip()) >= MIN_PROMPT_CHARS:
                prompts.append((key, s["project"], p, _norm(p)))
    if not prompts:
        return []

    # IDF over prompts-as-documents; grams in one prompt only are dead weight
    df = collections.Counter()
    for _, _, _, t in prompts:
        seen = set()
        for n in CHAR_NS:
            seen.update(t[i:i + n] for i in range(len(t) - n + 1))
        df.update(seen)
    n_docs = len(prompts)
    idf = {g: math.log(n_docs / d) for g, d in df.items() if d > 1}

    # greedy centroid clustering over a fixed order (longest first: long
    # prompts have the most stable vectors, so they seed the centroids)
    order = sorted(range(len(prompts)), key=lambda i: (-len(prompts[i][3]),
                                                       prompts[i][3]))
    clusters = []   # {sum: Counter, n: int, members: [prompt index]}
    for i in order:
        v = _vector(prompts[i][3], idf)
        if not v:
            continue
        best, best_sim = None, SIM
        for cl in clusters:
            sim = _cos(v, cl["centroid"]) / cl["cnorm"]
            if sim >= best_sim:
                best, best_sim = cl, sim
        if best is None:
            c = collections.Counter(v)
            clusters.append({"centroid": c, "cnorm": 1.0, "members": [i]})
        else:
            best["centroid"].update(v)
            best["cnorm"] = math.sqrt(sum(x * x for x in
                                          best["centroid"].values())) or 1.0
            best["members"].append(i)

    # merge pass: greedy assignment is order-sensitive — a prompt that
    # narrowly missed an early cluster seeds its own, and the two drift
    # toward each other as members accrue. Fuse clusters whose centroids
    # meet the same bar until a fixed point.
    changed = True
    while changed:
        changed = False
        for a in range(len(clusters)):
            if clusters[a] is None:
                continue
            for b in range(a + 1, len(clusters)):
                if clusters[b] is None:
                    continue
                ca, cb = clusters[a], clusters[b]
                if _cos(ca["centroid"], cb["centroid"]) / (ca["cnorm"] * cb["cnorm"]) >= SIM:
                    ca["centroid"].update(cb["centroid"])
                    ca["cnorm"] = math.sqrt(sum(x * x for x in
                                                ca["centroid"].values())) or 1.0
                    ca["members"].extend(cb["members"])
                    clusters[b] = None
                    changed = True
    clusters = [c for c in clusters if c is not None]

    # corpus-wide word document frequency, for hint enrichment
    gdf = collections.Counter()
    for _, _, _, t in prompts:
        gdf.update(set(_words(t)))

    all_subs = {sub for subs in lexicon.values() for sub in subs}

    out = []
    for ci, cl in enumerate(clusters):
        mem = [prompts[i] for i in cl["members"]]
        n = len(mem)

        # naming hints: words markedly denser here than corpus-wide, never
        # corpus-generic filler, never words the lexicon already knows
        # (those can't name a NEW bucket). Sorted, not most_common(): Counter
        # ties break by insertion order, which follows hash-randomised set
        # iteration — labels must not change between runs.
        cdf = collections.Counter()
        for _, _, _, t in mem:
            cdf.update(set(_words(t)))
        # both bars are measured against the prompts OUTSIDE the cluster (the
        # control group): measured against the whole corpus, a small corpus
        # makes every cluster word look "frequent" — it dominates its own
        # denominator.
        out_docs = n_docs - n
        hints = []
        for w, c in sorted(cdf.items(), key=lambda kv: (-kv[1], kv[0])):
            if c < 2 and n > 2:
                break
            rate_out = (gdf[w] - c) / out_docs if out_docs else 0.0
            if rate_out > GENERIC_RATE:
                continue
            if rate_out and (c / n) / rate_out < ENRICHMENT:
                continue
            if any(sub in w for sub in all_subs):
                continue
            hints.append(w)
            if len(hints) >= HINTS_PER_CLUSTER:
                break

        # lexicon as naming cache: the bucket whose substrings hit the most
        # member prompts names the cluster, if it hits enough of them
        hits = collections.Counter()
        for _, _, _, t in mem:
            for label, subs in lexicon.items():
                if any(sub in t for sub in subs):
                    hits[label] += 1
        label, named = None, False
        if hits:
            top, c = hits.most_common(1)[0]
            if c / n >= NAME_SHARE:
                label, named = top, True
        if label is None:
            label = "~" + ("-".join(hints[:2]) if hints else f"cluster-{ci}")

        examples = []
        for key, proj, raw, _ in mem:
            if len(examples) < 4:
                examples.append(f"[{proj}] {raw}")
        out.append({
            "label": label, "named": named, "hints": hints,
            "sessions": {key for key, _, _, _ in mem},
            "projects": {proj for _, proj, _, _ in mem},
            "examples": examples, "prompts": n,
        })

    # merge clusters that resolved to the same bucket label ("deploy" typed
    # in Russian and in English are two clusters, one theme)
    merged = {}
    for c in out:
        tgt = merged.get(c["label"])
        if tgt is None or not c["named"]:
            # unnamed ~labels can collide too (same top hints) — keep unique
            lbl = c["label"]
            k = 2
            while lbl in merged:
                lbl = f"{c['label']}-{k}"
                k += 1
            c["label"] = lbl
            merged[lbl] = c
        else:
            tgt["sessions"] |= c["sessions"]
            tgt["projects"] |= c["projects"]
            tgt["examples"] = (tgt["examples"] + c["examples"])[:4]
            tgt["prompts"] += c["prompts"]
            tgt["hints"] = tgt["hints"] or c["hints"]
    return sorted(merged.values(),
                  key=lambda c: (-len(c["sessions"]), c["label"]))
