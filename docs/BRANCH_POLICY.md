# Branch / PR policy v3 — E2 second development cycle (owner decision 2026-12-24)

## Branch roles

| Branch | Role |
|---|---|
| main | Frozen public release; no changes without a separate owner release decision |
| QuangThang | Completed first cycle; immutable historical reference |
| E2-Next | Second-cycle integration, starting RF79; owner-only merge |
| feature/rf79-... and later | One approved Issue, one feature branch, one Draft PR into E2-Next |

- Work branches start from the freshly fetched `origin/E2-Next`. Historical RF65/Official source and ELF used for controlled experiments are pinned separately, and must not be confused with the integration base.
- One active approved implementation Issue at a time. RF78 (#77) is paused, not discarded; RF79 (#78) continues as research until implementation is specifically authorized.
- Every RF79+ feature PR must target **E2-Next**. No second-cycle PRs into QuangThang or main. Revisions update the same PR. Only the owner approves and performs merges; a release to main requires a separate owner decision.
- Preserve RF01–RF78 history. The former one-time migration exception at QuangThang `d358082` is historical; no direct-push exception remains in the second-cycle hook.

## Machine-local controls

- Origin must be `https://github.com/iamqthanq/Seminar_RapidFlow` (optional .git). Verify both fetch and push URLs.
- Configure `git config core.hooksPath .githooks` and `git config push.default nothing` in a new isolated checkout. Do not disable hooks or modify remote configuration to bypass controls.
- Fetch/review E2-Next before work: `git fetch origin refs/heads/E2-Next:refs/remotes/origin/E2-Next`.
- `scripts/push_issue_branch.sh` verifies the current RF79+ feature, fresh E2-Next ancestry, installed hook and exact remote. It pushes one same-name branch, no force/tag/submodule pushes.
- `scripts/open_issue_pr.sh <ISSUE_NUMBER>` checks fresh ancestry, pushed HEAD, open Issue and any prior PR for the branch. It creates only an E2-Next Draft PR; conflicting/closed PRs require review rather than automatic duplication or retargeting.
- `.githooks/pre-push` rejects direct updates to all non-feature refs, remote mismatch, RF78-and-earlier branches, deletions, non-fast-forward, multi-ref and wrong-branch/git-HEAD pushes. It verifies ancestry on the local tracking ref. The push script additionally checks freshness against the live E2-Next ref.
- Hooks and scripts never merge, rebase, reset, clean or rewrite history. Use isolated worktrees. If the integration tip moves, review and reconcile the feature explicitly before pushing.

## GitHub-side protection

E2-Next should require pull requests, disallow force pushes and deletion, and follow the intended owner-review rule. Preserve protection on main and QuangThang. Server-side settings must be audited and changed only with separate owner approval. Local hooks and shared administrator credentials are **not** an independent security boundary; truly enforcing owner-only merges needs separate least-privilege agent credentials and suitable repository rules.

## Review gates

1. Review approved scope, baseline, source changes and reproducibility evidence.
2. Push feature branch and open one linked Draft PR to E2-Next.
3. Independent correctness, performance, regression, resource and safety reviews.
4. FAILED/INCONCLUSIVE: fix and rerun on the same PR; PASS: owner may merge to E2-Next.
5. Only the owner can initiate and approve a separate release decision for main.

Do not alter this policy without the owner's approval.
