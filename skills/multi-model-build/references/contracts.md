# Contracts and Structured Records

Machine-readable JSON Schemas live in `assets/schemas/`. Validate every external-model request and response.

## Implementation contract

Required fields:

- `task_id`: stable identifier for the initial or correction task
- `objective`: bounded implementation objective
- `base_state`: isolated commit and relevant state identifiers
- `relevant_context`: targeted architecture, interface, or convention facts
- `permitted_paths`: repository-relative glob patterns; never use `**` without a justified task-wide scope
- `prohibited_actions`: explicit negative constraints
- `constraints` and `conventions`: requirement and project rules
- `acceptance_criteria`: independently verifiable outcomes defined before execution
- `test_commands`: exact argv arrays, never shell strings
- `protected_change_permissions`: only explicitly authorized categories
- `expected_response`: `executor-result`

Protected categories are `ci`, `infrastructure`, `deployment`, `migration`, `dependencies`, and `generated`.

Example:

```json
{
  "task_id": "rbac-01",
  "objective": "Add organization-scoped roles without changing the authentication API.",
  "base_state": {"commit": "abc123"},
  "relevant_context": ["Authorization is enforced in src/authz."],
  "permitted_paths": ["src/authz/**", "tests/integration/authz/**"],
  "prohibited_actions": ["Do not change login endpoints or deployment configuration."],
  "constraints": ["Preserve existing authentication response shapes."],
  "conventions": ["Use the repository's existing policy objects."],
  "acceptance_criteria": ["Cross-organization access is denied.", "Existing auth tests pass."],
  "test_commands": [["python3", "-m", "unittest", "discover"]],
  "protected_change_permissions": [],
  "expected_response": "executor-result"
}
```

## Executor result

Require `task_id`, status, summary, actual changed files, tests attempted, risks, and unresolved issues. Replace the model-reported changed-file list with the isolated Git diff before trusting it.

## Review request

Send only the original requirement, implementation contract, relevant architecture context, agent diff, and gate results. Set review type to `general`, `security`, or `architecture`.

## Reviewer findings

Require stable IDs and the following evidence fields for every finding: severity, category, classification, file, symbol/lines, explanation, evidence, impact, recommended correction, and blocking status.

Treat `confirmed_defect`, `likely_risk`, `optional_improvement`, and `style_preference` as distinct classes. A high severity label without evidence is not automatically accepted.

## Codex decisions

Set `authority` to `active-codex-session`. Cover every finding exactly once with `accept`, `reject`, `merge`, or `reframe`, a rationale, and Codex's own blocking determination.

Never generate a correction contract from rejected findings. Merge overlapping accepted findings into one bounded correction task when that reduces iteration cost without obscuring acceptance criteria.

## Quality gates and summaries

Preserve each command's exact argv, exit code, duration, redacted output, and status. Use only `passed`, `failed`, `unavailable`, `skipped`, or `external_credentials_required`.

Do not convert incomplete evidence into success. Run summaries must list unresolved issues and the external models actually invoked.
