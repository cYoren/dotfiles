#!/usr/bin/env python3
"""Add GPT-6.3 Astra to the five existing OpenCode Codex providers."""

import json
import os
import shutil
from pathlib import Path


def main():
    path = Path.home() / ".config/opencode/opencode.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    for number in range(1, 6):
        account = f"{number}-codex"
        provider = config["provider"][account]
        models = provider["models"]
        model = models.get("gpt-6.3-astra")
        if model is None:
            model = models["gpt-6.2-astra"]
        model["name"] = f"{number}-codex · GPT-6.3 Astra"
        model.setdefault("options", {})["reasoningEffort"] = "medium"
        models["gpt-6.3-astra"] = model
        for old in ("gpt-6.2-astra", "gpt-6.2-sol"):
            models.pop(old, None)
            for key in ("model", "small_model"):
                if config.get(key) == f"{account}/{old}":
                    config[key] = f"{account}/gpt-6.3-astra"

    backup = path.with_name("opencode.json.before-codex-63-astra")
    if not backup.exists():
        shutil.copy2(path, backup)
    temporary = path.with_name("opencode.json.codex-astra.tmp")
    try:
        temporary.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.chmod(temporary, path.stat().st_mode & 0o777)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
