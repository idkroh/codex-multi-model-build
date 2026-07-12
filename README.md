<div align="center">
  <img src="assets/multi-model-build-hero.svg" alt="Codex Multi-Model Build — one model builds, one model reviews, Codex decides" width="100%" />
</div>

<div align="center">
  <h1>Codex Multi-Model Build</h1>
  <p><strong>One model builds. Another tries to break it. Codex decides what ships.</strong></p>
  <p>A fail-closed Codex skill for isolated implementation, independent review, and guarded integration.</p>

  [![Tests](https://github.com/idkroh/codex-multi-model-build/actions/workflows/test.yml/badge.svg)](https://github.com/idkroh/codex-multi-model-build/actions/workflows/test.yml)
  [![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-5B8CFF?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
  [![Zero dependencies](https://img.shields.io/badge/runtime_dependencies-0-39D98A?style=flat-square)](skills/multi-model-build/scripts)
  [![MIT License](https://img.shields.io/badge/license-MIT-C084FC?style=flat-square)](LICENSE)
  [![Fail closed](https://img.shields.io/badge/safety-fail--closed-FF6B6B?style=flat-square)](skills/multi-model-build/references/architecture.md)
</div>

---

Most coding-agent workflows ask one model to plan, implement, review, and approve its own work. `multi-model-build` deliberately separates those jobs:

| Role | Model | Responsibility |
|---|---|---|
| **Architect + final authority** | Codex GPT-5.6 / `xhigh` | Defines the contract, resolves findings, controls integration |
| **Bounded builder** | Grok 4.5 | Implements only inside an isolated clone and permitted paths |
| **Independent reviewer** | Claude Fable 5 | Reviews the diff without tools, edits, or session persistence |

## The pipeline

```mermaid
flowchart LR
    A["Inspect"] --> B["Contract"]
    B --> C["Isolated clone"]
    C --> D["Grok builds"]
    D --> E["Scope + secret checks"]
    E --> F["Quality gates"]
    F --> G["Claude reviews"]
    G --> H["Codex decides"]
    H -->|accepted blockers| D
    H -->|clear| I["Guarded integration"]

    classDef codex fill:#151D35,stroke:#5B8CFF,color:#F7FAFF,stroke-width:2px;
    classDef grok fill:#21182F,stroke:#C084FC,color:#F7FAFF,stroke-width:2px;
    classDef claude fill:#2B2117,stroke:#FFB86B,color:#F7FAFF,stroke-width:2px;
    classDef gate fill:#142820,stroke:#39D98A,color:#F7FAFF,stroke-width:2px;
    class B,H codex;
    class D grok;
    class G claude;
    class E,F,I gate;
```

The correction loop is bounded: one initial implementation, at most two correction passes, and at most three reviews. Repeated failures stop the run instead of spinning forever.

## Quick start

### 1. Install the skill

```bash
git clone https://github.com/idkroh/codex-multi-model-build.git
mkdir -p ~/.codex/skills
cp -R codex-multi-model-build/skills/multi-model-build ~/.codex/skills/
```

Restart Codex so it discovers the skill.

### 2. Authenticate the model CLIs

```bash
grok login --oauth
claude
```

The default configuration uses subscription-backed CLIs, `grok-4.5`, and `claude-fable-5`. Separately billed API access is disabled unless you explicitly enable it.

### 3. Check the flight deck

```bash
python3 ~/.codex/skills/multi-model-build/scripts/multi_model_build.py \
  doctor --mode full --live
```

Doctor distinguishes four separate facts: executable availability, authentication, connectivity, and model resolution. If Codex sandboxing hides a valid provider session, it reports `verification_required`—not a false logout.

### 4. Ask Codex

```text
Use $multi-model-build to implement this change with Grok execution,
Claude review, and Codex-controlled quality gates.
```

That is the primary interface. Codex remains the orchestrator; the bundled CLI is the deterministic support layer underneath it.

## Pick a mission

| Mode | What happens |
|---|---|
| `full` | Grok implements, gates run, Claude reviews, Codex decides |
| `implementation-only` | Isolated Grok implementation with scope and quality checks |
| `review-only` | Independent Claude review of an existing change |
| `security-review` | Review focused on exploitability, secrets, trust boundaries, and unsafe behavior |
| `architecture-review` | Review focused on boundaries, coupling, maintainability, and system impact |
| `tests-only` | Discover and execute safe repository tests |
| `dry-run` | Inspect, plan, and show intended operations without provider mutation |
| `plan-only` | Produce the implementation contract and acceptance criteria only |

## Guardrails that matter

- **Disposable workspace** — mutating work happens in a standalone clone under `$TMPDIR`.
- **Your repository stays yours** — the skill never commits, resets, switches, cleans, or pushes the source repository.
- **Agent-only patch** — dirty, staged, and safe untracked user work is reproduced but excluded from the integration diff.
- **Contract-scoped edits** — every changed file must match an explicitly permitted path.
- **Protected surfaces** — secrets, CI/CD, infrastructure, deployments, migrations, dependency files, and generated output require authorization.
- **Secret-aware transport** — sensitive paths and content are scanned before logs or model submission; tokens and credentials are redacted.
- **Stale-state rejection** — integration stops if the original repository changes during the run.
- **No silent reviewer bypass** — Codex must accept, reject, merge, or reframe every Claude finding with rationale.
- **Fail-closed integration** — accepted blocking findings, bad patches, stale fingerprints, or scope violations prevent application.

## What gets recorded

Each run writes private metadata to `~/.codex/multi-model-build/runs/<run-id>` with restrictive permissions. Reports contain decisions, commands, exit codes, diffs, gate results, findings, and final status—without retaining unnecessary source.

```text
inspect → plan → isolate → contract → build → scope checks
        → gates → review → decision → correction → integrate → report
```

<details>
<summary><strong>Support CLI</strong></summary>

```text
doctor     provider, model, authentication, and orchestrator preflight
start      secure run creation and repository isolation
executor   bounded Grok implementation or correction pass
gates      safe quality-gate discovery and execution
review     tool-free structured Claude review
decision   Codex disposition for every finding
integrate  stale-safe, scope-safe patch application
report     human and machine-readable run summaries
cleanup    boundary-checked temporary workspace removal
test       offline suite and live-test preparation
```

Stable exit classes: `0` success, `2` configuration/schema, `3` provider, `4` safety/scope, `5` quality/review, and `6` stale state or unresolved blockers.

</details>

<details>
<summary><strong>Repository layout</strong></summary>

```text
skills/multi-model-build/
├── SKILL.md                 # Codex workflow and routing instructions
├── agents/openai.yaml       # Skill UI metadata
├── assets/
│   ├── default-config.json  # Fail-closed defaults and bounded limits
│   └── schemas/             # Strict provider and workflow contracts
├── references/              # Architecture, operations, and contracts
├── scripts/mmb/             # Dependency-free Python orchestrator
└── tests/                   # Offline state-machine and safety coverage
```

</details>

## Requirements

- Python 3.9+
- Git
- Codex running a GPT-5.6-family model with `xhigh` reasoning effort
- Grok Build CLI with account OAuth for implementation modes
- Claude Code with an authenticated subscription for review modes

## Develop and verify

```bash
python3 -m compileall -q skills/multi-model-build/scripts
python3 -m unittest discover -s skills/multi-model-build/tests -v
python3 ~/.codex/skills/.system/skill-creator/scripts/quick_validate.py \
  skills/multi-model-build
```

The runtime is dependency-free Python. The test suite covers provider probes, malformed structured output, redaction, secret detection, command denial, timeouts, truncation, dirty repositories, protected files, stale fingerprints, scope violations, and bounded-loop termination.

## Share it

The launch artwork is available as [`assets/multi-model-build-social.png`](assets/multi-model-build-social.png), sized for social sharing.

> I built **Codex Multi-Model Build**: a public Codex skill where Grok implements in an isolated clone, Claude independently reviews the diff, and Codex controls every quality gate and the final integration. One model builds. Another tries to break it. Codex decides what ships. 🛡️

## Contributing and security

Contributions are welcome—start with [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

Released under the [MIT License](LICENSE).
