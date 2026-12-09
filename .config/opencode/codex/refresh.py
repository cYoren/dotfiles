#!/usr/bin/env python3
"""Refresh the ChatGPT access tokens used by the opencode codex-* providers.

Codex CLI keeps a rotating OAuth refresh token in ~/.codex/auth.json. The
opencode providers in opencode.json read a static bearer token from
~/.config/opencode/codex/<n>.token, which has no way to refresh itself: once
the backend invalidates it, every codex-<n> model fails until someone logs in
again by hand.

This script refreshes through the Codex OAuth client, writes the rotated
refresh token back to auth.json (so the Codex CLI keeps working), and rewrites
every slot in meta.json whose account matches. Run it from the systemd timer
codex-token-refresh.timer, or by hand:

    refresh.py            refresh if the token expires within an hour
    refresh.py --force    refresh now
    refresh.py --verify   also send one real request per slot
"""

from __future__ import annotations

import argparse
import base64
import fcntl
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

HOME = os.path.expanduser("~")
AUTH_PATH = os.path.join(HOME, ".codex", "auth.json")
AUTH_LOCK = os.path.join(HOME, ".codex", "auth.json.lock")
CODEX_DIR = os.path.join(HOME, ".config", "opencode", "codex")
META_PATH = os.path.join(CODEX_DIR, "meta.json")
STATUS_PATH = os.path.join(CODEX_DIR, "refresh-status.json")

TOKEN_URL = "https://auth.openai.com/oauth/token"
CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
SCOPE = "openid profile email offline_access"
REFRESH_MARGIN = 3600
BACKEND = "https://chatgpt.com/backend-api/codex/responses"


def log(msg: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"{stamp} {msg}", flush=True)


def jwt_claims(token: str) -> dict:
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))


