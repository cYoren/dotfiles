#!/usr/bin/env python3
"""Offline check for refresh.py: each slot gets only its own home's token.

Runs refresh.py against a throwaway HOME with unexpired fake tokens, so no
network call is made. Usage: python3 test_refresh.py
"""
import base64, json, os, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))


def jwt(user: str) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    claims = {"exp": int(time.time()) + 86400, "https://api.openai.com/auth": {"chatgpt_user_id": user}}
    return enc({"alg": "none"}) + "." + enc(claims) + ".x"


with tempfile.TemporaryDirectory() as home:
    codex_dir = os.path.join(home, ".config", "opencode", "codex")
    os.makedirs(codex_dir)
    tokens = {}
    for name, user in [(".codex", "seat-4"), ("seat1", "seat-1"), ("dup", "seat-4")]:
        os.makedirs(os.path.join(home, name))
        tokens[name] = jwt(user)
        auth = {"tokens": {"access_token": tokens[name], "refresh_token": "r", "account_id": "same-workspace"}}
        json.dump(auth, open(os.path.join(home, name, "auth.json"), "w"))
    meta = {
        "1": {"home": os.path.join(home, "seat1")},
        "2": {"home": os.path.join(home, "not-signed-in")},
        "3": {"home": os.path.join(home, "dup")},
        "4": {},
    }
    json.dump(meta, open(os.path.join(codex_dir, "meta.json"), "w"))
    open(os.path.join(codex_dir, "2.token"), "w").write("OLD")
    os.chmod(os.path.join(codex_dir, "2.token"), 0o644)

    env = dict(os.environ, HOME=home)
    run = subprocess.run([sys.executable, "-I", os.path.join(HERE, "refresh.py")], env=env, capture_output=True, text=True)
    read = lambda slot: open(os.path.join(codex_dir, f"{slot}.token")).read()
    status = json.load(open(os.path.join(codex_dir, "refresh-status.json")))

    assert run.returncode == 1, run.stdout + run.stderr
    assert read(1) == tokens["seat1"]
    assert read(2) == "OLD", "a slot with no login must keep its token, never borrow another seat's"
    assert read(3) == tokens["dup"]
    assert read(4) == tokens[".codex"]
    assert not status["slots"]["2"]["ok"]
    assert any("same user" in w for w in status["warnings"]), status["warnings"]
    for slot in (1, 2, 3, 4):
        mode = os.stat(os.path.join(codex_dir, f"{slot}.token")).st_mode & 0o777
        assert mode == 0o600, f"slot {slot} token is {oct(mode)}"

    # A token path that is a symlink is never written through.
    target = os.path.join(home, "elsewhere")
    open(target, "w").write("KEEP")
    os.unlink(os.path.join(codex_dir, "1.token"))
    os.symlink(target, os.path.join(codex_dir, "1.token"))
    subprocess.run([sys.executable, "-I", os.path.join(HERE, "refresh.py")], env=env, capture_output=True, text=True)
    assert open(target).read() == "KEEP"
    assert not json.load(open(os.path.join(codex_dir, "refresh-status.json")))["slots"]["1"]["ok"]

    # A symlinked directory inside CODEX_DIR cannot lead a write outside it.
    outside = os.path.join(home, "outside")
    os.makedirs(outside)
    os.symlink(outside, os.path.join(codex_dir, "linkdir"))
    meta = json.load(open(os.path.join(codex_dir, "meta.json")))
    meta["3"]["token"] = os.path.join(codex_dir, "linkdir", "3.token")
    json.dump(meta, open(os.path.join(codex_dir, "meta.json"), "w"))
    subprocess.run([sys.executable, "-I", os.path.join(HERE, "refresh.py")], env=env, capture_output=True, text=True)
    assert os.listdir(outside) == [], os.listdir(outside)
    assert not json.load(open(os.path.join(codex_dir, "refresh-status.json")))["slots"]["3"]["ok"]

    # No meta.json: a fresh restore exits quietly.
    os.unlink(os.path.join(codex_dir, "meta.json"))
    run = subprocess.run([sys.executable, "-I", os.path.join(HERE, "refresh.py")], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr

# Token shape: only a three-part JWT with a plausible exp counts.
sys.path.insert(0, HERE)
import refresh  # noqa: E402

enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
good = enc({"alg": "none"}) + "." + enc({"exp": int(time.time()) + 3600}) + ".x"
assert refresh.token_expiry(good) > time.time()
for bad in [
    "garbage",
    "a." + enc({"exp": int(time.time()) + 3600}) + ".x",                     # header is not JSON
    enc({"alg": "none"}) + "." + enc({"exp": int(time.time()) + 3600}),       # two parts
    enc({"alg": "none"}) + "." + enc([1]) + ".x",                             # claims not an object
    enc({"alg": "none"}) + "." + enc({"exp": True}) + ".x",                   # bool exp
    enc({"alg": "none"}) + "." + enc({"exp": 10**15}) + ".x",                 # absurd future
]:
    assert refresh.token_expiry(bad) == 0, bad

# A ".." path whose resolved parent is outside CODEX_DIR is refused.
with tempfile.TemporaryDirectory() as root:
    refresh.CODEX_DIR = os.path.join(root, "codex")
    os.makedirs(os.path.join(refresh.CODEX_DIR, "sub"))
    escape = os.path.join(refresh.CODEX_DIR, "sub", "..", "..", "1.token")
    assert refresh.slot_path({"1": {"token": escape}}, "1") is None
    inside = os.path.join(refresh.CODEX_DIR, "sub", "..", "1.token")
    assert refresh.slot_path({"1": {"token": inside}}, "1") == os.path.join(os.path.realpath(refresh.CODEX_DIR), "1.token")

# A bad access token in the refresh response: the rotated refresh token is
# still saved, the old access token stays, and the home reports failure.
with tempfile.TemporaryDirectory() as home:
    expired = enc({"alg": "none"}) + "." + enc({"exp": int(time.time()) - 60}) + ".x"
    json.dump({"tokens": {"access_token": expired, "refresh_token": "old"}}, open(os.path.join(home, "auth.json"), "w"))
    for response in ({"refresh_token": "new"}, {"refresh_token": "new", "access_token": "garbage"}):
        refresh.refresh_tokens = lambda _r, response=response: response
        result = refresh.refresh_home(home, force=True)
        saved = json.load(open(os.path.join(home, "auth.json")))["tokens"]
        assert not result["ok"] and saved["refresh_token"] == "new" and saved["access_token"] == expired, (result, saved)
print("ok")
