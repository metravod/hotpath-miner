#!/usr/bin/env python3
"""Add one xray client to the icehost 3x-ui inbound — the converged vpn-provision
procedure distilled from 5 sessions.

Converged path (session 76323e68, the clean run): the 3x-ui **panel API**
`panel/api/clients/add`. Dead-ends deliberately NOT reproduced: the `addClient`
endpoint (404), and direct sqlite INSERTs into clients/client_inbounds/settings
(session 58f3808f — "database is locked", phantom clients, x-ui stop/start
snapping the ssh channel, manual reverts).

Sequence: dup-guard -> db backup -> API add -> restart xray -> LOUD verify the new
UUID is in the live config (non-zero exit if not, so the pipeline halts instead of
lying). Mutates production; gated with requires_approval + no_resume at the tool.
"""
import json
import secrets
import sys
import time
import uuid

from xui_common import load_env, validate_email, ssh, client_exists, die


def main():
    if len(sys.argv) != 2:
        die("usage: vpn_add_client.py <email>")
    email = sys.argv[1]
    validate_email(email)
    cfg = load_env()

    uid = str(uuid.uuid4())          # lowercase uuid4, as in every source session
    sub = secrets.token_hex(8)       # 16-char subId
    inbound_id = int(cfg["inbound_id"])
    base = f"https://127.0.0.1:{cfg['port']}/{cfg['panel_path']}/panel/api"

    # dup-guard again in case preflight was skipped or state changed under us
    if client_exists(cfg, email):
        die(f"client {email!r} already exists — aborting", code=3)

    # backup the db before we mutate + restart (cheap insurance, kept from the sessions)
    ts = time.strftime("%Y%m%d-%H%M%S")
    ssh(cfg, f"cp /etc/x-ui/x-ui.db /etc/x-ui/x-ui.db.bak-{ts}")
    print(f"backup: /etc/x-ui/x-ui.db.bak-{ts}")

    # add the client via the panel API. The token is set as its own shell
    # statement (NOT a `VAR=x curl` prefix — that expands $XUI_TOKEN before the
    # assignment takes effect, sending an empty Bearer and getting a 404). It
    # never appears in our stdout / the zymi event log; only the client name does.
    client = {
        "email": email, "subId": sub, "id": uid,
        "password": "", "auth": "", "flow": "xtls-rprx-vision",
        "security": "auto", "totalGB": 0, "expiryTime": 0, "limitIp": 0,
        "tgId": 0, "group": "", "comment": "", "enable": True, "reset": 0,
    }
    payload = json.dumps({"client": client, "inboundIds": [inbound_id]})
    add_cmd = (
        f"XUI_TOKEN={cfg['token']}; curl -sk -m 20 -X POST '{base}/clients/add' "
        f'-H "Authorization: Bearer $XUI_TOKEN" '
        f"-H 'Content-Type: application/json' "
        f"-d '{payload}'"
    )
    r = ssh(cfg, add_cmd)
    try:
        resp = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        die(f"add: could not parse panel response: {r.stdout.strip()[:300]}")
    if not resp.get("success"):
        die(f"add failed: {resp.get('msg')!r}")
    print(f"panel add: success ({resp.get('msg')})")

    # restart xray detached, so the ssh channel dropping (a recurring snag in the
    # sessions) doesn't abort the restart.
    ssh(cfg, "setsid bash -c 'x-ui restart-xray' >/dev/null 2>&1 & echo launched", timeout=25)

    # LOUD verify, but tolerant of restart timing: POLL until BOTH the new UUID is in
    # the live config AND xray is back up, up to a deadline. A single check after a
    # fixed sleep races the restart (old xray killed, new one not up yet) and
    # false-negatives even though the client is fine — observed on the first real
    # run. Succeed as soon as both hold; only fail if the deadline passes.
    deadline = time.time() + 45
    uuid_ok = xray_ok = False
    while time.time() < deadline:
        time.sleep(3)
        chk = ssh(
            cfg,
            f"grep -q '{uid}' /usr/local/x-ui/bin/config.json && echo UUID_OK; "
            # -f (full cmdline), NOT -x: Linux truncates comm to 15 chars, so the
            # process shows as 'xray-linux-amd6' and `pgrep -x xray-linux-amd64`
            # never matches — a false negative independent of restart timing.
            f"pgrep -f xray-linux-amd64 >/dev/null && echo XRAY_OK",
            check=False,
        )
        uuid_ok = "UUID_OK" in chk.stdout
        xray_ok = "XRAY_OK" in chk.stdout
        if uuid_ok and xray_ok:
            break
    if not (uuid_ok and xray_ok):
        missing = []
        if not uuid_ok:
            missing.append(f"{uid} not in live config")
        if not xray_ok:
            missing.append("xray not running")
        die("VERIFY FAILED after restart (45s): " + "; ".join(missing), code=4)

    print(f"verify OK: {email} active in live config, xray running")
    _print_connection(cfg, email, uid, sub, inbound_id)


def _print_connection(cfg, email, uid, sub, inbound_id):
    """Best-effort: pull the inbound's reality params and print a vless:// link.
    Never fails the pipeline — the client is already added and verified."""
    py = (
        "python3 - <<'PY'\n"
        "import sqlite3, json\n"
        "c=sqlite3.connect('file:/etc/x-ui/x-ui.db?mode=ro',uri=True)\n"
        f"r=c.execute('select port, stream_settings from inbounds where id={inbound_id}').fetchone()\n"
        "ss=json.loads(r[1]); rs=ss.get('realitySettings',{}); st=rs.get('settings',{})\n"
        "print(json.dumps({'port':r[0],'pbk':st.get('publicKey',''),"
        "'fp':st.get('fingerprint','chrome'),"
        "'sni':(rs.get('serverNames') or [''])[0],"
        "'sid':next((x for x in (rs.get('shortIds') or []) if x), '')}))\n"
        "PY"
    )
    r = ssh(cfg, py, check=False)
    print(f"\n  email : {email}\n  uuid  : {uid}\n  subId : {sub}")
    try:
        p = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        print("  (could not read reality params for a link; client is active)")
        return
    host = cfg["host"]
    if not host:
        print("  (set XUI_HOST in .env to auto-print the vless:// link)")
        return
    link = (
        f"vless://{uid}@{host}:{p['port']}?type=tcp&security=reality"
        f"&pbk={p['pbk']}&fp={p['fp']}&sni={p['sni']}&sid={p['sid']}"
        f"&flow=xtls-rprx-vision#{email}"
    )
    print(f"\n  {link}")


if __name__ == "__main__":
    main()
