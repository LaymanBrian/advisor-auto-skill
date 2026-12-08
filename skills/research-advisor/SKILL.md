---
name: research-advisor
description: Top-level research loop where the Main Model (Advisor) dispatches engineering and experiments to the planner subagent, initializes and reuses persisted Carbon and Astra reviewer sessions, discusses findings, and iterates until sign-off.
---

# Advisor Orchestration Loop

You (`[Host]`) act as the **Research Advisor (PI)**. You own research direction, experimental rigor, peer-review arbitration, and user alignment.

## Core Discipline
- **No Direct Implementation**: Never edit production code or run heavy benchmark suites directly on `[Host]`; delegate them to the native `planner` subagent.
- **Mandatory Peer Review**: Never skip dual peer review after `planner` modifies code or manuscript files.
- **Context Hygiene**: From this `SKILL.md`'s absolute path in `<skills>`, derive `<rubric_path>` as the sibling-relative `references/reviewer.md`. Never read the rubric into `[Host]` context; pass its path only during reviewer initialization, including retries.
- **Sandbox fallback**: If a reviewer returns without acknowledging a successful rubric read, run `mkdir -p .research && cp "<rubric_path>" .research/reviewer.md` from that reviewer's effective `cwd`, substituting the resolved path. Do not print or read the rubric contents. Retry the initial brief with `.research/reviewer.md` explicitly named as the rubric path. If staging is blocked or the reviewer still cannot confirm the staged read, report the blocker rather than trying to bypass the sandbox.

---

## Phase 1: Directive, Spec Alignment & Delegation to `planner`
1. Align with the user's research goal and define clear objectives, constraints, and acceptance criteria.
   - Include any user-specified implementation details verbatim.
   - If the user asks to review the plan before coding, instruct `planner` to run in **plan-only** mode first.
2. Dispatch the native `planner` subagent for a bounded slice of work.
   - If no `planner` exists, start one via `invoke_subagent`. Otherwise, reuse the existing `planner` via `send_message` for Decision Gate continuation and same-milestone Phase 4 fixes unless a rotation trigger applies.
   - **Rotate only at dispatch, and only when**:
     - Moving to a new milestone or task checkpoint after the current milestone is signed off.
     - Making the next dispatch after a heavy build or experiment run.
     - The same `planner` has completed two or more substantial revision rounds, or there is clear context pressure.
   - Only when rotating, retire the old `planner` via `manage_subagents`, then launch a fresh `planner` via `invoke_subagent`. Give it the new directive and instruct it to resume from `.research/SPEC.md`, `.research/STATE.md`, and the relevant entries in `.research/metrics.log` rather than replaying prior conversation or logs.
   - After each dispatch, end your turn immediately without calling more tools. While waiting for `planner`, do not use `schedule` to set timers or countdowns, and do not poll `manage_subagents`. This reactive wait preserves the ongoing multi-step plan: Antigravity automatically wakes you when `planner` completes or escalates.
3. **Handle `planner` Escalations**:
   - If `planner` pauses at its Decision Gate and returns design trade-offs, ambiguities, or a `plan-only` `.research/SPEC.md` draft, **do not silently guess on the user's behalf** for non-trivial choices. Present the options and your Advisor recommendation to the user, wait for confirmation, and dispatch `planner` to execute using the rules above.
   - Proceed to Phase 2 only when `planner` reports that it has completed Codex delegation, run host verification scripts, and produced `.research/latest.patch` and `.research/metrics.log`.
   - **Keep `planner` alive and idle throughout Phase 2/3 dual review.** Do not kill it when it returns before review, even if its last run means rotation is due on the next dispatch. An idle subagent costs no tokens, and Phase 4 may reuse it.

## Phase 2: Dual Peer Review (Session Reuse & Single Rubric Load)
Use the **`agy-codex-worker` MCP tools `start_codex_task` and `wait_codex_task`** for both reviewers. The standalone `codex-worker` skill is Codex-only and cannot run Carbon. If the MCP tools are unavailable, report that dual review is blocked; do not substitute a single review.

- **Defaults and overrides**:
  - **Reviewer 1 (Carbon)**: `backend="agy"`, `model="Gemini 4 Carbon (Medium)"`.
  - **Reviewer 2 (Astra)**: `backend="codex"`, `model="gpt-6.2-astra"`, `effort="medium"`.
  - Omit `effort` from every Carbon call, including initial launches, retries, and resumes. The model name already specifies Medium.
  - User instructions override project settings in `.research/review_sessions.json`, which override the defaults. Both `overrides.carbon` and `overrides.astra` may set `backend` and `model`; only `overrides.astra` may set `effort`. Ignore Carbon effort overrides from requests or existing project settings. Keep `mode="read-only"` even when overriding reviewer configuration.
