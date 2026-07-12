# Operations

## Contents

1. Installation and readiness
2. Authentication and billing
3. Invocation examples
4. Support CLI lifecycle
5. Configuration
6. Live validation
7. Troubleshooting
8. Uninstall

## Installation and readiness

The installed skill path is `~/.codex/skills/multi-model-build`. Codex discovers it from that directory; no changes to `~/.codex/config.toml`, Claude settings, or Grok settings are required.

Run:

```bash
python3 ~/.codex/skills/multi-model-build/scripts/multi_model_build.py doctor --mode full
```

The preflight requires:

- active Codex configuration whose model begins with `gpt-5.6`
- Codex reasoning effort `xhigh`
- authenticated Grok CLI with `grok-4.5` listed
- authenticated Claude Code with `claude-fable-5`

Provider diagnostics are multi-dimensional. `authentication`, `connectivity`, `model_resolution`, and required CLI flags are reported separately. Overall status is:

- `ready`: every required local prerequisite was confirmed
- `blocked`: a decisive failure was confirmed, such as a genuine logout or unavailable configured model
- `verification_required`: the current Codex sandbox prevented a trustworthy Keychain, network, or model check

When status is `verification_required`, do not log in again. Request approval to rerun doctor outside the Codex sandbox. Provider-calling `executor`, `review`, and `test --live` stages must likewise run outside the Codex sandbox when their preflight requests it; Grok still uses its own strict sandbox and Claude still receives no tools.

The CLI identifier is the configured authority. A live probe also records the backend model names reported by Claude Code because subscription routing can map the requested `claude-fable-5` identifier to a different backend deployment. Preserve that mapping in run evidence rather than silently claiming the backend name.

Use `doctor --live` only when minimal inference probes for all providers required by the selected mode are appropriate. Ordinary doctor runs inspect local authentication, model registries, and CLI capabilities without inference.

## Authentication and billing

### Grok

Authenticate the installed Grok Build CLI with the browser-backed account flow:

```bash
grok login --oauth
grok models
```

For a headless machine, use `grok login --device-auth`. The default adapter uses the cached account session and does not pass `XAI_API_KEY`. It preserves configured provider-home, proxy, and certificate-routing variables without logging their values.

### Claude

Inspect the existing account session:

```bash
claude auth status
```

If needed:

```bash
claude auth login
```

Choose the Claude.ai Pro/Max account path. The adapter uses safe print mode and the cached account login. It preserves Claude config-home, proxy, and certificate-routing variables without logging their values.

### Billing boundary

Default configuration sets `allow_billed_api` to `false`. Local authenticated CLI calls consume the applicable provider subscription allowance. CLI JSON may include estimated API-equivalent cost metadata; do not interpret that alone as a separate charge. An API key, gateway, or provider API adapter may incur separate charges and must be explicitly configured and authorized.

Never put credentials in a skill config, contract, prompt, run artifact, or repository file.

## Invocation examples

Natural Codex invocations:

```text
Use $multi-model-build to implement organization-level RBAC. Preserve the auth API and add integration tests.
Use $multi-model-build in security-review mode on the current diff.
Use $multi-model-build implementation-only to fix the parser and run the repository checks.
Use $multi-model-build as a dry run; show the contracts and commands but invoke no external model.
```

The active Codex session translates these requests into support CLI stages. Users normally do not need to call the CLI directly.

## Support CLI lifecycle

Set a convenience variable if desired:

```bash
MMB="$HOME/.codex/skills/multi-model-build/scripts/multi_model_build.py"
```

Start a run:

```bash
python3 "$MMB" start --repo /path/to/repo --mode full --request-file /secure/request.json
```

Use the returned run directory:

