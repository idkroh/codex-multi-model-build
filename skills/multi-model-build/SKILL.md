---
name: multi-model-build
description: Orchestrate a safe multi-model software-engineering pipeline with the active GPT-5.6/xhigh Codex session as architect and final authority, Grok 4.5 as a bounded implementation agent, and Claude Fable 5 as an independent read-only reviewer. Use for implementing, testing, or reviewing repository changes through explicit full-pipeline, implementation-only, review-only, security-review, architecture-review, tests-only, dry-run, or plan-only workflows, especially when the user requests Grok execution, Claude review, multi-model engineering, isolated changes, or structured quality gates.
---

# Multi-Model Build

Keep the active Codex session in control. Never delegate requirements interpretation, architecture, planning, acceptance criteria, reviewer evaluation, conflict resolution, final verification, or user communication.

Use the bundled CLI only for deterministic repository isolation, provider invocation, validation, gates, state, and integration. Do not invoke a second external Codex model.

## Set the command

Resolve this skill directory and use:

```bash
python3 <skill-dir>/scripts/multi_model_build.py
```

Pass an explicit `--config /path/to/config.json` before the subcommand only when the user authorizes an override. Never load repository configuration automatically.

## Select the mode

- Use `full` for Grok implementation, gates, Claude review, Codex decisions, corrections, and guarded integration.
- Use `implementation-only` for Grok plus gates; retain final Codex verification.
- Use `review-only`, `security-review`, or `architecture-review` for Claude review packets with active-Codex evaluation.
- Use `tests-only` for isolated gate discovery and execution without model calls.
- Use `dry-run` for preflight, context selection, contracts, and predicted commands without repository mutation or inference.
- Use `plan-only` for active-Codex planning without external agents.
- Invoke both external models whenever the user explicitly requests Grok execution and Claude review.
- Keep trivial work in the active Codex session when external calls would add no value and the user did not explicitly request them.

## Run the controlled workflow

1. Inspect the repository yourself. Read applicable `AGENTS.md` files, manifests, architecture notes, tests, nearby dependencies, current Git state, and relevant conventions.
2. Interpret the request, define scope, write acceptance criteria, and decide the minimum context each specialist needs.
3. Run `doctor --mode <mode>`. Require a GPT-5.6-family Codex configuration with `xhigh`. Interpret authentication, connectivity, model resolution, and CLI capabilities independently. If doctor returns `verification_required`, do not recommend login; request approval and rerun the read-only doctor outside the Codex sandbox.
4. Write the original requirement as secret-free JSON. Run `start --repo <root> --mode <mode> --request-file <request.json>`. Use the returned secure run directory for every subsequent stage.
5. For implementation, write an `implementation-contract` JSON that names permitted paths, prohibited actions, acceptance criteria, exact test argv arrays, and any explicitly authorized protected categories. Validate it before sending it.
6. Run `executor --run <run-dir> --contract <contract.json>`. Let Grok edit only the isolated clone. If its preflight requires unsandboxed verification, request approval and run this provider-calling stage outside the Codex sandbox; Grok's own strict sandbox and permission rules remain mandatory. Inspect the structured result, actual changed-file list, and `agent.patch` yourself. A cancelled or malformed provider attempt may be retried once in the same semantic pass; do not treat `partial` as success.
7. Run `gates --run <run-dir> --discover`. Select relevant safe candidates, then run `gates --run <run-dir> --commands-file <commands.json>` or use the contract commands. Interpret all failed, unavailable, skipped, and credential-dependent checks.
8. Only after the latest executor result is `completed`, run `review --run <run-dir> --type general`. Use `security` or `architecture` only for those focused review modes. If Claude verification is sandbox-limited, request approval and run this tool-free provider stage outside the Codex sandbox. Send Claude only the requirement, contract, targeted architecture context, diff, and gate results.
9. Evaluate every Claude finding independently. Write one `finding-decisions` entry per finding with authority `active-codex-session`; accept, reject, merge, or reframe it with evidence-based rationale.
10. Run `decision --run <run-dir> --file <decisions.json>`. If accepted blocking findings remain, create a new bounded correction contract and run `executor --phase correction`; do not silently broaden the original contract.
11. Re-run gates and review only while useful and within limits. Stop on repeated identical failure, exhausted passes, or low expected value. Report unresolved blockers exactly.
12. Before integration, inspect the final diff for unrelated or unsafe changes. Run `integrate --run <run-dir>` only after required gates pass and no accepted blocking finding remains.
13. Run `report --run <run-dir>`, perform final active-Codex verification, communicate changes/tests/risks honestly, and use `cleanup --run <run-dir>` after the workspace is no longer needed.

## Enforce specialist contracts

Instruct Grok to implement only the contract. Do not let it redesign architecture, expand scope, access secrets, alter protected areas without permission, or judge its own acceptance.

Keep Claude read-only and tool-free. Require structured findings that distinguish confirmed defects, likely risks, optional improvements, and style preferences. Do not accept findings blindly.

Keep prompts secret-free. Prefer targeted files, interfaces, tests, the current diff, and recent failures. Never send the full repository by default.

## Respect safety gates

- Preserve existing user work through the isolated-clone baseline. Never reset, clean, switch, commit, or push the source repository.
- Treat `.env`, credentials, private keys, CI/CD, infrastructure, deployment, migrations, dependencies, and generated files as protected.
- Require an unchanged source fingerprint before applying the agent-only patch.
- Never claim success for checks that were not run. Preserve the five gate classifications.
- Never enable billed API fallback implicitly. Prefer the authenticated local subscription CLIs.

## Read supporting references

- Read [references/operations.md](references/operations.md) for authentication, usage, configuration, billing, troubleshooting, live testing, and uninstall steps.
- Read [references/contracts.md](references/contracts.md) before authoring contracts, review packets, or finding decisions.
- Read [references/architecture.md](references/architecture.md) when changing adapters, safety policy, state handling, context limits, or quality-gate discovery.
