#!/usr/bin/env python3
"""Apply narrowly scoped edits to installed prompts. Preview changed paths by default."""

import argparse
import sys
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--apply', action='store_true')
args = parser.parse_args()


def update(name, *edits):
    path = Path.home() / name
    if not path.is_file():
        return
    original = text = path.read_text(encoding='utf-8')
    for start, end, replacement in edits:
        if replacement and replacement in text:
            continue
        i = text.find(start)
        j = text.find(end, i + len(start)) if end and i >= 0 else i + len(start)
        if text.count(start) != 1 or j < 0:
            print(f'{name}: skipped, anchor not found once: {start[:40]!r}', file=sys.stderr)
            continue
        if end == '<!-- caveman-end -->':
            j += len(end)
        text = text[:i] + replacement + text[j:]
    if text != original:
        print(name)
        if args.apply:
            path.write_text(text, encoding='utf-8')


base = '.config/opencode/'
update(base + 'AGENTS.md',
       ('No colour stripe on a rounded card.', '\n\n',
        "Follow the product's design system. Prefer clear hierarchy over decorative stripes, eyebrows and\n"
        'badges. Use app text tokens for headings and verify 4.5:1 contrast on the rendered page.'),
       ('if Vibe is down, stop and ask.', None,
        'if Vibe is down, pause only the affected work.\nFinish independent checks and ask before changing routes.'),
       ('<!-- caveman-begin -->', '<!-- caveman-end -->',
        '## Profile scope\n\nUse compressed modes only on request. Apply model-specific settings to the selected profile only.\n'
        'For unattended work, identify an observable pass condition, check it, and report gaps. Finish\n'
        'independent work when blocked. Preserve approval gates and ask before substituting a deliverable.\n'
        'For media analysis, use native inputs only when the model and transport support them and the\n'
        'data may be sent there. Keep offline workflows, required transcripts and deterministic checks.'))
update(base + 'agents/code-simplifier.md',
       ('2. **Apply Project Standards**:', '3. **Enhance Clarity**',
        '2. **Apply Project Standards**: Use repository instructions, lint rules and nearby code. Avoid unrelated style churn.\n\n'),
       ('   - IMPORTANT: Avoid nested ternary operators', '\n', ''),
       ('4. Ensure all functionality remains unchanged', None,
        '4. Run relevant tests and type checks. If unavailable, compare representative inputs and outputs before and after. Report any unverified behavior.'))
update(base + 'skills/code-review/SKILL.md',
       ("If they didn't specify one, ask for it.", None,
        'Otherwise use the PR base or merge base with the default branch. State the range. Ask only if ambiguous.'),
       ('4. If nothing is found, ask the user where the spec is.', '\n',
        '4. If no spec is available, run only the Standards review. Report Spec as unavailable, not passed.'))
update(base + 'skills/improve-codebase-architecture/SKILL.md',
       ('Do NOT propose interfaces yet.', '\n',
        'For autonomous work, recommend the strongest candidate, sketch its interface and describe a test that would disprove the design. For an interactive review, ask which candidate to explore.'))
update(base + 'commands/antiwebslop.md',
       ("Follow the skill's own run order exactly", '\n',
        'Use project design requirements, check the affected viewports and report verified fixes or remaining defects. Skip ceremonial openings.'))
update(base + 'commands/be-ambitious.md',
       ('Name the field first,', '\n',
        'Use relevant primary sources and concrete methods. Include a measurable pass condition. Never invent sources or tools.'),
       ('Stop after the rewrite and offer to run it.', None,
        'If execution was also requested, proceed and verify it.'))
update('.codex/AGENTS.md',
       ('Creative art direction for a new or generic-looking public web page', None,
        'Explicit request for the Taste editorial style with full-screen sections and motion'))
update('.claude/skills/taste-skill/SKILL.md',
       ('  tasteskill 2.5.1,', '\nhooks:',
        '  Opt-in editorial website preset with full-screen sections, hero motion and browser checks.\n'
        '  Use only when the user requests Taste or a project explicitly selects this preset.'))