```bash
python3 "$MMB" executor --run /path/to/run --contract /secure/contract.json
python3 "$MMB" gates --run /path/to/run --discover
python3 "$MMB" gates --run /path/to/run --commands-file /secure/commands.json
python3 "$MMB" review --run /path/to/run --type general
python3 "$MMB" decision --run /path/to/run --file /secure/decisions.json
python3 "$MMB" integrate --run /path/to/run
python3 "$MMB" report --run /path/to/run
python3 "$MMB" cleanup --run /path/to/run
```

Correction uses the same executor command with `--phase correction` and a fresh bounded contract.

Exit classes:

- `0`: success
- `2`: configuration or schema error
- `3`: authentication or provider failure
- `4`: safety or scope violation
- `5`: failed/incomplete required quality gate
- `6`: stale state, loop limit, accepted blocker, or unresolved issue

## Configuration

Bundled defaults live in `assets/default-config.json`. To override them, create a JSON file outside the repository and pass it explicitly before the subcommand:

```bash
python3 "$MMB" --config ~/.codex/multi-model-build/config.json doctor --mode full
```

Precedence is CLI option, explicit user config, then bundled defaults. Repository configuration is never loaded automatically.

Keep `allow_billed_api=false` unless the user explicitly authorizes a separately billed provider path. Configure executable paths, model IDs, timeouts, context limits, pass limits, and command policy through the same override object.

## Live validation

Run offline tests:

```bash
python3 "$MMB" test
```

Prepare a live temporary-repository pipeline:

```bash
python3 "$MMB" test --live
```

The live test creates a temporary Git repository, asks Grok to fix one Python defect, runs unittest, and asks Claude to review. It intentionally stops at `awaiting-codex-finding-decisions`; the active Codex session must evaluate the findings, run `decision`, then `integrate` and `report`. This preserves the rule that no script or specialist model can replace Codex final authority.

## Troubleshooting

### Grok is not authenticated

Only run `grok login --oauth` when `authentication.status` is explicitly `unauthenticated` in an unsandboxed probe. If Grok reports an active login but model refresh fails, fix connectivity or rerun outside the Codex sandbox; do not log in again.

### Claude model probe fails

If `authentication.status` is `unknown`, rerun doctor outside the Codex sandbox. Only use `claude auth login` after an unsandboxed `claude auth status --json` explicitly reports logout. `doctor --live` performs the tool-free configured-model probe and consumes subscription allowance.

### Codex preflight is blocked

Inspect only the model-related settings:

```bash
grep -E '^(model|model_reasoning_effort)\s*=' ~/.codex/config.toml
```

Select a GPT-5.6-family model and `xhigh` reasoning in Codex before running the skill.

### A command is denied

Keep the denial if the command is destructive, networked, or shell-wrapped. For a legitimate quality tool, add only its executable to an explicit user config and retain argv execution without `sh -c` or `bash -c`.

### A source repository became stale

Do not force integration. Inspect the secure `agent.patch`, restart from the new repository state, and regenerate review evidence.

### Secret detection blocks the run

Remove the secret from the repository/context, rotate it if exposed, and retry. Do not weaken the detector to transmit secret material.

### Provider output is malformed

Retry once using the same schema. The fallback parser accepts exactly one valid object and rejects ambiguous output. Cancelled wrappers are never accepted through fallback text, and the bounded provider retry does not consume the semantic implementation pass. Stop after the provider-attempt or configured identical-failure limit.

### Grok cancels during repository discovery

Inspect the local Grok session trace before changing permissions. The strict executor intentionally directs discovery through Read and Grep and reserves terminal access for exact contract test commands. Do not broadly allow shell discovery. If Git reports that global configuration is inaccessible, verify that the adapter sets `GIT_CONFIG_GLOBAL` to the null device and `GIT_CONFIG_NOSYSTEM=1`.

## Uninstall

Review retained run metadata, then remove only the skill and its own state:

```bash
rm -rf ~/.codex/skills/multi-model-build
rm -rf ~/.codex/multi-model-build
```

Uninstalling does not log out Codex, Claude, or Grok and does not modify their configuration.