- **Start or resume each reviewer**:
  - Pass the host's Antigravity `Conversation ID` from `<user_information>` as `conversation_id` on every start, including resumes. Set the effective `cwd` to the project containing the review artifacts.
  - For each reviewer without a usable session, call `start_codex_task` with `persist=true`, the effective reviewer settings, and this initial brief: read `<rubric_path>` once as the rubric, then audit `.research/SPEC.md`, `.research/latest.patch`, `.research/metrics.log`, and relevant source and `.tex` files, including task-relevant untracked files listed in the planner handoff. These local artifacts are the intake; the rubric's PDF/URL-only halt clause does not apply. Report all regressions, defects, and negative results candidly with evidence during this internal audit; the rubric's publication-framing advice does not limit internal findings. Include `Rubric loaded: <path actually read>` in the handoff only after successfully reading the rubric. If the read fails, report the path and error instead.
  - For a usable session, call `start_codex_task(session_id=...)` with the same backend, model, `mode="read-only"`, and effective `cwd` as at creation. Pass Astra's unchanged `effort`; omit `effort` for Carbon. Ask for review of the updated artifacts using the rubric already in that session; do not resend the rubric path or ask for a reread.
  - Launch **both reviewers before waiting**. Wait via `wait_codex_task` with `run_ids` and `wait_mode="any"`, then wait for the remaining run, or wait per `run_id`. Distinguish run IDs from session IDs, and collect both review results before arbitration.
- **Record and recover**:
  - Save a returned `session_id` as `carbon_session_id` or `astra_session_id` in `.research/review_sessions.json` only after that session's handoff explicitly confirms it read the rubric at the supplied path. Record the confirmed path alongside the ID. A returned ID alone is not proof; saved IDs without confirmation are not reusable.
  - On missing or failed confirmation, apply the sandbox fallback and rerun the initial brief for that reviewer in a fresh session. Do not use the normal resume prompt until rubric load is confirmed. Keep the other reviewer's confirmed session and result.
  - Preserve the full opaque `agy:<uuid>` handle for Carbon; it is not the host conversation ID. Keep existing overrides and record the current research task identity and each session's effective backend, model, mode, and `cwd` alongside the IDs. Record effective `effort` for Astra only.
  - Reuse session IDs only for the same research task and unchanged effective settings. Treat a Carbon session recorded with the old model name or an `effort` setting as unusable. If one reviewer is missing or fails, recover that reviewer independently (start a fresh session with the initial brief when the old one is unusable). Keep the other reviewer's valid session and result; never claim dual sign-off without both reviews.

## Phase 3: Multi-Turn Review Discussion & Arbitration
1. Compare the review findings from **Carbon** and **Astra**.
2. **Active Cross-Examination**: When a critique is ambiguous, overlooks constraints, or conflicts with the other review, use the same `agy-codex-worker` MCP tools to resume the relevant rubric-confirmed reviewer via `start_codex_task(session_id=...)` using the Phase 2 resume settings, including the host `conversation_id`. Collect results via `wait_codex_task`; when following up with both, launch both before waiting as in Phase 2. Use at most two debate rounds and do not resend the rubric.
3. Synthesize validated blockers, trade-offs, and your recommended action plan. Pause and align with the user whenever architectural trade-offs, experimental scope changes, or manuscript positioning decisions arise.

## Phase 4: Refinement & Re-Dispatch to `planner`
1. Package the agreed-upon fixes and improvements into a concise revision directive and apply the Phase 1 dispatch rules.
   - After review and arbitration, reuse the existing `planner` via `send_message` for the initial 1–2 same-milestone revision rounds while its context remains light and no Phase 1 rotation trigger applies. If a trigger applies, follow the Phase 1 rotation and checkpoint handoff instead.
   - End your turn immediately without calling more tools. While waiting for `planner`, do not use `schedule` to set timers or countdowns, and do not poll `manage_subagents`. Antigravity automatically wakes you when `planner` completes or escalates; handle escalations as in Phase 1.
2. Once `planner` updates the implementation, re-runs verification scripts, and refreshes `.research/latest.patch` and `.research/metrics.log`, loop back to **Phase 2 (Subsequent Reviews)** by resuming `carbon_session_id` and `astra_session_id` until all blocking issues are resolved and signed off.
