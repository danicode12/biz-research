import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import setup


class SetupTest(unittest.TestCase):
    def test_usage_fresh_needs_a_file_written_this_session(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "research").mkdir()
            usage = Path(d) / "research" / ".usage.json"
            with mock.patch.object(setup, "claude_process", return_value=(1, "Sun Nov  8 01:00:00 2026")):
                self.assertFalse(setup.usage_fresh(d)[0])
                later = setup._ps_time("Sun Nov  8 01:00:00 2026") + timedelta(minutes=5)
                usage.write_text(json.dumps({"ts": later.strftime("%Y-%m-%dT%H:%M:%SZ")}))
                self.assertTrue(setup.usage_fresh(d)[0])
                usage.write_text(json.dumps({"ts": "2020-01-01T00:00:00Z"}))
                self.assertIn("older than this session", setup.usage_fresh(d)[1])

    def test_ps_time_is_utc_whatever_the_local_zone(self):
        # common.process_start runs ps with TZ=UTC, so lstart is UTC and must not be read as local time
        old = os.environ.get("TZ")
        os.environ["TZ"] = "America/Puerto_Rico"
        time.tzset()
        try:
            self.assertEqual(setup._ps_time("Sun Nov  8 01:00:00 2026"), datetime(2026, 11, 8, 1, tzinfo=timezone.utc))
        finally:
            if old is None:
                del os.environ["TZ"]
            else:
                os.environ["TZ"] = old
            time.tzset()

    def test_wave_lint(self):
        self.assertEqual(setup.wave_lint(), [])
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "w.js"
            bad.write_text("export const meta = {\n  name: `x`,\n}\nconst t = Date.now()\n")
            self.assertEqual(setup.wave_lint(bad), ["meta is not a pure literal", "uses Date.now"])

    def test_smoke_run_prepares_three_stub_jobs_and_checks_them(self):
        with tempfile.TemporaryDirectory() as d:
            run, args = setup.prepare_smoke(d)
            self.assertEqual([j["id"] for j in args["jobs"]], ["w01", "w02", "w03"])
            self.assertEqual((args["run"], args["typed"], args["jobs"][0]["role"]), (str(run), [], "smoke"))
            self.assertFalse(setup.smoke_check(run)[0])
            for i, j in enumerate(("w01", "w02", "w03"), 1):  # what the stub agents write
                (run / "deliverables" / f"smoke-{i}.md").write_text(f"ok {j}")
                (run / "jobs" / f"{j}.result.json").write_text(json.dumps(
                    {"status": "complete", "outputs": [f"deliverables/smoke-{i}.md"]}))
            self.assertEqual(setup.smoke_check(run), (True, {"w01": "done", "w02": "done", "w03": "done"}))
            again, _ = setup.prepare_smoke(d)
            self.assertEqual(len(list((again / "jobs").glob("w*.json"))), 3)  # a fresh smoke run each time

    def test_configure_merges_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            sl = Path(d) / ".claude" / "settings.local.json"
            sl.parent.mkdir()
            sl.write_text(json.dumps({"permissions": {"allow": ["Bash(git *)"]}, "autoContinueAtUsageLimit": True}))
            changed = setup.configure(d)
            s = json.loads(sl.read_text())
            self.assertEqual(s["env"]["CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION"], "100000")
            self.assertEqual(s["workflowSizeGuideline"], "unrestricted")
            self.assertIn("Bash(git *)", s["permissions"]["allow"])
            self.assertIn("WebSearch", s["permissions"]["allow"])
            self.assertIn("Edit(research/**)", s["permissions"]["allow"])
            self.assertIn("Edit(research/**/ledger.csv)", s["permissions"]["deny"])
            for rule in ("Edit(research/.fc-*.json)", "Edit(research/**/log.jsonl)"):  # final review (C minor 3)
                self.assertIn(rule, s["permissions"]["deny"])
            self.assertNotIn("autoContinueAtUsageLimit", s)
            self.assertTrue(changed)
            self.assertEqual(setup.configure(d), [])

    def test_check_reports_unconfigured_project(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(any("configure" in p for p in setup.check(d)))
            setup.configure(d)
            self.assertFalse(any("configure" in p for p in setup.check(d)))

    def test_allow_rules_cover_symlinked_install(self):
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as proj:
            link = os.path.join(os.path.realpath(d), "link")
            os.symlink(root, link)
            subprocess.run([sys.executable, f"{link}/scripts/setup.py", "configure", proj],
                           check=True, capture_output=True)
            allow = json.loads((Path(proj) / ".claude" / "settings.local.json").read_text())["permissions"]["allow"]
            self.assertIn(f"Bash(python3 {link}/scripts/*)", allow)
            self.assertIn(f"Bash(python3 {root}/scripts/*)", allow)

    def test_configure_adds_the_skill_folder_so_workflow_accepts_wave_js(self):
        # Task 22: Workflow refuses scriptPath <S>/engine/wave.js unless the folder is the project or an added directory
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as proj:
            link = os.path.join(os.path.realpath(d), "link")
            os.symlink(root, link)
            subprocess.run([sys.executable, f"{link}/scripts/setup.py", "configure", proj],
                           check=True, capture_output=True)
            perms = json.loads((Path(proj) / ".claude" / "settings.local.json").read_text())["permissions"]
            for form in (link, str(root)):  # the conductor may pass either path form
                self.assertIn(form, perms["additionalDirectories"])
                self.assertIn(f"Edit(/{form}/**)", perms["deny"])  # added to read, never to edit

    def test_configure_disables_the_plugins_this_install_lists_for_research_projects(self):
        # Task 23: the owner's "ponytail" plugin told every research agent to be minimal; the owner chose to turn it off
        # in research projects only. The list is this install's own (config/local.json, never committed).
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as cfg:
            local = Path(cfg) / "local.json"
            with mock.patch.object(setup, "LOCAL_CONFIG", local):
                setup.configure(d)  # no local file: nothing disabled
                s = json.loads((Path(d) / ".claude" / "settings.local.json").read_text())
                self.assertNotIn("enabledPlugins", s)
                local.write_text(json.dumps({"disable_plugins_in_research_projects": ["ponytail@ponytail"]}))
                self.assertIn("enabledPlugins.ponytail@ponytail=false", setup.configure(d))
                s = json.loads((Path(d) / ".claude" / "settings.local.json").read_text())
                self.assertEqual(s["enabledPlugins"], {"ponytail@ponytail": False})
                self.assertEqual(setup.configure(d), [])

    def test_check_reports_a_project_without_the_skill_folder_added(self):
        with tempfile.TemporaryDirectory() as d:
            setup.configure(d)
            sl = Path(d) / ".claude" / "settings.local.json"
            s = json.loads(sl.read_text())
            del s["permissions"]["additionalDirectories"]  # a project configured before this fix
            sl.write_text(json.dumps(s))
            self.assertTrue(any("additionalDirectories" in p and "configure" in p for p in setup.check(d)))

    def test_check_reports_bad_json(self):
        with tempfile.TemporaryDirectory() as d:
            sl = Path(d) / ".claude" / "settings.local.json"
            sl.parent.mkdir()
            sl.write_text("{bad")
            self.assertTrue(any("is not valid JSON settings" in p for p in setup.check(d)))

    def test_configure_does_not_rewrite_when_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            setup.configure(d)
            sl = Path(d) / ".claude" / "settings.local.json"
            before = sl.stat().st_mtime_ns
            self.assertEqual(setup.configure(d), [])
            self.assertEqual(sl.stat().st_mtime_ns, before)

    def test_configure_refuses_invalid_json_with_a_message(self):
        with tempfile.TemporaryDirectory() as d:
            sl = Path(d) / ".claude" / "settings.local.json"
            sl.parent.mkdir()
            for bad in ("{bad", '{"env": []}'):
                sl.write_text(bad)
                with self.assertRaises(SystemExit) as cm:
                    setup.configure(d)
                self.assertIn("not valid JSON settings", str(cm.exception))
                self.assertEqual(sl.read_text(), bad)


    def test_host_warnings(self):
        outs = {"pmset": "Now drawing from 'Battery Power'\n", "ioreg": '"AppleClamshellState" = No\n'}
        with mock.patch.object(setup, "_out", side_effect=lambda cmd: outs[cmd[0]]):
            w = setup.host_warnings()
        self.assertEqual(len(w), 1)
        self.assertIn("battery", w[0])
        with mock.patch.object(setup, "_out", return_value="Now drawing from 'AC Power'\n"):
            self.assertEqual(setup.host_warnings(), [])

    def test_keep_awake_holds_caffeinate_once(self):
        with mock.patch.object(setup, "claude_process", return_value=(4242, "Sun")), \
                mock.patch.object(setup, "_out", return_value=""), \
                mock.patch.object(setup.subprocess, "Popen") as popen:
            self.assertEqual(setup.keep_awake()["detail"], "started")
            self.assertEqual(popen.call_args[0][0], ["caffeinate", "-i", "-w", "4242"])
        with mock.patch.object(setup, "claude_process", return_value=(4242, "Sun")), \
                mock.patch.object(setup, "_out", return_value="999\n"), \
                mock.patch.object(setup.subprocess, "Popen") as popen:
            self.assertEqual(setup.keep_awake()["detail"], "already held")
            popen.assert_not_called()
        with mock.patch.object(setup, "claude_process", return_value=None):
            self.assertFalse(setup.keep_awake()["ok"])

    @mock.patch.dict(os.environ, {"CLAUDE_CODE_PLUGIN_DIRS": ""})  # never this machine's own settings
    def test_mod_warnings_read_only_preflight(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as proj, \
                mock.patch.object(setup, "MANAGED", Path(home) / "managed-settings.json"):
            h = Path(home)
            (h / ".claude" / "skills").mkdir(parents=True)
            os.symlink(setup.SKILL_DIR, h / ".claude" / "skills" / "biz-research")
            (h / ".claude.json").write_text(json.dumps({"cachedGrowthBookFeatures": {"tengu_plugin_hooks_modules": True}}))
            self.assertEqual(setup.mod_warnings(proj, home), [])
            (h / ".claude" / "settings.json").write_text(json.dumps(
                {"disableAllHooks": True, "env": {"CLAUDE_CODE_PLUGIN_DIRS": str(setup.SKILL_DIR)}}))
            (h / ".claude" / "plugins").mkdir()
            (h / ".claude" / "plugins" / "installed_plugins.json").write_text(
                json.dumps({"version": 2, "plugins": {"biz-research@mkt": []}}))
            (h / ".claude.json").write_text("{}")
            w = " | ".join(setup.mod_warnings(proj, home))
            for needle in ("disableAllHooks", "switched off", "CLAUDE_CODE_PLUGIN_DIRS", "marketplace plugin"):
                self.assertIn(needle, w)

    @mock.patch.dict(os.environ, {"CLAUDE_CODE_PLUGIN_DIRS": ""})
    def test_mod_warnings_project_install_needs_trust(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as proj, \
                mock.patch.object(setup, "MANAGED", Path(home) / "managed-settings.json"):
            p = Path(proj).resolve()
            (p / ".claude" / "skills").mkdir(parents=True)
            os.symlink(setup.SKILL_DIR, p / ".claude" / "skills" / "biz-research")
            flag = {"cachedGrowthBookFeatures": {"tengu_plugin_hooks_modules": True}}
            (Path(home) / ".claude.json").write_text(json.dumps(flag))
            self.assertIn("trusted", " ".join(setup.mod_warnings(p, home)))
            (Path(home) / ".claude.json").write_text(json.dumps({**flag, "projects": {str(p): {"hasTrustDialogAccepted": True}}}))
            self.assertEqual(setup.mod_warnings(p, home), [])

    def test_configure_creates_the_research_folder_and_its_marker(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(any("created" in c for c in setup.configure(d)))
            self.assertTrue((Path(d) / "research" / ".biz-research").is_file())

    @mock.patch.dict(os.environ, {"CLAUDE_CODE_PLUGIN_DIRS": ""})
    def test_mod_warnings_managed_policy_and_process_env(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as proj, tempfile.TemporaryDirectory() as clone, \
                mock.patch.object(setup, "MANAGED", Path(home) / "managed-settings.json"):
            h = Path(home)
            (h / ".claude" / "skills").mkdir(parents=True)
            os.symlink(setup.SKILL_DIR, h / ".claude" / "skills" / "biz-research")
            (h / ".claude.json").write_text(json.dumps({"cachedGrowthBookFeatures": {"tengu_plugin_hooks_modules": True}}))
            (h / "managed-settings.json").write_text(json.dumps({"allowManagedHooksOnly": True}))
            self.assertIn("managed", " ".join(setup.mod_warnings(proj, home)))
            (h / "managed-settings.json").unlink()
            with mock.patch.dict(os.environ, {"CLAUDE_CODE_PLUGIN_DIRS": str(setup.SKILL_DIR)}):
                self.assertIn("names this skill", " ".join(setup.mod_warnings(proj, home)))
            (Path(clone) / ".claude-plugin").mkdir()
            (Path(clone) / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "biz-research"}))
            with mock.patch.dict(os.environ, {"CLAUDE_CODE_PLUGIN_DIRS": f"/nonexistent:{clone}"}):
                self.assertIn("another biz-research copy", " ".join(setup.mod_warnings(proj, home)))

    @mock.patch.dict(os.environ, {"CLAUDE_CODE_PLUGIN_DIRS": ""})
    def test_mod_warnings_parent_trust_and_wrong_types(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as proj, \
                mock.patch.object(setup, "MANAGED", Path(home) / "managed-settings.json"):
            parent = Path(proj).resolve()
            sub = parent / "sub"
            (sub / ".claude" / "skills").mkdir(parents=True)
            os.symlink(setup.SKILL_DIR, sub / ".claude" / "skills" / "biz-research")
            flag = {"cachedGrowthBookFeatures": {"tengu_plugin_hooks_modules": True}}
            (Path(home) / ".claude.json").write_text(json.dumps({**flag, "projects": {str(parent): {"hasTrustDialogAccepted": True}}}))
            self.assertEqual(setup.mod_warnings(sub, home), [])
            (Path(home) / ".claude.json").write_text(json.dumps({"projects": [], "cachedGrowthBookFeatures": []}))
            (Path(home) / ".claude").mkdir(exist_ok=True)
            (Path(home) / ".claude" / "settings.json").write_text(json.dumps({"env": []}))
            (Path(home) / ".claude" / "plugins").mkdir()
            (Path(home) / ".claude" / "plugins" / "installed_plugins.json").write_text(json.dumps({"plugins": []}))
            w = " ".join(setup.mod_warnings(sub, home))
            self.assertIn("trusted", w)
            self.assertIn("switched off", w)

    def test_configure_refuses_a_file_named_research(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "research").write_text("x")
            with self.assertRaises(SystemExit) as c:
                setup.configure(d)
            self.assertIn("is a file", str(c.exception))

    def test_a_missing_jina_key_or_contact_is_a_warning(self):  # B F4
        with mock.patch.object(setup, "key", return_value=None):
            w = " | ".join(setup.key_warnings())
        for needle in ("JINA_API_KEY", "BIZR_CONTACT"):
            self.assertIn(needle, w)
        self.assertIn("every site fetch.py reads", w)  # M6: the owner knows where the email goes
        with mock.patch.object(setup, "key", return_value="x"):
            self.assertEqual(setup.key_warnings(), [])
        for rule in ("Edit(research/.jina-slots)", "Edit(research/**/sources/fetch-log.jsonl)"):  # script-written files
            self.assertIn(rule, setup.DENY)

    # B F10: a plugin's SubagentStart hook told every research agent to be minimal, and nothing noticed
    def test_plugins_and_hooks_that_add_context_to_agents_are_named(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as proj:
            h, p = Path(home), Path(proj)
            loud = h / "cache" / "ponytail"
            (loud / ".claude-plugin").mkdir(parents=True)
            (loud / "hooks").mkdir()
            (loud / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "ponytail", "hooks": "./hooks/x.json"}))
            (loud / "hooks" / "x.json").write_text(json.dumps({"hooks": {"SubagentStart": [{"hooks": []}], "PreToolUse": [{}]}}))
            quiet = h / "cache" / "quiet"
            (quiet / "hooks").mkdir(parents=True)
            (quiet / "hooks" / "hooks.json").write_text(json.dumps({"hooks": {"SessionStart": [{}], "PostToolUse": [{}]}}))
            (h / ".claude" / "plugins").mkdir(parents=True)
            (h / ".claude" / "plugins" / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {
                "ponytail@ponytail": [{"installPath": str(loud)}], "quiet@m": [{"installPath": str(quiet)}]}}))
            user = h / ".claude" / "settings.json"
            user.write_text(json.dumps({"enabledPlugins": {"ponytail@ponytail": True, "quiet@m": True},
                                        "hooks": {"UserPromptSubmit": [{"hooks": []}]}}))
            self.assertEqual(setup.context_hooks(p, h), [("settings", str(user), ["UserPromptSubmit"]),
                                                        ("plugin", "ponytail@ponytail", ["SubagentStart"])])
            w = " ".join(setup.context_hook_warnings(p, h))
            for needle in ("--disable-plugin ponytail@ponytail", "disable_plugins_in_research_projects", str(setup.LOCAL_CONFIG)):
                self.assertIn(needle, w)
            with mock.patch.object(setup, "LOCAL_CONFIG", h / "no-local.json"):  # no install-wide list
                self.assertIn("enabledPlugins.ponytail@ponytail=false", setup.configure(p, disable=["ponytail@ponytail"]))
                self.assertNotIn("enabledPlugins.ponytail@ponytail=false", setup.configure(p, disable=["ponytail@ponytail"]))
                with self.assertRaises(SystemExit):
                    setup.configure(p, disable=["ponytail"])  # an id is name@marketplace, as the warning prints it
            local = json.loads((p / ".claude" / "settings.local.json").read_text())
            self.assertEqual(local["enabledPlugins"], {"ponytail@ponytail": False})
            self.assertTrue(json.loads(user.read_text())["enabledPlugins"]["ponytail@ponytail"])  # never the user's file
            self.assertEqual([src for _, src, _ in setup.context_hooks(p, h)], [str(user)])  # off in this project

if __name__ == "__main__":
    unittest.main()
