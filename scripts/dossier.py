#!/usr/bin/env python3
"""dossier: the deterministic half of promote.

Given a candidate (from the last miner run), assemble the raw material an agent
needs to distil the CORRECT procedure out of the chaos: for each session behind
the candidate, the ordered trajectory of user messages (outcome anchors) and the
full shell commands (heredocs included) plus a short tail of each result.

    python3 scripts/dossier.py vpn-provision
    python3 scripts/dossier.py "ssh-key + sshd-harden"

It does NOT judge what worked — that is the agent's job (see the promote-hotpath
skill). It only grounds that judgement so the agent reads real history, not vibes.
"""
import json, glob, os, sys, re

try:  # Windows: piped stdout defaults to the locale code page; we emit UTF-8
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass


ROOT = os.path.expanduser("~/.claude/projects")
CLASSIFIED = "data/classified.json"
CMD_CAP = 1600      # heredocs carry the recipe — keep them, but bound
RESULT_CAP = 240    # just enough of a result to smell success/failure


def find_candidate(selector):
    data = json.load(open(CLASSIFIED, encoding="utf-8"))
    rows = data["compilable"] + data["judgment"]
    sel = selector.lower()
    matches = [r for r in rows if sel in r["key"].lower() or sel in r.get("label", "").lower()]
    if not matches:
        keys = [r.get("label", r["key"]) for r in data["compilable"][:15]]
        sys.exit(f"no candidate matches {selector!r}. compilable:\n  - " + "\n  - ".join(keys))
    if len(matches) > 1:
        matches.sort(key=lambda r: -r["sessions"])
        print(f"# {len(matches)} candidates match {selector!r}; using the broadest:",
              file=sys.stderr)
        for m in matches:
            print(f"#   {m.get('label', m['key'])}  ({m['sessions']} sess)", file=sys.stderr)
    return matches[0]


def transcript_for(sid):
    hits = glob.glob(f"{ROOT}/**/{sid}*.jsonl", recursive=True) + glob.glob(f"{ROOT}/{sid}*.jsonl")
    return hits[0] if hits else None


def clip(s, n):
    s = s.strip()
    return s if len(s) <= n else s[: n - 20] + f" …[+{len(s) - n} chars]"


def user_text(msg):
    c = msg.get("content")
    if isinstance(c, str):
        t = c
    elif isinstance(c, list):
        t = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    else:
        return None
    t = t.strip().replace("\n", " ")
    if not t or t.startswith("<") or "tool_result" in t or "caveat" in t.lower():
        return None
    return t


def result_tail(msg):
    c = msg.get("content")
    if not isinstance(c, list):
        return None
    for b in c:
        if isinstance(b, dict) and b.get("type") == "tool_result":
            rc = b.get("content")
            if isinstance(rc, list):
                rc = " ".join(x.get("text", "") for x in rc if isinstance(x, dict))
            rc = re.sub(r"<system-reminder>.*?</system-reminder>", "", str(rc), flags=re.S)
            rc = rc.strip()
            return rc or None
    return None


def dump_session(sid):
    f = transcript_for(sid)
    if not f:
        print(f"  (transcript {sid} not found)")
        return
    lines = []
    for line in open(f, encoding="utf-8", errors="ignore"):
        try:
            o = json.loads(line)
        except Exception:
            continue
        msg = o.get("message") or {}
        role = msg.get("role")
        if role == "user":
            ut = user_text(msg)
            if ut:
                lines.append(("USER", ut))
                continue
            rt = result_tail(msg)
            if rt:
                lines.append(("  →", clip(rt.replace("\n", " "), RESULT_CAP)))
            continue
        content = msg.get("content")
        if isinstance(content, list):
            for b in content:
                if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "Bash":
                    cmd = (b.get("input") or {}).get("command", "")
                    if cmd:
                        lines.append(("$", clip(cmd, CMD_CAP)))
    for tag, txt in lines:
        if tag == "USER":
            print(f"\n  USER ▶ {txt}")
        elif tag == "$":
            print(f"  $ {txt}")
        else:
            print(f"    → {txt}")


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: dossier.py <candidate-selector>   e.g. vpn-provision")
    cand = find_candidate(" ".join(sys.argv[1:]))
    skeys = cand.get("session_keys", [])
    print(f"# DOSSIER for candidate: {cand.get('label', cand['key'])}")
    print(f"# verdict={cand['verdict']}  sessions={cand['sessions']}  projects={cand['projects']}")
    print(f"# {cand['rationale']}")
    print(f"# {len(skeys)} source sessions. Distil the CONVERGED procedure: anchor on")
    print(f"# success (USER ▶ confirms it worked), walk back, DROP dead-ends/reverts.\n")
    seen = set()
    for sk in skeys:
        sid = sk.split(":")[-1]
        if sid in seen:
            continue
        seen.add(sid)
        print(f"\n{'=' * 66}\n## session {sk}\n{'=' * 66}")
        dump_session(sid)


if __name__ == "__main__":
    main()
