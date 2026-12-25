# Repository-bound agent instructions — E2-Next branch policy v3

## Allowed repository and branch model

- Only repository: **https://github.com/iamqthanq/Seminar_RapidFlow**.
- **E2-Next** is the integration branch for E2's second development cycle, starting at RF79. Only the user may approve and perform merges into it.
- **QuangThang** is the completed first-cycle historical branch. **main** is the frozen release branch. Preserve both; do not target either with second-cycle PRs.
- For each approved RF79-or-later implementation Issue, create exactly one feature branch (`feature/rf79-order-c-requalification`, for example) from the freshly fetched, verified `origin/E2-Next`. A historical Official source/ELF used for an experiment is a separate pinned comparator, not the integration base.
- Commit only to the active, approved feature branch. The only permitted push command is `bash scripts/push_issue_branch.sh`: same-name feature branch in this repository only.
- After the first push, open exactly one **Draft PR into E2-Next** using `bash scripts/open_issue_pr.sh <ISSUE_NUMBER>`. Later pushes update the SAME PR. Link the Issue and retain evidence.
- Do not directly push to, merge into, or rewrite `main`, `QuangThang`, or `E2-Next`. Never open second-cycle PRs to main or QuangThang. Do not auto-merge any PR. Release changes require separate explicit user decisions.

## Absolute safety constraints

1. No push outside this repository, to protected/integration/historical branches, other features, tags or forks.
2. No force push, deletion, `--all`, `--mirror`, remote URL changes, or disabling/modifying installed hook configuration to bypass policy.
3. Never bypass `.githooks/pre-push` through `--no-verify`, alternate configuration, API/MCP, other checkouts, or credentials. In a fresh isolated clone configure `core.hooksPath=.githooks` and `push.default=nothing`.
4. Respect approved GitHub Issue scope and one active implementation Issue at a time. RF78 (#77) remains paused; RF79 (#78) experimental approval is not source implementation approval.
5. Keep the pinned upstream RapidFlow (`2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1`) pristine. Keep third-party source, NetFlow raw data, large logs and binaries out of Git.
6. Include all attempted cases, exact argv and input SHA-256, software/hardware/flags, exit/time/RSS, raw evidence and independent correctness. Never equate count-only with explicit enumeration.
7. Never reset, clean, overwrite, or switch a dirty historical worktree. Use an isolated checkout/worktree for new research. If instructions or approval conflict, STOP and ask the user.

## Standard agent workflow

In a clean isolated checkout (not an existing dirty repository):
```bash
gh issue view 1 -R iamqthanq/Seminar_RapidFlow
gh issue view 78 -R iamqthanq/Seminar_RapidFlow  # replace with assigned Issue
git status --short --branch
git fetch origin refs/heads/E2-Next:refs/remotes/origin/E2-Next
git switch -c feature/rf79-order-c-requalification origin/E2-Next
# Implement and test only the explicitly approved Issue scope.
# Commit verified changes and reproducibility evidence to this feature branch.
bash scripts/push_issue_branch.sh
bash scripts/open_issue_pr.sh 78
```

If E2-Next has moved, stop to review and reconcile the feature before push; scripts do not automatically merge/rebase/reset. Later RF numbers (including RF100+) follow the same policy.

**History:** RF01–RF78 use their recorded historical context; RF-01 was a legacy direct push (`d358082`). Do not revise old PRs, commits, checkpoints or published evidence.

Further rules: `GEMINI.md`, `docs/BRANCH_POLICY.md`, `docs/CODEX_HANDOFF.md`.
