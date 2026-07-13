#!/usr/bin/env python3
"""scan: read every Claude Code session transcript under ROOT and extract,
per session, the ordered skeleton of *meaningful* shell verbs plus the user
prompts. Pure parsing — no judgement, no LLM. Writes data/records.json.
"""
import json, glob, os, re, sys, datetime

ROOT = os.path.expanduser(os.environ.get("HPM_ROOT", "~/.claude/projects"))
OUT = "data/records.json"

# Generic plumbing verbs carry no "what was being done" signal — drop them so
# the sequence miner sees the action skeleton, not grep/cd noise.
NOISE = {
    "cd","ls","cat","grep","sed","find","head","tail","echo","mkdir","rm","pwd",
    "which","chmod","cp","mv","touch","wc","sort","uniq","awk","printf","export",
    "source","set","for","while","until","if","then","fi","do","done","sleep",
    "stat","diff","true","else","read","tee","xargs","basename","dirname","env",
}
# Commands whose first sub-token is the real action ("git push", "cargo test").
MULTI = {
    "git","cargo","zymi","uv","gh","maturin","pip","python","python3","npm",
    "node","pnpm","yarn","docker","make","pytest","ruff","poetry","brew",
    "kubectl","terraform","helm","aws","gcloud","az","fly","flyctl","wrangler",
    "vercel","netlify","heroku","supabase","go","bun","deno","dotnet","gradle",
    "mvn","rails","bundle","flutter","composer","mix",
}

# Deep scan: work often hides INSIDE a heredoc / `ssh host '...'` / `bash -s`,
# so the outer verb is just `ssh` and the real action is invisible to the
# sequence miner. Tag the command body by substring → an infra co-occurrence
# signal that surfaces things like server-prep that outer-verb scan misses.
# NB: adding entries is safe; renaming an existing TAG changes deep{...}
# candidate keys and resets their state/promoted tracking.
DEEP = {
    "ssh-keygen":"ssh-key", "sshpass":"ssh-key", "authorized_keys":"ssh-key",
    "PasswordAuthentication":"sshd-harden", "PermitRootLogin":"sshd-harden",
    "sshd_config":"sshd-harden",
    "ufw":"firewall", "iptables":"firewall", "nftables":"firewall",
    "fail2ban":"firewall",
    "apt-get install":"pkg-install", "apt install":"pkg-install",
    "DEBIAN_FRONTEND":"pkg-install", "dnf install":"pkg-install",
    "yum install":"pkg-install",
    "systemctl":"systemd", "journalctl":"systemd",
    "x-ui":"xui", "3x-ui":"xui", "xray":"xui",
    "x25519":"reality-key", "realitySettings":"reality-key",
    "wireguard":"vpn", "wg-quick":"vpn", "tailscale":"vpn", "openvpn":"vpn",
    "certbot":"tls", "acme.sh":"tls", "letsencrypt":"tls",
    "nginx":"web", "caddy":"web", "apache2":"web", "traefik":"web",
    "growpart":"disk", "resize2fs":"disk", "mkfs":"disk", "fstab":"disk",
    "swapon":"disk",
    "useradd":"user", "usermod":"user", "adduser":"user",
    "docker run":"container", "docker compose":"container",
    "docker-compose":"container", "podman":"container",
    "pg_dump":"db-backup", "pg_restore":"db-backup", "mysqldump":"db-backup",
    "crontab":"cron", "/etc/cron":"cron",
    "restic":"backup", "rclone":"backup", "borgmatic":"backup",
    "kubeadm":"k8s", "k3s":"k8s",
}


def deep_tags(cmd: str):
    return {cat for needle, cat in DEEP.items() if needle in cmd}


def norm(cmd: str):
    c = cmd.strip()
    c = re.sub(r"^rtk\s+", "", c)
    c = re.sub(r"^proxy\s+", "", c)  # `rtk proxy <cmd>` -> the real <cmd>
    # peel leading `cd X &&` chains
    while True:
        m = re.match(r"^cd\s+\S+\s*&&\s*(.*)$", c, re.S)
        if not m:
            break
        c = m.group(1).strip()
    # peel leading ENV=val assignments (VITE_BASE_PATH=.. vite build)
    c = re.sub(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)+", "", c)
    seg = re.split(r"[|&;]", c)[0].strip()
    toks = seg.split()
    if not toks:
        return None
    h = toks[0]
    if h in MULTI and len(toks) > 1:
        sub = os.path.basename(toks[1]) if h in ("python", "python3") else toks[1]
        return f"{h} {sub}"
    if h in NOISE or h.startswith("-"):   # drop stray flags from split artifacts
        return None
    return os.path.basename(h)


