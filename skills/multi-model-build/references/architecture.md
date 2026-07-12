# Architecture and Extension Guide

## Contents

1. Authority boundary
2. State and repository isolation
3. Provider adapters
4. Security controls
5. Context selection
6. Quality gates
7. Loop controls and recovery
8. Extension rules

## Authority boundary

The active Codex session owns all semantic decisions. The Python CLI is a deterministic state and safety layer, not an autonomous orchestrator. Grok edits a disposable repository under contract. Claude receives a sanitized packet and cannot use tools. Neither specialist can integrate changes.

The preflight reads only model-related Codex configuration and requires a configured model prefix of `gpt-5.6` with `xhigh`. It never invokes a second Codex process.

## State and repository isolation

Run state is stored under `~/.codex/multi-model-build/runs/<run-id>` with restrictive permissions. Source code remains in a temporary standalone clone.

Isolation reproduces:

- the current HEAD
- staged and unstaged tracked changes
- non-sensitive, non-symlink untracked files

The clone receives an internal baseline commit so the final diff contains only agent changes. The original repository remains untouched until guarded integration. Integration checks the original state fingerprint, validates path/protected scope, scans the patch for secrets, runs `git apply --check`, then applies without committing.

Mutating modes require Git. Plan-only and dry-run can operate without creating a clone.

## Provider adapters

Adapters implement four operations:

- `probe`: discover executable, version, authentication, and model availability
- `invoke`: run the provider with bounded input, timeout, permissions, and output cap
- `parse`: extract exactly one schema-valid object
- `remediation`: return a precise authentication or installation action

Each probe reports authentication, connectivity, model resolution, and CLI capability separately. Ambiguous sandboxed results use `verification_required`, never `unauthenticated`. Doctor probes only providers required by the selected mode and isolates individual provider exceptions.

The Grok adapter uses `grok-4.5`, strict sandboxing, `dontAsk`, explicit tool permissions, path-specific edit rules, exact test-command rules, denylists, disabled memory/web/subagents/planning, and JSON Schema output. It isolates Git from user and system configuration inside the strict sandbox, directs discovery through dedicated read tools, and rejects cancelled wrappers even when they contain schema-shaped fallback text.

The Claude adapter uses `claude-fable-5`, safe mode, no tools, plan permission mode, no session persistence, stdin input, and JSON Schema output.

Neither adapter inherits API-key environment variables by default. Provider-specific environments preserve only ordinary process variables plus configured home, proxy, and certificate-routing names. Credential variables require an explicit configuration override and `allow_billed_api=true`; values are never logged.

Codex sandbox restrictions can hide macOS Keychain sessions or provider networks. Detect that condition from probe evidence and Codex sandbox markers, return `verification_required`, and have the active Codex session request approval for the provider-calling command. Do not weaken Grok's internal strict sandbox or Claude's tool-free review mode.

## Security controls

Security is layered:

1. Reject sensitive repository paths before isolation.
2. Reject high-confidence secrets before prompt construction, logging, or integration.
3. Use a disposable repository and provider sandbox.
4. Constrain Grok tool and edit permissions.
5. Execute quality commands as argv arrays without a shell.
6. Allowlist quality executables and deny destructive/network executables.
7. Detect unauthorized changed paths after every executor pass.
8. Require explicit category permission for protected changes.
9. Redact captured output and cap its size.
10. Require a stable source fingerprint before integration.

On macOS, Grok strict sandboxing limits filesystem access but provider documentation notes that child-process network blocking is stronger on Linux. Disabling web search and denying network executables remain mandatory.

## Context selection

Prioritize direct task files, nearby interfaces/types, relevant tests, repository instructions, architecture notes, the current diff, and recent failures. Store concise facts in `relevant_context`; do not paste large source trees.

The default provider packet cap is 1 MiB. The review path bounds oversized requirement and diff text with explicit truncation markers. For a very large diff, split review by coherent file groups and merge findings in the active Codex session.

Never include secret-bearing files, raw environment dumps, provider auth state beyond non-sensitive status, or unrelated source.

## Quality gates

Discovery recognizes Node package scripts and common Python, Rust, Go, Maven, Gradle, Ruby, Swift, and Make markers. Discovery produces candidates; it does not authorize execution. Codex selects exact argv arrays based on the task and repository instructions.

The runner distinguishes passed, failed, unavailable, skipped, and external-credential results. Missing dependencies and external services remain visible rather than becoming success.

## Loop controls and recovery

Defaults allow one initial implementation, two corrections, three reviews, two provider attempts per semantic executor pass, two consecutive identical failures, 30 minutes for Grok, 10 minutes for Claude, 15 minutes per gate, one hour overall, and 2 MiB captured output. Cancelled, malformed, or provider-failed attempts do not consume the semantic implementation/correction pass; a schema-valid executor result does. A `partial` result consumes its pass but blocks review and integration.

Stop early when acceptance criteria and required gates pass with no accepted blocker. Stop with an unresolved report when limits are reached or repeated calls no longer add value.

Keep the temporary workspace until Codex has inspected a failure or preserved the safe patch. Remove it with `cleanup` afterward.

## Extension rules

Add a provider by implementing the adapter operations without adding provider-specific branches to repository, schema, gate, or state modules. Add its model/auth configuration to an explicit user override or a reviewed bundled default.

Keep API adapters disabled unless `allow_billed_api` is explicitly true. Never infer that a consumer subscription includes API billing entitlement.

Add new quality ecosystems through discovery candidates and the existing argv safety layer. Add protected categories or secret detectors centrally, with regression tests.

Version schemas compatibly. Reject unknown fields by default; add optional fields before making them required. Preserve stable exit classes and artifact names for downstream tooling.
