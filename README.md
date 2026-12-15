# Advisor Auto Skill

[简体中文](README.zh-CN.md)

Take a research task from specification through implementation and independent review in Antigravity. Ask for a plan-only pass when you want to approve the design before coding.

## How the loop works

1. The `research-advisor` skill turns your goal into acceptance criteria and calls the native `planner` subagent.
2. The planner writes `.research/SPEC.md`, delegates implementation when the design is settled, and runs verification. It saves the tracked diff to `.research/latest.patch`, records key results in `.research/metrics.log`, and keeps verbose command logs in `.research/logs/`. The handoff lists relevant new untracked files, and `.research/STATE.md` lets a fresh planner pick up where the previous one left off.
3. Carbon and Astra independently review the first candidate of each milestone in fresh, read-only sessions. The advisor sends agreed fixes to the planner. Every non-GPT reviewer starts a fresh review after each revision.

The advisor filters out GPT's over-engineering, over-defensiveness, and nitpicking. For default Astra and any `gpt-*` override, the advisor skips re-review by default, allows a second review only when genuinely necessary, and never allows a third in the same milestone. Both reviewers share this limit. If both use GPT, the opening reviews use both slots.

When GPT re-review is skipped or capped, sign-off requires approval of the current candidate from every non-GPT reviewer and evidence that all validated blockers are resolved. With two GPT reviewers, the advisor checks the evidence against your acceptance criteria without waiting for further approval.

The native planner can stay active, but initial implementation and each repair batch start in a fresh Codex write session. Read-only findings pass through a brief, never a session resume or fork. Within a batch, the planner may resume once for an immediate, narrow fix to a failed verification check, then must re-run verification.

In Phase 3, each non-GPT reviewer (normally Carbon) may debate for up to two rounds per candidate. GPT gets no follow-up by default and at most one round to clarify a critical finding. Review sessions can resume only for immediate clarification of the unchanged candidate after less than 30 minutes of inactivity. For both writers and reviewers, a reported `context.last_input_tokens` of 150,000 or more requires a fresh session on the next dispatch.

The package also includes paper-figure rules for accessible colors, redundant visual encodings, captions, and vector output.

## Prerequisites

- Antigravity and Python 3.8 or newer. Run `python3 install.py` directly if you don't use Bash.
- Enable the [`agy-codex-worker` MCP plugin](https://github.com/LaymanBrian/agy-codex-worker) and configure its Antigravity and Codex backends with access to the reviewer models. Dual review requires its `start_codex_task` and `wait_codex_task` tools. The standalone `codex-worker` skill can substitute for planner implementation, but cannot run Carbon.

## Install in one mode per workspace

Run these commands from this checkout. Choose workspace mode for a single project, or plugin mode for global discovery. Using both in one workspace can register the same components twice.

### Workspace: one project

```sh
./install.sh --mode workspace --target /path/to/project
./install.sh --mode workspace --target /path/to/project --uninstall
```

This installs the planner, skill, rubric, and `paper-figures.md` rule in the project's `.agents/`. Without `--target`, the destination project is the current directory. Add `/.research/` to the consuming project's `.gitignore` to keep review sessions, patches, and local metrics out of version control.

### Plugin: global Antigravity

```sh
./install.sh                       # copy to ~/.gemini/config/plugins/
./install.sh --uninstall
```

Use `--link` instead of the default `--copy` to keep the installed entries linked to this checkout. Keep the checkout in place while using links. Use `--plugins-dir /alternate/plugins` to choose an alternate destination; this does not change which directories Antigravity searches. Use the same destination for uninstall.

Global plugin mode applies the paper-figure rules across all conversations. Toggle the rules in Antigravity's **Customizations** UI if you do not want them active globally.

Both modes support `--dry-run` to preview changes. Reinstalling is safe when managed entries are unchanged. If an install or uninstall reports a conflict, review the named path before using `--force` to replace or remove it.

## Reviewer settings

| Reviewer | Backend | Model | Effort |
| --- | --- | --- | --- |
| Carbon | `agy` | `Gemini 4 Carbon (Medium)` | Omit `effort`; Medium is part of the model name. |
| Astra | `codex` | `gpt-6.3-astra` | `medium` |

Override either reviewer's backend or model in your request. Only Astra accepts an `effort` override. For project defaults, merge an `overrides` object into `.research/review_sessions.json`, leaving any other fields in place:

```json
{
  "overrides": {
    "astra": {"effort": "high"}
  }
}
```

Request overrides take precedence. The advisor tracks `milestone`, `candidate`, and `last_activity_at` per reviewer. Missing fields or changes to the task or reviewer settings invalidate the affected session. Sign-off expires both sessions without clearing project overrides. The shared `gpt_review_count` resets only at a new milestone.
