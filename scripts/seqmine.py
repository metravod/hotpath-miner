#!/usr/bin/env python3
"""seqmine: closed sequential-pattern mining with a gap cap (import-only).

PrefixSpan-style depth-first counting over per-session verb sequences.
Unlike the exact n-grams this replaced, a pattern survives insertions:
`git add -> git commit -> git push` is found even when half the sessions ran
tests between commit and push. Two guards keep the output honest:

  * gap cap    — a step may skip at most `maxgap` intervening commands.
                 Unbounded holes would connect anything to anything across a
                 long session ("add ... 200 commands ... push" is not a
                 procedure, it's a coincidence).
  * closedness — among patterns carried by exactly the same sessions, only
                 the ones not contained in a richer sibling survive. A
                 sub-pattern with identical support says nothing its
                 super-pattern doesn't, and without this filter every real
                 hotpath drowns in its own fragments.

Still no model: counting and set algebra, stdlib only.
"""
import collections


def _subseq(a, b):
    """True if a is a (non-equal) subsequence of b."""
    if len(a) >= len(b):
        return False
    it = iter(b)
    return all(x in it for x in a)


def _extensions(seqs, occ, maxgap):
    """One-step extensions of a pattern. occ maps seq-index -> sorted end
    positions of the pattern's occurrences; an extension item must appear
    within maxgap items after some end. Returns {item: {si: [positions]}}."""
    ext = collections.defaultdict(dict)
    for si, ends in occ.items():
        seq = seqs[si]
        found = collections.defaultdict(set)
        for e in ends:
            for p in range(e + 1, min(e + 2 + maxgap, len(seq))):
                found[seq[p]].add(p)
        for item, ps in found.items():
            ext[item][si] = sorted(ps)
    return ext


def mine(sequences, min_support=2, maxgap=2, max_len=6):
    """sequences: [(key, [item, ...]), ...] — one entry per session.
    Returns closed frequent patterns of length >= 2 as
    [(pattern_tuple, support_key_set, occurrence_count)], support counted in
    distinct keys. Pure repetitions (a a a) are skipped — the caller's
    unigram signal already owns those."""
    keys = [k for k, _ in sequences]
    seqs = [items for _, items in sequences]

    seed = collections.defaultdict(dict)
    for si, seq in enumerate(seqs):
        pos = collections.defaultdict(list)
        for p, it in enumerate(seq):
            pos[it].append(p)
        for it, ps in pos.items():
            seed[it][si] = ps

    def skeys(occ):
        return {keys[si] for si in occ}

    results = []

    def dfs(pattern, occ):
        if len(pattern) >= 2:
            results.append((pattern, skeys(occ),
                            sum(len(v) for v in occ.values())))
        if len(pattern) >= max_len:
            return
        for item, iocc in sorted(_extensions(seqs, occ, maxgap).items()):
            if item == pattern[0] and len(set(pattern)) == 1:
                continue
            if len(skeys(iocc)) < min_support:
                continue
            dfs(pattern + (item,), iocc)

    for item, occ in sorted(seed.items()):
        if len(skeys(occ)) >= min_support:
            dfs((item,), occ)

    # closedness: group by exact support set, keep only patterns that are not
    # a subsequence of a longer pattern in the same group
    groups = collections.defaultdict(list)
    for pat, sk, cnt in results:
        groups[frozenset(sk)].append((pat, sk, cnt))
    closed = []
    for group in groups.values():
        group.sort(key=lambda x: (-len(x[0]), x[0]))
        keep = []
        for pat, sk, cnt in group:
            if not any(_subseq(pat, other[0]) for other in keep):
                keep.append((pat, sk, cnt))
        closed.extend(keep)
    return closed
