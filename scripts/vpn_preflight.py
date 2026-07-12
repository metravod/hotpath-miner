#!/usr/bin/env python3
"""Preflight for the vpn_provision pipeline.

Verifies the icehost server is reachable and the requested client name is free.
Exits non-zero (halting the pipeline) on a duplicate, so the approval-gated add
step is never reached for a client that already exists — the idempotency guard
distilled from the source sessions ("EXISTS already, aborting").
"""
import sys

from xui_common import load_env, validate_email, ssh, panel_ping, client_exists, die


def main():
    if len(sys.argv) != 2:
        die("usage: vpn_preflight.py <email>")
    email = sys.argv[1]
    validate_email(email)
    cfg = load_env()

    r = ssh(cfg, "echo OK", timeout=25)
    if "OK" not in r.stdout:
        die("icehost unreachable")

    code = panel_ping(cfg)
    if code != "200":
        die(f"panel auth/path check failed (HTTP {code}) — verify XUI_TOKEN / "
            f"XUI_PANEL_PATH / XUI_PORT in .env", code=5)

    if client_exists(cfg, email):
        die(f"client {email!r} already exists on icehost — nothing to do (idempotent stop)", code=3)

    print(f"preflight OK: icehost reachable, {email!r} is free — safe to add")


if __name__ == "__main__":
    main()
