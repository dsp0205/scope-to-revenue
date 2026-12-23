# Upstream: ECC (Everything Claude Code)

- Source: https://github.com/affaan-m/ECC
- Commit: `25f044221f7ee83d5f77d41b92592221516b4401`
- Fetched: 2026-12-23
- License: MIT — Copyright (c) 2026 Affaan Mustafa (copy in `LICENSE` beside this file)

Only the files below are vendored into this repository. They are copied unmodified.

## Copied

**Rules** (`rules/` -> `.agents/rules/ecc/`):

- `common/`: `coding-style.md`, `testing.md`, `security.md`, `git-workflow.md`, `development-workflow.md`, `code-review.md`, `patterns.md`
- `python/`: `coding-style.md`, `fastapi.md`, `patterns.md`, `security.md`, `testing.md`
- `typescript/`: `coding-style.md`, `patterns.md`, `security.md`, `testing.md`

**Skills** (`skills/` -> `.agents/skills/`):

- `tdd-workflow/SKILL.md`
- `security-review/SKILL.md`, `security-review/cloud-infrastructure-security.md`
- `verification-loop/SKILL.md`

## Deliberately Not Copied

- All ECC agents, commands, hooks, plugins, MCP config, scripts, and the ~326 other skills.
- Claude-Code-specific rule files: `common/agents.md`, `common/performance.md`, `common/hooks.md`, `python/hooks.md`, `typescript/hooks.md`.
- No global install and no `ecc-universal` OpenCode plugin. The rules are loaded via `opencode.jsonc` -> `instructions`; the skills are auto-discovered from `.agents/skills/` by OpenCode V2 (and are compatible with other agents that read `.agents/skills/`).

## Updating

Re-run the cherry-pick against a newer ECC commit, keep the exclusions above, and update this file with the new commit SHA. Review upstream diffs before updating.
