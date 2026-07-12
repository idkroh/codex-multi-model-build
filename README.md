# Codex Multi-Model Build

`multi-model-build` is a safety-focused Codex skill for orchestrating software changes with Codex as architect and final authority, Grok as a bounded implementation agent, and Claude as an independent read-only reviewer.

It isolates mutating work in a temporary Git clone, enforces path contracts and protected-file rules, runs repository quality gates, records review decisions, and only integrates a verified patch when the source repository has not changed.

## Requirements

- Python 3.9 or newer
- Git
- Codex configured with a GPT-5.6-family model and `xhigh` reasoning effort
- Grok Build CLI with account OAuth for implementation workflows
- Claude Code with an authenticated subscription for review workflows

The bundled defaults use `grok-4.5` and `claude-fable-5`. Separately billed API adapters are disabled by default.

## Install

Clone this repository, then copy or symlink the skill into your Codex skills directory:

```bash
git clone https://github.com/idkroh/codex-multi-model-build.git
mkdir -p ~/.codex/skills
cp -R codex-multi-model-build/skills/multi-model-build ~/.codex/skills/
```

Restart Codex after installation. Before the first full run, authenticate the provider CLIs:

```bash
grok login --oauth
claude
```

Verify readiness:

```bash
python3 ~/.codex/skills/multi-model-build/scripts/multi_model_build.py doctor --mode full --live
```

When Codex sandboxing prevents access to a provider session or the network, doctor reports `verification_required` instead of incorrectly reporting a logout. Rerun the read-only probe outside the sandbox after approving it.

## Use

Invoke it naturally in Codex:

```text
Use $multi-model-build to implement this change with Grok execution,
Claude review, and Codex-controlled quality gates.
```

Supported modes are `full`, `implementation-only`, `review-only`, `security-review`, `architecture-review`, `tests-only`, `dry-run`, and `plan-only`.

The support CLI exposes `doctor`, `start`, `executor`, `gates`, `review`, `decision`, `integrate`, `report`, `cleanup`, and `test`. Operational details live in [`skills/multi-model-build/references/operations.md`](skills/multi-model-build/references/operations.md).

## Safety model

- Never commits, resets, switches, cleans, or pushes the user's repository.
- Reproduces repository state in an isolated temporary clone.
- Rejects out-of-contract paths and unauthorized protected changes.
- Scans paths and content for secrets before logs or provider submission.
- Uses exact subprocess argument lists, minimal environments, timeouts, output caps, and redaction.
- Requires Codex to resolve every reviewer finding before integration.
- Rejects integration if the original repository fingerprint becomes stale.

## Development

Run the offline suite:

```bash
python3 skills/multi-model-build/scripts/multi_model_build.py test
```

Run the official Codex skill validator when available:

```bash
python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py \
  skills/multi-model-build
```

See [CONTRIBUTING.md](CONTRIBUTING.md) before proposing changes and [SECURITY.md](SECURITY.md) for responsible vulnerability reporting.

## License

MIT. See [LICENSE](LICENSE).
