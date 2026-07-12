"""Shared helpers for the vpn_provision pipeline (icehost 3x-ui panel).

Secrets are read from the project-root .env (gitignored) so they never appear as
tool arguments in the zymi event log. Only the client name flows through argv.
"""
import os
import re
import pathlib
import subprocess
import sys

# Strict: the client name is the ONLY value we interpolate into remote shell /
# python, so it must be quote-free and shell-safe. Regex-guard makes that provable.
EMAIL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def project_root() -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parent.parent


def die(msg: str, code: int = 2):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def load_env() -> dict:
    """Load project-root .env into os.environ (without overriding real env), then
    return the resolved icehost/3x-ui config. Fails loud if a required secret is
    missing so the pipeline never runs half-configured."""
    env_path = project_root() / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

    cfg = {
        "ssh": os.environ.get("ICEHOST_SSH", "icehost"),
        "token": os.environ.get("XUI_TOKEN", ""),
        "panel_path": os.environ.get("XUI_PANEL_PATH", ""),
        "port": os.environ.get("XUI_PORT", "6063"),
        "inbound_id": os.environ.get("XUI_INBOUND_ID", "2"),
        "host": os.environ.get("XUI_HOST", ""),  # public address for the vless link
    }
    missing = [n for n in ("token", "panel_path") if not cfg[n]]
    if missing:
        die("missing required secrets in .env: "
            + ", ".join("XUI_" + m.upper() for m in missing)
            + " — copy .env.example to .env and fill it in")
    try:
        int(cfg["inbound_id"])
    except ValueError:
        die(f"XUI_INBOUND_ID must be an integer, got {cfg['inbound_id']!r}")
    return cfg


def validate_email(email: str):
    if not EMAIL_RE.match(email):
        die(f"invalid client name {email!r} — allowed: letters, digits, . _ - (1-64 chars)")


def ssh(cfg: dict, remote_cmd: str, timeout: int = 40, check: bool = True) -> subprocess.CompletedProcess:
    """Run one shell string on the icehost server over ssh."""
    r = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=15", cfg["ssh"], remote_cmd],
        capture_output=True, text=True, timeout=timeout,
    )
    if check and r.returncode != 0:
        die(f"ssh failed (rc={r.returncode}): {(r.stderr or r.stdout).strip()[:300]}")
    return r


def panel_ping(cfg: dict) -> str:
    """Read-only authed GET against the panel API; returns the HTTP status as a
    string. Run in preflight so a bad token / panel path / port fails loud BEFORE
    the approval-gated mutating step (the empty-Bearer 404 that bit us on run 1)."""
    base = f"https://127.0.0.1:{cfg['port']}/{cfg['panel_path']}/panel/api"
    cmd = (
        f"XUI_TOKEN={cfg['token']}; "
        f"curl -sk -m 15 -o /dev/null -w '%{{http_code}}' "
        f'-H "Authorization: Bearer $XUI_TOKEN" '
        f"'{base}/inbounds/list'"
    )
    return ssh(cfg, cmd).stdout.strip()


def client_exists(cfg: dict, email: str) -> bool:
    """Read-only dup check against the x-ui sqlite db (opened read-only, uri mode)."""
    py = (
        "python3 - <<'PY'\n"
        "import sqlite3\n"
        "c=sqlite3.connect('file:/etc/x-ui/x-ui.db?mode=ro',uri=True)\n"
        f"n=c.execute('select count(*) from clients where email=?',('{email}',)).fetchone()[0]\n"
        "print('EXISTS' if n else 'FREE')\n"
        "PY"
    )
    r = ssh(cfg, py)
    if "EXISTS" in r.stdout:
        return True
    if "FREE" in r.stdout:
        return False
    die(f"could not determine client state: {r.stdout.strip()} {r.stderr.strip()}")
