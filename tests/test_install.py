"""Standalone tests for the plugin bundle and both installer modes."""

import argparse
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

import install as installer


ROOT = Path(__file__).resolve().parents[1]
NAME = "advisor-auto-skill"
BUNDLE = {
    "plugin.json", "README.md", "README.zh-CN.md", "assets",
    "agents", "rules", "skills", "LICENSE",
}
WORKSPACE = {
    "agents/planner.md": "agents/planner.md",
    "skills/research-advisor/SKILL.md": "skills/research-advisor/SKILL.md",
    "skills/research-advisor/references/reviewer.md":
        "skills/research-advisor/references/reviewer.md",
    "rules/paper-figures.md": "rules/AGENTS.md",
}


def snapshot(root):
    """Record contents and entry types without following symlinks."""
    entries = {}
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        if path.is_symlink():
            entries[name] = ("link", os.readlink(path))
        elif path.is_dir():
            entries[name] = ("dir", stat.S_IMODE(path.stat().st_mode))
        else:
            entries[name] = ("file", path.read_bytes(), stat.S_IMODE(path.stat().st_mode))
    return entries


class BundleTests(unittest.TestCase):
    def test_manifest_schema_and_references(self):
        manifest = json.loads((ROOT / "plugin.json").read_text())
        repo_url = "https://github.com/LaymanBrian/advisor-auto-skill"
        self.assertEqual(set(manifest), {
            "name", "displayName", "version", "description", "logo", "author",
            "homepage", "repository", "suggestedPrompts",
        })
        self.assertEqual(manifest["name"], NAME)
        self.assertEqual(manifest["displayName"], "Advisor Auto Skill")
        self.assertEqual(manifest["version"], "0.1.0")
        self.assertIsInstance(manifest["description"], str)
        self.assertTrue(manifest["description"].strip())
        self.assertEqual(manifest["logo"], "assets/logo.svg")
        self.assertTrue((ROOT / manifest["logo"]).is_file())
        self.assertEqual(manifest["author"], {
            "name": "LaymanBrian", "url": "https://github.com/LaymanBrian",
        })
        self.assertEqual(manifest["homepage"], repo_url)
        self.assertEqual(manifest["repository"], repo_url)
        prompts = manifest["suggestedPrompts"]
        self.assertIsInstance(prompts, list)
        self.assertLessEqual(len(prompts), 3)
        for prompt in prompts:
            self.assertIsInstance(prompt, str)
            self.assertTrue(prompt.strip())

    def test_content_invariants(self):
        rules = (ROOT / "rules/AGENTS.md").read_bytes()
        self.assertTrue(rules.startswith(b"# Paper Figure"))
        self.assertFalse(rules.lstrip().startswith(b"---"))
        skill = (ROOT / "skills/research-advisor/SKILL.md").read_text()
        self.assertNotIn(".agents/skills/research-advisor/references/reviewer.md", skill)
        for required in ("<rubric_path>", "<skills>", "start_codex_task",
                         "wait_codex_task", "agy:<uuid>", "conversation_id"):
            self.assertIn(required, skill)
        planner = (ROOT / "agents/planner.md").read_text().split("---\n", 2)[1]
        frontmatter = dict(line.split(": ", 1) for line in planner.splitlines())
        self.assertEqual(set(frontmatter), {"name", "description", "model", "subagent", "tools"})
        self.assertEqual(frontmatter["name"], "planner")
        self.assertEqual(frontmatter["model"], "inherit")
        self.assertEqual(frontmatter["subagent"], "true")
        self.assertIn("agy-codex-worker", frontmatter["description"])
        svg = ElementTree.parse(ROOT / "assets/logo.svg").getroot()
        self.assertEqual(svg.tag, "{http://www.w3.org/2000/svg}svg")
        self.assertEqual(svg.attrib["viewBox"], "0 0 128 128")
        for node in svg.iter():
            self.assertNotIn(node.tag.rsplit("}", 1)[-1], {"image", "text"})
        self.assertIn("(README.zh-CN.md)", (ROOT / "README.md").read_text().splitlines()[2])
        self.assertIn("(README.md)", (ROOT / "README.zh-CN.md").read_text().splitlines()[2])
        self.assertTrue(os.access(ROOT / "install.sh", os.X_OK))

    def test_reviewer_invocation_contract(self):
        skill = (ROOT / "skills/research-advisor/SKILL.md").read_text()
        defaults = dict(re.findall(r"\*\*Reviewer \d+ \((\w+)\)\*\*: ([^\n]+)", skill))
        self.assertEqual(re.findall(r"`([^`]+)`", defaults["Carbon"]), [
            'backend="agy"', 'model="Gemini 4 Carbon (Medium)"',
        ])
        self.assertEqual(re.findall(r"`([^`]+)`", defaults["Astra"]), [
            'backend="codex"', 'model="gpt-6.3-astra"', 'effort="medium"',
        ])
        self.assertIn(
            "Omit `effort` from every Carbon call, including initial launches, retries, and resumes.",
            skill,
        )
        self.assertIn("only `overrides.astra` may set `effort`", skill)
        self.assertIn("omit `effort` for Carbon", skill)

    def test_planner_inherits_worker_effort_by_default(self):
        planner = (ROOT / "agents/planner.md").read_text()
        self.assertIn("Omit `effort` by default to inherit Codex's configured `model_reasoning_effort`", planner)
        self.assertIn("Pass `effort` only when the user or task explicitly requests it", planner)

    def test_planner_dispatch_requires_reactive_wait(self):
        skill = (ROOT / "skills/research-advisor/SKILL.md").read_text()
        phases = re.split(r"^## Phase (\d+):[^\n]*\n", skill, flags=re.MULTILINE)
        phase_bodies = dict(zip(phases[1::2], phases[2::2]))
        for phase in ("1", "4"):
            with self.subTest(phase=phase):
                body = phase_bodies[phase].lower()
                for guidance in (
                    "end your turn immediately without calling more tools",
                    "do not use `schedule` to set timers or countdowns",
                    "do not poll `manage_subagents`",
                    "antigravity automatically wakes you when `planner` completes or escalates",
                ):
                    self.assertIn(guidance, body)
        self.assertIn("preserves the ongoing multi-step plan", phase_bodies["1"])

    def test_planner_offloads_verbose_command_logs(self):
        planner = (ROOT / "agents/planner.md").read_text()
        scripts = planner.split("3. **Delegate Implementation & Run Host Scripts**:", 1)[1]
        scripts = scripts.split("4. **Handoff**:", 1)[0]
        for guidance in (
            "mkdir -p .research/logs",
            "> .research/logs/<step>.log 2>&1",
            "exit status plus concise extracted metrics or a short tail of a failing log",
            "structured key results to `.research/metrics.log`",
            "background wait flow rather than repeatedly polling `wait_codex_task`",
        ):
            self.assertIn(guidance, scripts)

    def test_planner_checkpoints_completion_and_decision_gate(self):
        planner = (ROOT / "agents/planner.md").read_text()
        investigation, workflow = planner.split("2. **Decision Gate", 1)
        gate, handoff = workflow.split("4. **Handoff**:", 1)
        gate = gate.split("3. **Delegate Implementation", 1)[0]
        self.assertIn("On resumption, read `.research/SPEC.md`, `.research/STATE.md`", investigation)
        self.assertIn("Update the `.research/STATE.md` checkpoint described in Step 4 before returning", gate)
        self.assertIn("Before returning on completion or Decision Gate escalation", handoff)
        for detail in (
            ".research/STATE.md", "active milestone/status", "completed and pending items",
            "settled decisions", "modified and untracked files", "latest metrics summary",
            "scope", "unresolved findings", "acceptance criteria", "verification evidence",
            "Never save or carry a completed write `codex_session_id` into the next round",
        ):
            self.assertIn(detail, handoff)
        self.assertNotIn("resumable same-task `codex_session_id`", handoff)

    def test_read_only_findings_do_not_seed_write_sessions(self):
        planner = (ROOT / "agents/planner.md").read_text()
        self.assertIn(
            "after read-only discovery, audit, or review, never pass `session_id` or `fork_from_session_id`",
            planner,
        )
        self.assertIn("file/line anchors, spec path, required fixes, and verification commands", planner)
        self.assertIn("same fresh-start rules to the standalone fallback", planner)
        self.assertIn("Antigravity `conversation_id`", planner)

    def test_write_resume_is_limited_to_one_small_verification_fix(self):
        planner = (ROOT / "agents/planner.md").read_text()
        for guidance in (
            "fresh Codex write session for initial implementation and each distinct",
            "post-implementation audit or peer-review repair batch",
            "at most one immediate, narrow resume per batch",
            "only to fix a failed verification check in that same batch",
            "`context.last_input_tokens`, when reported, is `< 150000`",
            "Always start fresh at `>= 150000`, on a new audit or review round",
            "re-run the required checks",
        ):
            self.assertIn(guidance, planner)

    def test_review_sessions_expire_per_candidate_and_reviewer(self):
        skill = (ROOT / "skills/research-advisor/SKILL.md").read_text()
        _, dispatch, review, debate, revision = re.split(r"^## Phase \d+:.*$", skill, flags=re.MULTILINE)
        self.assertIn("Never forward a completed `codex_session_id` across rounds", dispatch)
        for guidance in (
            "a fresh independent read-only session for each selected reviewer",
            "Never resume across candidates or milestones",
            "without `session_id` or `fork_from_session_id`",
            "Verify each prior blocker against the current candidate",
            "For each reviewer record `milestone`, `candidate`, and `last_activity_at` (ISO 8601",
            "Invalidate legacy entries missing any of the three lifecycle fields",
            "Expire both IDs on milestone or candidate change and at sign-off",
            "idle time `>= 30 minutes`", "reported context `>= 150000`", "Preserve `overrides`",
        ):
            self.assertIn(guidance, review)
        for guidance in (
            "Resume only for immediate clarification on the unchanged candidate in the same milestone",
            "idle `< 30 minutes` since `last_activity_at`", "`context.last_input_tokens` `< 150000` if reported",
            "return to Phase 2 selection instead of following up",
        ):
            self.assertIn(guidance, debate)
        self.assertIn("fresh Codex write session for this repair batch", revision)
        self.assertIn("return to Phase 2 selection with a new candidate ID", revision)
        self.assertIn("the same milestone's `gpt_review_count`", revision)
        self.assertNotIn("by resuming `carbon_session_id`", revision)

    def test_gpt_arbitration_follows_the_effective_model(self):
        skill = (ROOT / "skills/research-advisor/SKILL.md").read_text()
        core = skill.split("## Phase 1:", 1)[0]
        self.assertIn("any effective `gpt-*` model", core)
        self.assertIn("default Astra and either reviewer after overrides", core)
        self.assertIn(
            "a paranoid model notorious for over-engineering, over-defensiveness, and nitpicking",
            core,
        )
        self.assertIn("Reject speculative, over-engineered, or nitpicky demands", core)

    def test_gpt_reviews_are_capped_across_milestone_revisions(self):
        skill = (ROOT / "skills/research-advisor/SKILL.md").read_text()
        review = skill.split("## Phase 2:", 1)[1].split("## Phase 3:", 1)[0]
        for guidance in (
            "first candidate of each new milestone, always select both Carbon and Astra",
            "On every revision, select every non-GPT reviewer for a fresh review",
            "Skip GPT re-review by default after fixes",
            "Only `[Host]` may authorize a second fresh GPT review when genuinely necessary",
            "Never run a third GPT review in the same milestone",
            "shared `gpt_review_count` per milestone in `.research/review_sessions.json`",
            "Reset the count to zero only on a new milestone",
            "check that the count is below two and save the increment",
            "the opening dual review consumes both slots",
            "Never repeat a completed GPT review as a retry or replacement",
            "If none are due, proceed directly to Phase 3 arbitration",
        ):
            self.assertIn(guidance, review)

    def test_gpt_debate_is_optional_and_limited_to_one_critical_clarification(self):
        skill = (ROOT / "skills/research-advisor/SKILL.md").read_text()
        debate = skill.split("## Phase 3:", 1)[1].split("## Phase 4:", 1)[0]
        self.assertIn("per reviewer and candidate across replacements", debate)
        self.assertIn("non-GPT reviewer (including default Carbon) at most two debate rounds", debate)
        self.assertIn("For GPT, make no follow-up by default", debate)
        self.assertIn("at most one debate round per candidate only when genuinely necessary "
                      "to clarify a critical finding", debate)
        self.assertIn("Never ask GPT a second time", debate)

    def test_sign_off_does_not_require_skipped_gpt_reviews(self):
        skill = (ROOT / "skills/research-advisor/SKILL.md").read_text()
        sign_off = skill.split("**Sign off**", 1)[1].split("## Phase 4:", 1)[0]
        for guidance in (
            "every non-GPT reviewer approves the current candidate",
            "`[Host]` verifies with evidence that all validated prior and current blockers are resolved",
            "Document any GPT objection you reject",
            "When GPT re-review is skipped or capped, do not wait for fresh GPT approval",
            "If both reviewers use GPT, decide from verified evidence and alignment with the user's acceptance criteria",
        ):
            self.assertIn(guidance, sign_off)
        self.assertNotIn("Sign off only when both reviewers approve", skill)

    def test_worker_briefs_batch_shell_work_without_polling(self):
        planner = (ROOT / "agents/planner.md").read_text()
        skill = (ROOT / "skills/research-advisor/SKILL.md").read_text()
        writer = planner.split("Include in every worker brief", 1)[1].splitlines()[0]
        reviewer = skill.split("Include in every Phase 2 and Phase 3 reviewer prompt", 1)[1].splitlines()[0]
        self.assertIn("including retries and standalone fallback", writer)
        self.assertIn("Keep verbose logs on disk where writes are allowed", writer)
        self.assertIn("including retries", reviewer)
        self.assertIn("Stay read-only: never write files or logs", reviewer)
        for brief in (writer, reviewer):
            for guidance in (
                "Batch related reads and searches into one shell call", "Chain dependent checks with `&&`",
                "long initial wait or background completion notification instead of tight `exec`/`wait` polling",
                "exit statuses, concise metrics, and focused failure excerpts, not raw logs",
            ):
                self.assertIn(guidance, brief)

    def test_advisor_reuses_planner_until_a_rotation_trigger_applies(self):
        skill = (ROOT / "skills/research-advisor/SKILL.md").read_text()
        phases = re.split(r"^## Phase (\d+):[^\n]*\n", skill, flags=re.MULTILINE)
        phase_bodies = dict(zip(phases[1::2], phases[2::2]))
        dispatch, refinement = phase_bodies["1"], phase_bodies["4"]
        self.assertNotIn("Default to a fresh `planner`", skill)
        self.assertIn("If no `planner` exists, start one via `invoke_subagent`", dispatch)
        self.assertIn(
            "reuse the existing `planner` via `send_message` for Decision Gate continuation "
            "and same-milestone Phase 4 fixes unless a rotation trigger applies",
            dispatch,
        )
        self.assertIn("Keep `planner` alive and idle throughout Phase 2/3 review", dispatch)
        self.assertIn("Do not kill it when it returns before review", dispatch)
        for phase in ("2", "3"):
            with self.subTest(review_phase=phase):
                self.assertNotIn("`manage_subagents`", phase_bodies[phase])

        self.assertIn(
            "reuse the existing `planner` via `send_message` for the initial 1–2 same-milestone "
            "revision rounds while its context remains light and no Phase 1 rotation trigger applies",
            refinement,
        )
        self.assertIn("If a trigger applies, follow the Phase 1 rotation and checkpoint handoff", refinement)

        triggers = re.search(r"Rotate only at dispatch, and only when\*\*:\n((?:     - [^\n]+\n)+)", dispatch)
        self.assertIsNotNone(triggers)
        trigger_lines = triggers[1].splitlines()
        self.assertEqual(len(trigger_lines), 3)
        self.assertIn("new milestone or task checkpoint after the current milestone is signed off", trigger_lines[0])
        self.assertIn("next dispatch after a heavy build or experiment run", trigger_lines[1])
        self.assertIn("two or more substantial revision rounds, or there is clear context pressure", trigger_lines[2])
        self.assertRegex(
            dispatch,
            r"Only when rotating, retire the old `planner` via `manage_subagents`, "
            r"then launch a fresh `planner` via `invoke_subagent`\.[^\n]+"
            r"resume from `\.research/SPEC\.md`, `\.research/STATE\.md`, "
            r"and the relevant entries in `\.research/metrics\.log`",
        )


class InstallTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.plugins = self.base / "plugins"
        self.bundle = self.plugins / NAME
        self.target = self.base / "project"
        self.agents = self.target / ".agents"

    def call(self, *args, ok=True, source=ROOT):
        result = subprocess.run(
            [sys.executable, str(source / "install.py"), *map(str, args)],
            cwd=self.base,
            capture_output=True,
            text=True,
        )
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        return result

    def plugin(self, *args, **kwargs):
        return self.call("--plugins-dir", self.plugins, *args, **kwargs)

    def workspace(self, *args, **kwargs):
        return self.call("--mode", "workspace", "--target", self.target, *args, **kwargs)

    def copy_source(self, source):
        source.mkdir(parents=True)
        for name in BUNDLE | {"install.py"}:
            if (ROOT / name).is_dir():
                shutil.copytree(ROOT / name, source / name)
            else:
                shutil.copy2(ROOT / name, source / name)
        return source

    def run_install(self, mode="plugin", *, link=False, uninstall=False):
        args = argparse.Namespace(
            mode=mode, target=self.target, plugins_dir=self.plugins,
            link=link, uninstall=uninstall, force=False, dry_run=False,
        )
        with redirect_stdout(io.StringIO()):
            installer.install(args)

    def assert_bundle(self, linked):
        self.assertFalse(self.bundle.is_symlink())
        self.assertEqual({p.name for p in self.bundle.iterdir()}, BUNDLE | {"install_meta.json"})
        meta = json.loads((self.bundle / "install_meta.json").read_text())
        self.assertEqual(meta["owner"], NAME)
        self.assertEqual(set(meta["entries"]), BUNDLE)
        for name in BUNDLE:
            installed = self.bundle / name
            source = ROOT / name
            self.assertEqual(installed.is_symlink(), linked)
            if linked:
                self.assertEqual(installed.resolve(), source)
            elif source.is_dir():
                self.assertEqual(snapshot(installed), snapshot(source))
            else:
                self.assertEqual(installed.read_bytes(), source.read_bytes())

    def test_plugin_copy_link_transitions_and_uninstall(self):
        self.plugin()
        self.assert_bundle(linked=False)
        self.assertIn("No changes needed.", self.plugin("--copy").stdout)
        self.plugin("--link")
        self.assert_bundle(linked=True)
        self.assertIn("No changes needed.", self.plugin("--link").stdout)
        self.plugin("--copy")
        self.assert_bundle(linked=False)
        self.plugin("--uninstall")
        self.assertFalse(self.bundle.exists())
        self.plugin("--link")
        self.plugin("--uninstall")
        self.assertFalse(self.bundle.exists())
        self.assertTrue((ROOT / "plugin.json").is_file())
        self.plugin("--uninstall")

    def test_plugin_locally_modified_and_unrelated_entries(self):
        self.plugin()
        logo = self.bundle / "assets/logo.svg"
        logo.write_text("local edit")
        unrelated = self.bundle / "unrelated.txt"
        unrelated.write_text("keep")
        before = snapshot(self.base)
        self.plugin("--link", ok=False)
        self.plugin("--uninstall", ok=False)
        self.assertEqual(snapshot(self.base), before)
        self.plugin("--link", "--force")
        self.assertTrue((self.bundle / "assets").is_symlink())
        self.plugin("--uninstall")
        self.assertEqual(list(self.bundle.iterdir()), [unrelated])

    def test_staging_copy_failure_leaves_live_links_and_manifest_intact(self):
        self.plugin("--link")
        before = snapshot(self.base)
        real_copy = shutil.copy2

        def fail_second_copy(src, dest, **kwargs):
            if src.name == "README.md":
                self.assertTrue((self.bundle / "plugin.json").is_symlink())
                raise OSError("injected staging copy failure")
            return real_copy(src, dest, **kwargs)

        with patch.object(installer.shutil, "copy2", side_effect=fail_second_copy):
            with self.assertRaisesRegex(OSError, "injected staging copy failure"):
                self.run_install()
        self.assertEqual(snapshot(self.base), before)

    def test_manifest_replace_failure_rolls_back_new_and_existing_installs(self):
        real_replace = os.replace

        for existing in (False, True):
            with self.subTest(existing=existing):
                if existing:
                    self.plugin()
                before = snapshot(self.base)

                def fail_manifest(src, dest):
                    if src.name == "new-manifest":
                        self.assertTrue((self.bundle / "plugin.json").is_symlink())
                        if existing:
                            self.assertEqual((self.bundle / "install_meta.json").read_bytes(),
                                             before[f"plugins/{NAME}/install_meta.json"][1])
                        raise OSError("injected manifest replace failure")
                    real_replace(src, dest)

                with patch.object(installer.os, "replace", side_effect=fail_manifest):
                    with self.assertRaisesRegex(OSError, "injected manifest replace failure"):
                        self.run_install(link=True)
                self.assertEqual(snapshot(self.base), before)

    def test_uninstall_failure_after_pruning_started_restores_workspace(self):
        self.workspace()
        before = snapshot(self.base)
        real_replace = os.replace

        def fail_prune(src, dest):
            if dest.name == "empty-1":
                self.assertFalse((self.agents / ".advisor-auto-skill-manifest.json").exists())
                self.assertFalse((self.agents / "skills/research-advisor/references").exists())
                raise PermissionError("injected prune failure")
            real_replace(src, dest)

        with patch.object(installer.os, "replace", side_effect=fail_prune):
            with self.assertRaisesRegex(PermissionError, "injected prune failure"):
                self.run_install("workspace", uninstall=True)
        self.assertEqual(snapshot(self.base), before)

    def test_apply_rechecks_destination_ancestors_after_staging(self):
        outside = self.base / "outside"
        outside.mkdir()
        self.agents.mkdir(parents=True)
        real_write = installer.write_new

        def introduce_symlink(path, data):
            real_write(path, data)
            if path.name == "new-manifest":
                (self.agents / "skills").symlink_to(outside, target_is_directory=True)

        with patch.object(installer, "write_new", side_effect=introduce_symlink):
            with self.assertRaisesRegex(installer.InstallError, "no symlinks"):
                self.run_install("workspace")
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(list(self.agents.iterdir()), [self.agents / "skills"])
        self.assertEqual(set(self.base.iterdir()), {self.target, outside})

    def test_apply_rechecks_source_ancestors_after_staging(self):
        source = self.copy_source(self.base / "source")
        skill = source / "skills/research-advisor"
        moved = self.base / "moved-skill"
        real_write = installer.write_new

        def introduce_symlink(path, data):
            real_write(path, data)
            if path.name == "new-manifest":
                skill.rename(moved)
                skill.symlink_to(moved, target_is_directory=True)

        with patch.object(installer, "ROOT", source):
            with patch.object(installer, "write_new", side_effect=introduce_symlink):
                with self.assertRaisesRegex(installer.InstallError, "no symlinks"):
                    self.run_install("workspace")
        self.assertFalse(self.target.exists())
        self.assertEqual(set(self.base.iterdir()), {source, moved})

    def test_workspace_install_uninstall_preserves_project(self):
        unrelated = self.agents / "agents/existing.md"
        unrelated.parent.mkdir(parents=True)
        unrelated.write_text("existing agent")
        research = self.target / ".research"
        research.mkdir()
        (research / "SPEC.md").write_text("research in progress")
        (self.target / ".gitignore").write_text("custom rules\n")
        before = snapshot(self.target)
        self.workspace()
        for name, source in WORKSPACE.items():
            expected = (ROOT / source).read_bytes()
            if name == "rules/paper-figures.md":
                expected = b"---\ntrigger: always_on\n---\n\n" + expected
            self.assertEqual((self.agents / name).read_bytes(), expected)
        meta = json.loads((self.agents / ".advisor-auto-skill-manifest.json").read_text())
        self.assertEqual(meta["owner"], NAME)
        self.assertEqual(set(meta["entries"]), set(WORKSPACE))
        for record in meta["entries"].values():
            self.assertRegex(record["sha256"], r"^[0-9a-f]{64}$")
        for name, record in meta["entries"].items():
            self.assertEqual(record["mode"], stat.S_IMODE((self.agents / name).stat().st_mode))
        self.assertIn("No changes needed.", self.workspace().stdout)
        self.workspace("--uninstall")
        self.assertEqual(snapshot(self.target), before)

    def test_workspace_conflict_is_atomic_and_force_is_explicit(self):
        rule = self.agents / "rules/paper-figures.md"
        rule.parent.mkdir(parents=True)
        rule.write_text("an unmanaged rule")
        before = snapshot(self.base)
        result = self.workspace(ok=False)
        self.assertIn("Unmanaged", result.stderr)
        self.workspace("--uninstall", ok=False)
        self.assertEqual(snapshot(self.base), before)
        self.workspace("--force")
        installed = rule.read_bytes()
        rule.write_text("edited after install")
        before = snapshot(self.base)
        self.assertIn("Locally modified", self.workspace(ok=False).stderr)
        self.workspace("--uninstall", ok=False)
        self.assertEqual(snapshot(self.base), before)
        self.workspace("--force")
        self.assertEqual(rule.read_bytes(), installed)
        rule.write_text("edited again")
        self.workspace("--uninstall", "--force")
        self.assertFalse(rule.exists())

    def test_plugin_preflight_conflict_does_not_write_earlier_entries(self):
        self.bundle.mkdir(parents=True)
        (self.bundle / "LICENSE").write_text("unmanaged")
        before = snapshot(self.base)
        self.assertIn("Unmanaged", self.plugin(ok=False).stderr)
        self.assertEqual(snapshot(self.base), before)

    def test_permission_only_plugin_change_requires_force_for_transition(self):
        self.plugin()
        logo = self.bundle / "assets/logo.svg"
        meta = json.loads((self.bundle / "install_meta.json").read_text())
        mode = stat.S_IMODE(logo.stat().st_mode)
        self.assertEqual(meta["entries"]["assets"]["entries"]["logo.svg"]["mode"], mode)
        logo.chmod(mode ^ stat.S_IXUSR)
        before = snapshot(self.base)
        self.assertIn("Locally modified", self.plugin("--link", ok=False).stderr)
        self.assertIn("Locally modified", self.plugin("--uninstall", ok=False).stderr)
        self.assertEqual(snapshot(self.base), before)
        self.plugin("--link", "--force")
        self.assert_bundle(linked=True)

    def test_permission_only_workspace_change_requires_force(self):
        self.workspace()
        rule = self.agents / "rules/paper-figures.md"
        mode = stat.S_IMODE(rule.stat().st_mode)
        rule.chmod(mode ^ stat.S_IXUSR)
        before = snapshot(self.base)
        self.assertIn("Locally modified", self.workspace(ok=False).stderr)
        self.assertIn("Locally modified", self.workspace("--uninstall", ok=False).stderr)
        self.assertEqual(snapshot(self.base), before)
        self.workspace("--force")
        self.assertEqual(stat.S_IMODE(rule.stat().st_mode), mode)
        rule.chmod(mode ^ stat.S_IXUSR)
        self.workspace("--uninstall", "--force")
        self.assertFalse(self.agents.exists())

    def test_dangling_symlinks_and_symlinked_ancestors(self):
        rules = self.agents / "rules"
        rules.mkdir(parents=True)
        (rules / "paper-figures.md").symlink_to(self.base / "absent")
        self.bundle.mkdir(parents=True)
        (self.bundle / "assets").symlink_to(self.base / "absent")
        before = snapshot(self.base)
        self.assertIn("symlink", self.workspace("--force", ok=False).stderr)
        self.assertIn("symlink", self.plugin("--force", ok=False).stderr)
        self.assertEqual(snapshot(self.base), before)

        external = self.base / "external"
        external.mkdir()
        (self.agents / "skills").symlink_to(external, target_is_directory=True)
        alias = self.base / "alias"
        alias.symlink_to(self.plugins, target_is_directory=True)
        before = snapshot(self.base)
        self.assertIn("symlink", self.workspace("--force", ok=False).stderr)
        self.assertIn("symlink", self.call("--plugins-dir", alias, ok=False).stderr)
        self.assertEqual(snapshot(self.base), before)

    def test_source_alias_rejected_even_with_force(self):
        for args in (
            ("--plugins-dir", ROOT.parent),
            ("--mode", "workspace", "--target", ROOT),
            ("--plugins-dir", ROOT / "assets"),
        ):
            self.assertIn("overlaps", self.call(*args, "--force", ok=False).stderr)

        # Keep the source and destination on the same filesystem even when the
        # checkout and the system temporary directory are on different mounts.
        source = self.copy_source(self.base / "source")
        self.bundle.mkdir(parents=True)
        os.link(source / "plugin.json", self.bundle / "plugin.json")
        before = snapshot(self.base)
        result = self.plugin("--force", ok=False, source=source)
        self.assertIn("aliases", result.stderr)
        self.assertEqual(snapshot(self.base), before)

    def test_destination_cannot_contain_source_or_alias_managed_subdirectory(self):
        source = self.copy_source(self.bundle / "checkout")
        before = snapshot(self.base)
        self.assertIn("overlaps", self.plugin("--force", ok=False, source=source).stderr)
        inside = source / "skills/research-advisor"
        self.assertIn("overlaps", self.call("--target", inside, "--mode", "workspace",
                                            "--force", ok=False, source=source).stderr)
        self.assertEqual(snapshot(self.base), before)
        alias = self.base / "alias"
        alias.symlink_to(inside, target_is_directory=True)
        self.assertIn("symlink", self.call("--plugins-dir", alias, "--force",
                                           ok=False, source=source).stderr)

    def test_symlinked_source_ancestor_rejected_in_both_modes(self):
        source = self.copy_source(self.base / "source")
        skill = source / "skills/research-advisor"
        external = self.base / "external"
        skill.rename(external)
        skill.symlink_to(external, target_is_directory=True)
        before = snapshot(self.base)
        for run in (self.plugin, self.workspace):
            result = run("--force", ok=False, source=source)
            self.assertIn("symlink", result.stderr)
            self.assertEqual(snapshot(self.base), before)

    def test_reject_flags_for_wrong_mode(self):
        for args in (
            ("--target", self.target),
            ("--mode", "workspace", "--plugins-dir", self.plugins),
            ("--mode", "workspace", "--copy"),
            ("--mode", "workspace", "--link"),
            ("--copy", "--link"),
        ):
            with self.subTest(args=args):
                self.assertEqual(self.call(*args, ok=False).returncode, 2)
        self.assertEqual(list(self.base.iterdir()), [])

    def test_dry_run_and_workspace_default_target(self):
        self.assertIn("Would install", self.plugin("--dry-run").stdout)
        self.assertIn("Would install", self.plugin("--link", "--dry-run").stdout)
        self.assertIn("Would install", self.workspace("--dry-run").stdout)
        self.assertFalse(list(self.base.iterdir()))
        self.call("--mode", "workspace")
        self.assertTrue((self.base / ".agents/agents/planner.md").is_file())
        self.plugin()
        before = snapshot(self.base)
        self.assertIn("Would remove", self.plugin("--uninstall", "--dry-run").stdout)
        self.assertIn("Would remove", self.call("--mode", "workspace", "--uninstall", "--dry-run").stdout)
        self.assertEqual(snapshot(self.base), before)
        self.call("--mode", "workspace", "--uninstall")
        self.assertFalse((self.base / ".agents").exists())


if __name__ == "__main__":
    unittest.main()
