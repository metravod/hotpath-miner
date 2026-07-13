#!/usr/bin/env python3
"""lexicon_gaps: surface what the intent lexicon is blind to.

The intent buckets are substring lexicons, so themes they have no words for
are invisible to score.py. This step finds sessions whose prompts match NO
bucket and mines the words/bigrams that recur across them — candidate
substrings for new buckets. Still deterministic: tokenising + counting.
Naming the buckets is judgment, so that is delegated — either to you (edit
data/intents.json by hand) or to whoever answers the ask step in the
hotpath_miner_assisted pipeline.

stdout = the digest (becomes the ask-step prompt body); also written to
data/lexicon_gaps.md so report.py and the skill can point at it later.
"""
import json, os, re, sys, collections

try:  # Windows: piped stdout defaults to the locale code page; we emit UTF-8
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass


from intent_lexicon import load as load_lexicon

IN = "data/records.json"
OUT_MD = "data/lexicon_gaps.md"
MIN_SESSIONS = int(os.environ.get("HPM_MIN_SESSIONS", "2"))
TOP = 15

# Function words + generic dev-imperative vocabulary (en/ru): they recur in
# every uncovered session without saying WHAT was being done, so they can
# never be a useful bucket substring.
STOP = {
    # en function words
    "the", "and", "for", "not", "are", "was", "this", "that", "these", "those",
    "with", "from", "into", "about", "also", "but", "you", "your", "our", "can",
    "could", "should", "would", "will", "just", "now", "then", "there", "here",
    "what", "when", "where", "which", "who", "how", "why", "all", "some", "any",
    "more", "most", "other", "have", "has", "had", "does", "did", "its", "it's",
    "one", "two", "out", "new", "need", "want", "let", "lets", "please",
    # en generic dev imperatives / nouns
    "make", "run", "add", "fix", "use", "check", "update", "change", "create",
    "remove", "delete", "show", "look", "try", "test", "file", "files", "code",
    "line", "lines", "error", "errors", "work", "works", "working", "done",
    "good", "okay", "yes", "still", "again", "same", "like", "see", "get",
    # ru function words
    "это", "что", "как", "для", "или", "если", "когда", "чтобы", "есть", "нет",
    "все", "всё", "еще", "ещё", "уже", "только", "просто", "надо", "нужно",
    "можно", "давай", "теперь", "потом", "тоже", "так", "вот", "они", "оно",
    "она", "его", "нас", "там", "тут", "где", "почему", "зачем", "который",
    "которые", "может", "быть", "были", "было", "будет", "при", "без", "него",
    # ru generic dev imperatives / nouns
    "сделай", "сделать", "добавь", "добавить", "поправь", "исправь", "проверь",
    "проверить", "посмотри", "смотри", "запусти", "запустить", "убери",
    "удали", "обнови", "измени", "напиши", "покажи", "файл", "файлы", "код",
    "строка", "строки", "ошибка", "ошибки", "ошибку", "работает", "хорошо",
    "давай-ка", "попробуй", "попробуем",
}

WORD_RE = re.compile(r"[a-zа-яё][a-zа-яё0-9_./-]{2,}")


def main():
    data = json.load(open(IN, encoding="utf-8"))
    lex, src = load_lexicon()
    all_subs = [sub for subs in lex.values() for sub in subs]

    prompted = uncovered = 0
    tok_sessions = collections.defaultdict(set)
    tok_projects = collections.defaultdict(set)
    tok_example = {}
    for s in data["sessions"]:
        if not s["prompts"]:
            continue
        prompted += 1
        joined = " || ".join(s["prompts"]).lower()
        if any(sub in joined for sub in all_subs):
            continue
        uncovered += 1
        key = (s["project"], s["session"])
        words = WORD_RE.findall(joined)
        kept = [w for w in words if w not in STOP]
        grams = set(kept)
        # bigrams over the ORIGINAL word stream (adjacent-after-filtering
        # would glue words that never stood together)
        for a, b in zip(words, words[1:]):
            if a not in STOP and b not in STOP:
                grams.add(f"{a} {b}")
        # a token already covered by the lexicon can't be a NEW bucket word
        grams = {g for g in grams if not any(sub in g for sub in all_subs)}
        for g in grams:
            tok_sessions[g].add(key)
            tok_projects[g].add(s["project"])
            if g not in tok_example:
                for p in s["prompts"]:
                    if g.split(" ")[0] in p.lower():
                        tok_example[g] = f"[{s['project']}] {p[:100]}"
                        break

    hot = [(g, tok_sessions[g]) for g in tok_sessions
           if len(tok_sessions[g]) >= MIN_SESSIONS]
    # a unigram carried by exactly the same sessions as a containing bigram is
    # redundant — keep the most specific token per session-set
    by_support = collections.defaultdict(list)
    for g, sess in hot:
        by_support[frozenset(sess)].append(g)
    picked = []
    for sess, grams in by_support.items():
        grams.sort(key=len, reverse=True)
        keep = []
        for g in grams:
            if not any(g in longer for longer in keep):
                keep.append(g)
        picked.extend((g, sess) for g in keep)
    picked.sort(key=lambda x: (-len(tok_projects[x[0]]), -len(x[1]), x[0]))
    picked = picked[:TOP]

    src_label = src or "built-in defaults"
    L = [f"lexicon-gaps: {uncovered} of {prompted} prompt-bearing sessions "
         f"match no intent bucket (lexicon: {src_label})"]
    if not picked:
        L.append("")
        L.append("No word recurs across enough uncovered sessions "
                 f"(threshold: {MIN_SESSIONS}) — nothing worth a new bucket.")
    else:
        L.append("")
        L.append("Recurring words in the uncovered sessions — candidate "
                 "substrings for new {label: [substrings]} buckets:")
        L.append("")
        for g, sess in picked:
            spread = f"{len(sess)} sess / {len(tok_projects[g])} proj"
            L.append(f"- `{g}` — {spread}")
            if g in tok_example:
                L.append(f"  - e.g. {tok_example[g]}")
    digest = "\n".join(L) + "\n"

    os.makedirs("data", exist_ok=True)
    with open(OUT_MD, "w", encoding="utf-8") as fh:
        fh.write(digest)
    print(f"lexicon_gaps: {uncovered}/{prompted} sessions uncovered, "
          f"{len(picked)} recurring tokens -> {OUT_MD}", file=sys.stderr)
    print(digest)


if __name__ == "__main__":
    main()
