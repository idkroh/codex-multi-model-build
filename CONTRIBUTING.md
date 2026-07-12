# Contributing

Thanks for helping improve Codex Multi-Model Build.

## Before opening a change

1. Keep the active Codex session as the sole orchestrator and final authority.
2. Preserve isolation, fail-closed scope checks, secret redaction, bounded loops, and guarded integration.
3. Do not add API billing paths that bypass `allow_billed_api=false` by default.
4. Keep `SKILL.md` concise; put detailed operational material in `references/`.
5. Add regression tests for provider output, security behavior, state transitions, or repository handling that changes.

## Verify locally

```bash
python3 -m compileall -q skills/multi-model-build/scripts
python3 -m unittest discover -s skills/multi-model-build/tests -v
python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py \
  skills/multi-model-build
```

Live provider tests can consume subscription allowance and require network access. State clearly when they were not run. Never include provider credentials, run logs containing source, or temporary repository contents in a pull request.

## Pull requests

Describe the behavior change, safety impact, tests run, and any unavailable checks. Keep unrelated changes out of the same pull request.
