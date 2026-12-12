#!/usr/bin/env python3
"""Preview or replace stale OpenCode defaults without copying provider credentials."""

import argparse
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--model', required=True)
    parser.add_argument('--small-model', required=True)
    parser.add_argument('--replace', required=True, help='Only change defaults with this exact value')
    args = parser.parse_args()
    path = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'opencode/opencode.json'
    path = path.resolve(strict=True)
    original = path.read_bytes()
    config = json.loads(original)
    for key, target in [('model', args.model), ('small_model', args.small_model)]:
        if config.get(key) != args.replace:
            continue
        provider, _, model = target.partition('/')
        if (provider in config.get('disabled_providers', []) or
                model not in config['provider'].get(provider, {}).get('models', {})):
            parser.error(f'Unavailable configured model: {target}')
        print(f'{key}: {args.replace} -> {target}')
        config[key] = target
    if not args.apply or config == json.loads(original):
        return
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write((json.dumps(config, ensure_ascii=False, indent=2) + '\n').encode())
    pending = Path(tmp.name)
    try:
        if path.read_bytes() != original:
            raise SystemExit('Configuration changed during update; retry.')
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