# Best-effort secret masking (defence in depth): prompt excerpts are quoted in
# the report and the assisted-run digests, so anything that LOOKS like a
# credential is masked before it ever reaches data/. Verbs need no masking —
# norm() drops command arguments entirely.
SECRET_RE = re.compile(
    r"(-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\beyJ[A-Za-z0-9_-]{14,}\.[A-Za-z0-9_.-]{8,}"                 # JWT
    r"|\b(?:sk|pk|rk|ghp|gho|ghu|ghs|xoxb|xoxp|glpat|AKIA)[A-Za-z0-9_-]{12,}"
    r"|\b[A-Fa-f0-9]{32,}\b"                                        # long hex / SHA
    r"|(?<=[Bb]earer )[A-Za-z0-9._~+/=-]{16,}"
    r")")
KEYVAL_RE = re.compile(
    r"(?i)\b(password|passwd|пароль|token|токен|secret|api[_-]?key)(\s*[:=]\s*)\S+")


# A hand-typed slash command is a procedure invocation — signal for the verb
# skeleton, not prompt noise. Built-in CLI commands are session plumbing
# (/clear, /model…), not procedures — only custom skills carry signal.
CMD_RE = re.compile(r"<command-name>(/[\w.:-]+)</command-name>")
CMD_NOISE = {
    "/clear","/compact","/config","/cost","/doctor","/exit","/effort","/fast",
    "/help","/init","/login","/logout","/loop","/model","/resume","/rewind",
    "/status","/statusline","/theme","/vim",
}


def clean_prompt(t: str):
    t = t.strip().replace("\n", " ")
    # "<" / "[" open harness-injected machine text (XML-ish tags, serialized
    # blocks, "[Request interrupted…]", "[Image: …]"), never a typed prompt
    if (not t or t.startswith(("<", "["))
            or t.lower().startswith("caveat")
            or t.startswith("Base directory for this skill")):
        return None
    t = SECRET_RE.sub("‹redacted›", t)
    t = KEYVAL_RE.sub(r"\1\2‹redacted›", t)
    return t[:160]


# Claude Code encodes a project's absolute path with "-" separators
# ("/Users/me/dev/foo" -> "-Users-me-dev-foo"). Strip the encoded $HOME prefix
# so reports show a short project name instead of the whole path.
HOME_ENC = re.sub(r"[\\/:]", "-", os.path.expanduser("~"))


def short_project(d: str):
    if d.startswith(HOME_ENC):
        d = d[len(HOME_ENC):]
    # keep only the last path segment-ish tail: peel common container dirs
    d = d.lstrip("-")
    for prefix in ("Documents-", "dev-", "src-", "code-", "projects-", "pet-projects-", "pet_projects-"):
        if d.startswith(prefix):
            d = d[len(prefix):]
    return d or "~"


def main():
    sessions = []
    nproj = 0
    for d in sorted(os.listdir(ROOT)):
        pdir = os.path.join(ROOT, d)
        files = glob.glob(os.path.join(pdir, "*.jsonl"))
        if not files:
            continue
        nproj += 1
        proj = short_project(d)
        for f in files:
            verbs, prompts, dtags = [], [], set()
            for line in open(f, encoding="utf-8", errors="ignore"):
                line = line.strip()
                if not line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                # isMeta: harness-injected service lines under the user role;
                # isSidechain: subagent transcripts whose "user" prompts were
                # generated by the parent model — neither is the user's voice
                if o.get("isMeta") or o.get("isSidechain"):
                    continue
                msg = o.get("message") or {}
                role = msg.get("role")
                content = msg.get("content")
                if role == "user" and isinstance(content, str):
                    m = CMD_RE.search(content)
                    if m:
                        if m.group(1) not in CMD_NOISE:
                            verbs.append(m.group(1))
                        continue
                    p = clean_prompt(content)
                    if p:
                        prompts.append(p)
                if not isinstance(content, list):
                    continue
                for b in content:
                    if not isinstance(b, dict):
                        continue
                    if role == "user" and b.get("type") == "text":
                        p = clean_prompt(b.get("text", ""))
                        if p:
                            prompts.append(p)
                    if b.get("type") == "tool_use" and b.get("name") == "Bash":
                        cmd = (b.get("input") or {}).get("command", "")
                        v = norm(cmd)
                        if v:
                            verbs.append(v)
                        dtags |= deep_tags(cmd)   # peek inside heredocs / remote scripts
            if verbs or prompts:
                sessions.append({
                    "project": proj,
                    "session": os.path.basename(f)[:8],
                    "verbs": verbs,
                    "prompts": prompts,
                    "deep_tags": sorted(dtags),
                })
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump({
            "generated": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "root": ROOT,
            "projects": nproj,
            "sessions": sessions,
        }, fh)
    print(f"scan: {nproj} projects, {len(sessions)} sessions -> {OUT}", file=sys.stderr)
    print(OUT)


if __name__ == "__main__":
    main()
