#!/usr/bin/env python3
"""Refresh the ChatGPT access tokens used by the opencode codex-* providers.

Codex CLI keeps a rotating OAuth refresh token in ~/.codex/auth.json. The
opencode providers in opencode.json read a static bearer token from
~/.config/opencode/codex/<n>.token, which has no way to refresh itself: once
the backend invalidates it, every codex-<n> model fails until someone logs in
again by hand.

Every slot is its own ChatGPT seat with its own Codex home. meta.json maps
each slot to that home (key "home", default ~/.codex); the home's auth.json
holds the seat's rotating refresh token. Seats in one Team workspace share the
workspace's account ID, so the account ID never decides which slot a token
belongs to: only the slot's own home does. Each home is refreshed through the
Codex OAuth client, its rotated refresh token is written back to that home's
auth.json (so the Codex CLI keeps working), and only the slots that name that
home get its access token. Sign a seat in with
`CODEX_HOME=<home> codex login --device-auth` and point its slot's "home" at
that directory. Run it from the systemd timer codex-token-refresh.timer, or
by hand:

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
DEFAULT_HOME = os.path.join(HOME, ".codex")
CODEX_DIR = os.path.join(HOME, ".config", "opencode", "codex")
META_PATH = os.path.join(CODEX_DIR, "meta.json")
STATUS_PATH = os.path.join(CODEX_DIR, "refresh-status.json")

TOKEN_URL = "https://auth.openai.com/oauth/token"
CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
SCOPE = "openid profile email offline_access"
# Larger than the timer interval (6h) plus slack, so a token never expires
# between two runs.
REFRESH_MARGIN = 8 * 3600
BACKEND = "https://chatgpt.com/backend-api/codex/responses"


def log(msg: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"{stamp} {msg}", flush=True)


def _b64json(part: str):
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def jwt_claims(token: str) -> dict:
    """Claims of a header.payload.signature JWT; ValueError for anything else."""
    parts = token.split(".")
    if len(parts) != 3 or not all(parts):
        raise ValueError("not a three-part JWT")
    header, claims = _b64json(parts[0]), _b64json(parts[1])
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise ValueError("JWT header or claims are not objects")
    return claims


def read_json(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write_atomic(path: str, text: str, mode: int) -> None:
    """Replace path with text, durably: a crash leaves the old or the new file."""
    directory = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    dir_fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def write_json_atomic(path: str, data: dict, mode: int = 0o600) -> None:
    write_atomic(path, json.dumps(data, indent=2) + "\n", mode)


def write_secret(path: str, value: str) -> None:
    write_atomic(path, value, 0o600)


def user_id(token: str) -> str:
    try:
        return jwt_claims(token).get("https://api.openai.com/auth", {}).get("chatgpt_user_id", "")
    except Exception:
        return ""


def token_expiry(access_token: str) -> int:
    """The JWT's exp, or 0 when the token is not a JWT with a plausible exp."""
    try:
        exp = jwt_claims(access_token)["exp"]
    except Exception:
        return 0
    # Within a year of now: anything later is garbage and breaks datetime.
    if isinstance(exp, bool) or not isinstance(exp, (int, float)):
        return 0
    if not 0 < exp < time.time() + 366 * 86400:
        return 0
    return int(exp)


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
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def verify(access_token: str, account_id: str) -> str:
    payload = json.dumps(
        {
            "model": "gpt-6.3-astra",
            "reasoning": {"effort": "medium"},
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
    except Exception as exc:  # timeout, DNS, reset: this slot fails, not the run
        return f"{type(exc).__name__}: {exc}"


def slot_homes(meta: dict) -> dict[str, list[str]]:
    """Group slots by the Codex home that signs them in."""
    homes: dict[str, list[str]] = {}
    for slot, entry in sorted(meta.items()):
        home = os.path.realpath(os.path.expanduser(entry.get("home") or DEFAULT_HOME))
        homes.setdefault(home, []).append(slot)
    return homes


def slot_path(meta: dict, slot: str) -> str | None:
    """The slot's token file, or None when it is outside CODEX_DIR or a symlink."""
    raw = meta[slot].get("token") or os.path.join(CODEX_DIR, f"{slot}.token")
    # Resolve the parent (symlinks and .. alike) and do all I/O on the resolved
    # path, so the checked directory is the written one.
    root = os.path.realpath(CODEX_DIR)
    parent = os.path.realpath(os.path.dirname(os.path.expanduser(raw)) or ".")
    path = os.path.join(parent, os.path.basename(raw))
    if parent != root and not parent.startswith(root + os.sep):
        log(f"slot {slot}: token path {raw} is outside {CODEX_DIR}, skipped")
        return None
    if os.path.islink(path):
        log(f"slot {slot}: token path {path} is a symlink, skipped")
        return None
    return path


def write_slot(meta: dict, slot: str, access_token: str, account_id: str) -> bool:
    entry = meta[slot]
    path = slot_path(meta, slot)
    if path is None:
        return False
    write_secret(path, access_token)
    entry["account"] = account_id
    entry["user"] = user_id(access_token)
    entry["exp"] = token_expiry(access_token)
    entry["token"] = path
    return True


def refresh_home(home: str, force: bool) -> dict:
    """Refresh one Codex home. Returns {ok, access, account, refreshed, error, action}."""
    auth_path = os.path.join(home, "auth.json")
    if not os.path.exists(auth_path):
        return {"ok": False, "error": f"no {auth_path}", "action": f"CODEX_HOME={home} codex login --device-auth"}
    lock_fh = open(os.path.join(home, "auth.json.lock"), "a+")
    fcntl.flock(lock_fh, fcntl.LOCK_EX)
    try:
        auth = read_json(auth_path)
        tokens = auth.get("tokens") or {}
        access = tokens.get("access_token", "")
        refresh = tokens.get("refresh_token", "")
        account_id = tokens.get("account_id", "")
        relogin = f"CODEX_HOME={home} codex login --device-auth"
        if not refresh:
            return {"ok": False, "error": "no refresh token in auth.json", "action": relogin}

        remaining = token_expiry(access) - int(time.time())
        if not force and remaining > REFRESH_MARGIN:
            log(f"{home}: token valid for {remaining // 60} min, no refresh needed")
            return {"ok": True, "access": access, "account": account_id, "refreshed": False}

        log(f"{home}: refreshing (token expires in {remaining // 60} min)")
        try:
            payload = refresh_tokens(refresh)
        except urllib.error.HTTPError as exc:
            detail = exc.read(400).decode("utf-8", "replace").strip()
            action = relogin if exc.code in (400, 401, 403) else "retry later"
            return {"ok": False, "error": f"http {exc.code}: {detail}", "action": action}
        except (urllib.error.URLError, OSError, ValueError) as exc:
            # DNS, connection, timeout or a garbled body: this seat fails, the
            # others still run, and the next timer run retries.
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "action": "retry later"}

        access = payload.get("access_token") or ""
        # A usable token is a JWT whose exp lies in the future; anything else
        # (missing, garbled, no exp, expired) must not reach a slot or auth.json.
        problem = None
        if not access:
            problem = "refresh response had no access_token"
        elif token_expiry(access) <= int(time.time()):
            problem = "refresh response had a malformed access_token"
        else:
            tokens["access_token"] = access
        # The refresh token rotates: drop the new one into auth.json even when
        # the access token is bad, or the old value is dead and the seat with it.
        if payload.get("refresh_token"):
            tokens["refresh_token"] = payload["refresh_token"]
        if payload.get("id_token"):
            tokens["id_token"] = payload["id_token"]
        auth["tokens"] = tokens
        auth["last_refresh"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        write_json_atomic(auth_path, auth)
        if problem:
            return {"ok": False, "error": problem, "action": "retry later"}
        log(f"{home}: auth.json updated, token valid for {(token_expiry(access) - int(time.time())) // 60} min")
        return {"ok": True, "access": access, "account": account_id, "refreshed": True}
    finally:
        fcntl.flock(lock_fh, fcntl.LOCK_UN)
        lock_fh.close()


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
    if not os.path.exists(META_PATH):
        log(f"no {META_PATH}: nothing to refresh (see README, The Codex tokens)")
        return 0
    # ponytail: one lock for the whole run, so two runs never interleave the
    # home refresh, the slot writes and the meta.json write.
    run_lock = open(os.path.join(CODEX_DIR, "refresh.lock"), "a+")
    fcntl.flock(run_lock, fcntl.LOCK_EX)
    meta = read_json(META_PATH)
    slots: dict[str, dict] = {}
    seen_users: dict[str, str] = {}
    warnings: list[str] = []

    for home, members in slot_homes(meta).items():
        if len(members) > 1:
            warnings.append(f"slots {', '.join(members)} share {home}: one seat, one quota")
        try:
            result = refresh_home(home, args.force)
        except Exception as exc:  # one broken home must not stop the others
            result = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "action": "inspect auth.json"}
        if not result["ok"]:
            # Leave the slot's old token alone: copying another seat's token in
            # would make two slots one seat without anyone noticing. Still keep
            # the old file private.
            log(f"{home}: {result['error']}; run: {result['action']}")
            for slot in members:
                path = slot_path(meta, slot)
                if path:
                    try:  # O_NOFOLLOW + fchmod: no symlink race, no crash on a missing file
                        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
                        try:
                            os.fchmod(fd, 0o600)
                        finally:
                            os.close(fd)
                    except OSError:
                        pass
                slots[slot] = {"ok": False, "home": home, "error": result["error"], "action_required": result["action"]}
            continue
        user = user_id(result["access"])
        if user and user in seen_users and seen_users[user] != home:
            warnings.append(f"{home} and {seen_users[user]} are signed in as the same user: one seat, one quota")
        seen_users.setdefault(user, home)
        for slot in members:
            try:
                written = write_slot(meta, slot, result["access"], result["account"])
            except Exception as exc:
                log(f"slot {slot}: {type(exc).__name__}: {exc}")
                written = False
            slots[slot] = {
                "ok": written,
                "home": home,
                "refreshed": result["refreshed"],
                "expires": datetime.fromtimestamp(token_expiry(result["access"]), timezone.utc).isoformat(),
            }
    write_json_atomic(META_PATH, meta, mode=0o644)
    for warning in warnings:
        log(f"warning: {warning}")

    if args.verify:
        for slot, info in slots.items():
            if not info["ok"]:
                continue
            with open(meta[slot]["token"], encoding="utf-8") as fh:
                info["verify"] = verify(fh.read().strip(), meta[slot]["account"])
            info["ok"] = info["verify"] == "ok"
            log(f"slot {slot}: {info['verify']}")

    status = {
        "last_run": datetime.now(timezone.utc).isoformat(),
        "ok": all(info["ok"] for info in slots.values()),
        "slots": slots,
        "warnings": warnings,
        "duration_ms": int((time.time() - started) * 1000),
    }
    log("slots ok: " + (", ".join(s for s, i in slots.items() if i["ok"]) or "none"))
    record(status)
    if any(not info["ok"] for info in slots.values()):
        return 2 if not any(info["ok"] for info in slots.values()) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
