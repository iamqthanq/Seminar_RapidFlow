# Gemini CLI — Mandatory E2-Next workflow v3

Obey `AGENTS.md` and `docs/BRANCH_POLICY.md`.

- Only `iamqthanq/Seminar_RapidFlow`.
- Starting at RF79, create ONE approved `feature/rfNN-topic` branch from freshly verified `origin/E2-Next`.
- Only push the current feature branch to its identical remote branch using `bash scripts/push_issue_branch.sh`.
- Open ONE Draft PR into **E2-Next** via `bash scripts/open_issue_pr.sh <ISSUE_NUMBER>`. Subsequent pushes update the same PR.
- Never directly push to `E2-Next`, `QuangThang`, `main`, forks or other repositories. Never target QuangThang or main with second-cycle PRs; never merge PRs or bypass Git hook/API restrictions.
- The user alone approves and performs integration merges. QuangThang is the completed first-cycle historical branch; main is the frozen release.
- Read Issue #1 and your assigned Issue. Do not start work without the applicable approval. RF78 stays paused while RF79 is researched. Preserve all historical branches/evidence and distinguish experiment approval from implementation approval.

Source RapidFlow must remain pristine. Require independent correctness, logs, hashes and output-mode honesty.