def read_json(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write_json_atomic(path: str, data: dict, mode: int = 0o600) -> None:
    directory = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
            fh.write("\n")
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_secret(path: str, value: str) -> None:
    directory = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-", suffix=".token")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(value)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def token_expiry(access_token: str) -> int:
    try:
        return int(jwt_claims(access_token)["exp"])
    except Exception:
        return 0


def refresh_tokens(refresh_token: str) -> dict:
    body = urllib.parse.urlencode(
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": CLIENT_ID,
            "scope": SCOPE,
        }
    ).encode()
    req = urllib.request.Request(
        TOKEN_URL,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def verify(access_token: str, account_id: str) -> str:
    payload = json.dumps(
        {
            "model": "gpt-6.2-sol",
            "instructions": "Reply with one word.",
            "input": [
                {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "ok"}],
                }
            ],
            "stream": True,
            "store": False,
        }
    ).encode()
    req = urllib.request.Request(
        BACKEND,
        data=payload,
        headers={
            "Authorization": f"Bearer {access_token}",
            "chatgpt-account-id": account_id,
            "originator": "codex_cli_rs",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "OpenAI-Beta": "responses=experimental",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            for raw in resp:
                if b"response.completed" in raw:
                    return "ok"
            return f"http {resp.status} without response.completed"
    except urllib.error.HTTPError as exc:
        detail = exc.read(300).decode("utf-8", "replace").strip()
        return f"http {exc.code}: {detail}"


def sync_slots(access_token: str, account_id: str) -> list[str]:
    meta = read_json(META_PATH)
    exp = token_expiry(access_token)
    updated = []
    for slot, entry in sorted(meta.items()):
        path = entry.get("token") or os.path.join(CODEX_DIR, f"{slot}.token")
        if not os.path.abspath(path).startswith(CODEX_DIR + os.sep):
            continue
        if entry.get("account") not in (None, account_id):
            log(f"slot {slot}: account {entry['account']} != {account_id}, skipped")
            continue
        write_secret(path, access_token)
        entry["account"] = account_id
        entry["exp"] = exp
        entry["token"] = path
        updated.append(slot)
    write_json_atomic(META_PATH, meta, mode=0o644)
    return updated


def record(status: dict) -> None:
    try:
        write_json_atomic(STATUS_PATH, status, mode=0o644)
    except OSError as exc:
        log(f"could not write {STATUS_PATH}: {exc}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="refresh even if not near expiry")
    parser.add_argument("--verify", action="store_true", help="send one real request per slot")
    args = parser.parse_args()

    started = time.time()
    lock_fh = open(AUTH_LOCK, "a+")
    fcntl.flock(lock_fh, fcntl.LOCK_EX)

    try:
        auth = read_json(AUTH_PATH)
        tokens = auth.get("tokens") or {}
        access = tokens.get("access_token", "")
        refresh = tokens.get("refresh_token", "")
        account_id = tokens.get("account_id", "")

        if not refresh:
            log("no refresh token in auth.json; run: codex login --device-auth")
            record(
                {
                    "last_run": datetime.now(timezone.utc).isoformat(),
                    "ok": False,
                    "error": "no refresh token in auth.json",
                    "action_required": "codex login --device-auth",
                }
            )
            return 2

        exp = token_expiry(access)
        remaining = exp - int(time.time())
        if not args.force and remaining > REFRESH_MARGIN:
            log(f"token valid for {remaining // 60} min, no refresh needed")
            slots = sync_slots(access, account_id)
        else:
            log(f"refreshing (token expires in {remaining // 60} min)")
            try:
                payload = refresh_tokens(refresh)
            except urllib.error.HTTPError as exc:
                detail = exc.read(400).decode("utf-8", "replace").strip()
                log(f"refresh failed: http {exc.code} {detail}")
                action = (
                    "codex login --device-auth"
                    if exc.code in (400, 401, 403)
                    else "retry later"
                )
                record(
                    {
                        "last_run": datetime.now(timezone.utc).isoformat(),
                        "ok": False,
                        "error": f"http {exc.code}: {detail}",
                        "action_required": action,
                    }
                )
                return 2

            access = payload.get("access_token") or ""
            if not access:
                log("refresh response had no access_token")
                record(
                    {
                        "last_run": datetime.now(timezone.utc).isoformat(),
                        "ok": False,
                        "error": "refresh response had no access_token",
                        "action_required": "codex login --device-auth",
                    }
                )
                return 2

            tokens["access_token"] = access
            # The refresh token rotates: drop the new one into auth.json before
            # anything else, or the Codex CLI is left holding a dead value.
            if payload.get("refresh_token"):
                tokens["refresh_token"] = payload["refresh_token"]
            if payload.get("id_token"):
                tokens["id_token"] = payload["id_token"]
            auth["tokens"] = tokens
            auth["last_refresh"] = datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%S.%fZ"
            )
            write_json_atomic(AUTH_PATH, auth)
            log(f"auth.json updated, token valid for {(token_expiry(access) - int(time.time())) // 60} min")
            slots = sync_slots(access, account_id)

        status = {
            "last_run": datetime.now(timezone.utc).isoformat(),
            "ok": True,
            "refreshed": bool(args.force or remaining <= REFRESH_MARGIN),
            "expires": datetime.fromtimestamp(token_expiry(access), timezone.utc).isoformat(),
            "account": account_id,
            "slots": slots,
            "duration_ms": int((time.time() - started) * 1000),
        }
        log(f"slots updated: {', '.join(slots) or 'none'}")

        if args.verify:
            results = {}
            for slot in slots:
                path = os.path.join(CODEX_DIR, f"{slot}.token")
                with open(path, encoding="utf-8") as fh:
                    results[slot] = verify(fh.read().strip(), account_id)
                log(f"slot {slot}: {results[slot]}")
            status["verify"] = results
            status["ok"] = all(v == "ok" for v in results.values())

        record(status)
        return 0 if status["ok"] else 1
    finally:
        fcntl.flock(lock_fh, fcntl.LOCK_UN)
        lock_fh.close()


if __name__ == "__main__":
    sys.exit(main())
