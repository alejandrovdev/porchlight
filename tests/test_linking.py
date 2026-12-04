"""Tests of `setup`, `init` and `deinit`: the screens each one asks, what it writes and what
it asks of launchd. The person is a stand-in that presses keys, the Mac a stand-in and the
configuration a scratch file: no curses starts, nothing is loaded and no session runs."""

import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from porchlight import agents, cli, config, linking, names
from porchlight.atoms import tools, transcripts, worktrees
from porchlight.features import ready_sessions
from porchlight.ui.widgets import BACKSPACE, CTRL_C, DOWN, ENTER, ESC, SPACE, UP, Choice, Confirm, TextField
from tests import standins
from tests.test_doctor import HELP, MODES

A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
LIVE = "cse_01AAA"
SERVICE = standins.LABEL
SHOP = standins.LABEL + ".server.shop"
BLOG = standins.LABEL + ".server.blog"
CLAUDE_HELP = "/tools/claude --help"
NEXT_READY = (
    "Next: on the phone, the ready session appears in the app's session list. See it here with: porchlight status"
)
NEXT_SERVER = "Next: on the phone, create a session on this Mac from the app. See it here with: porchlight status"
NEXT_INIT = "Next: in a project's folder, run: porchlight init"
NOTHING_INSTALLED = "Nothing is installed from here: install what is missing yourself."
WARNING = (
    "Warning: porchlight can install what is missing with Homebrew on the next screen. It downloads software from "
    "the internet, a cask may ask for your password, and Claude Code still needs you to sign in by running `claude`."
)
INSTALL = "Install what is missing"
SIGN_IN = "Sign in to Claude Code by running `claude` once."


class Linking(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.root = Path(os.path.realpath(self.scratch.name))
        self.file = self.root / "config.toml"
        self.mac = standins.StandInMac(self.root, standins.Terminal())
        self.mac.outputs[CLAUDE_HELP] = HELP
        self.repositories = []
        self.without_commits = []  # repositories where nothing was committed yet (`git init` alone)
        self.mac.git_runner.answers = self.git
        self.printed = []
        self.errors = ""
        self.keys = None

    def tearDown(self):
        self.scratch.cleanup()

    def repository(self, name):
        """A folder that git takes for a repository's top level."""
        folder = self.root / name
        folder.mkdir(parents=True, exist_ok=True)
        self.repositories.append(folder)
        return folder

    def git(self, words):
        asked = Path(words[words.index("-C") + 1])
        top = next((folder for folder in self.repositories if asked == folder or folder in asked.parents), None)
        outside = standins.result(128, stderr="fatal: not a git repository (or any of the parent directories): .git\n")
        if "--show-toplevel" in words:
            return standins.result(stdout=str(top) + "\n") if top else outside
        if "show-ref" in words:
            return outside if top is None else standins.result(1 if top in self.without_commits else 0)
        if "symbolic-ref" in words:
            return standins.result(stdout="origin/main\n")

    def configure(self, terminal="warp", defaults=config.Defaults(), **projects):
        """Write a configuration: each project with the features given, in a repository of its own."""
        configured = []
        for name, features in projects.items():
            folder = self.repository(name)
            configured.append(config.Project(name, str(folder), "plan", config.ordered(features), None, name))
        configuration = config.Config(terminal, tuple(configured), defaults)
        config.save(configuration, self.file)
        return configuration

    def run_cli(self, *arguments, keys=None):
        """Run a command against the scratch configuration, the keys pressed by `keys` (by
        default nobody is at a terminal): its exit code."""
        self.keys = keys if keys is not None else standins.Keys(terminal=False)
        words = list(arguments) + ["--config", str(self.file)]
        errors, output = io.StringIO(), io.StringIO()
        with redirect_stderr(errors), redirect_stdout(output):
            code = cli.main(words, mac=self.mac, out=self.printed.append, asker=self.keys)
        self.errors = errors.getvalue()
        self.printed.extend(output.getvalue().splitlines())
        return code

    def saved(self):
        return config.load(self.file)

    def files(self):
        return sorted(path.name for path in (self.root / "agents").glob("*.plist"))


class Setup(Linking):
    def test_asks_the_prerequisites_the_terminal_the_mode_the_features_and_a_summary(self):
        keys = standins.Keys(ENTER, ENTER, DOWN, DOWN, DOWN, ENTER, ENTER, ENTER, "y")

        self.assertEqual(self.run_cli("setup", keys=keys), 0)

        self.assertEqual(
            keys.titles(),
            ["Prerequisites", "Terminal", "Default permission mode", "Default features", "Keep the Mac awake", "Summary"],
        )
        self.assertEqual(self.saved(), config.Config("warp", (), config.Defaults("manual", config.PRESETS["recommended"])))
        self.assertEqual(self.mac.launchctl.did(), [], "no project: nothing to load")
        self.assertEqual(self.printed[-1], "Next: in a project's folder, run: porchlight init")

    def test_asks_when_to_keep_the_mac_awake_once_a_default_feature_or_a_project_has_keep_awake(self):
        keys = standins.Keys(ENTER, ENTER, ENTER, ENTER, DOWN, ENTER, "y")

        self.assertEqual(self.run_cli("setup", keys=keys), 0)

        self.assertEqual(
            keys.titles(),
            ["Prerequisites", "Terminal", "Default permission mode", "Default features", "Keep the Mac awake", "Summary"],
        )
        self.assertEqual([item.value for item in keys.last("Keep the Mac awake").items], ["always", "plugged-in"])
        self.assertEqual(self.saved().keep_awake, "plugged-in")
        self.assertIn("Keep the Mac awake: only on AC power", keys.last("Summary").body)

    def test_keep_awake_is_not_asked_when_nothing_has_the_feature(self):
        self.assertEqual(self.run_cli("setup", "--feature", "server", "--terminal", "warp", "--permission-mode", "plan", "--yes"), 0)

        self.assertIsNone(self.saved().keep_awake, "nothing chosen: nothing written")

    def test_the_keep_awake_flag_answers_its_screen(self):
        self.assertEqual(self.run_cli("setup", "--terminal", "warp", "--permission-mode", "plan", "--keep-awake", "plugged-in", "--yes"), 0)
        self.assertEqual(self.saved().keep_awake, "plugged-in")

        self.assertEqual(self.run_cli("setup", "--yes"), 0)
        self.assertEqual(self.saved().keep_awake, "plugged-in", "a later setup starts from it")

    def test_the_prerequisites_are_the_doctor_checks_of_each_tool_and_terminal_app_and_nothing_is_installed(self):
        del self.mac.found["tmux"]
        self.mac.apps["warp"].is_installed = False
        keys = standins.Keys("q")

        self.assertEqual(self.run_cli("setup", keys=keys), 1)

        body = keys.last("Prerequisites").body
        self.assertIn("ok       Claude Code (claude) at /tools/claude", body)
        self.assertIn("ok       git at /tools/git", body)
        self.assertIn("missing  tmux: install it with: brew install tmux", body)
        self.assertTrue([line for line in body if line.startswith("missing  Warp: install the Warp app")], body)
        self.assertIn("ok       Apple-terminal, a terminal tabs can open in", body, "each supported terminal app is checked")
        self.assertEqual((self.mac.git_runner.calls, self.mac.tmux_runner.calls, self.mac.spawned), ([], [], []))

    def test_the_terminal_screen_lists_the_supported_terminals_and_marks_the_installed_ones(self):
        keys = standins.Keys(ENTER, "q")
        self.run_cli("setup", keys=keys)

        terminals = keys.last("Terminal")
        self.assertEqual([item.value for item in terminals.items], ["warp", "apple-terminal", "none"])
        self.assertEqual(terminals.items[0].note, "installed")
        self.assertEqual(terminals.current, None, "a first setup starts on the first terminal, not on none")

        self.mac.apps["warp"].is_installed = False
        keys = standins.Keys(ENTER, "q")
        self.run_cli("setup", keys=keys)

        self.assertEqual(keys.last("Terminal").items[0].note, "not installed")

    def test_choosing_no_terminal_saves_none_and_a_rerun_preselects_it(self):
        keys = standins.Keys(ENTER, DOWN, DOWN, ENTER, ENTER, ENTER, ENTER, "y")

        self.assertEqual(self.run_cli("setup", keys=keys), 0)

        self.assertIsNone(self.saved().terminal)
        self.assertNotIn("terminal", self.file.read_text())
        keys = standins.Keys(ENTER, ENTER, ENTER, ENTER, ENTER, "y")

        self.assertEqual(self.run_cli("setup", keys=keys), 0)

        self.assertEqual(keys.last("Terminal").current, "none")
        self.assertIsNone(self.saved().terminal)

    def test_no_terminal_is_not_offered_while_a_linked_project_opens_tabs(self):
        self.configure(shop=("ready-session", "tabs"))
        keys = standins.Keys(ENTER, "q")

        self.run_cli("setup", keys=keys)

        self.assertEqual([item.value for item in keys.last("Terminal").items], list(config.TERMINALS))

    def test_choosing_terminal_saves_it(self):
        keys = standins.Keys(ENTER, DOWN, ENTER, ENTER, ENTER, ENTER, "y")

        self.assertEqual(self.run_cli("setup", keys=keys), 0)

        self.assertEqual(self.saved().terminal, "apple-terminal")
        self.assertIn('terminal = "apple-terminal"', self.file.read_text())

    def test_the_terminal_flag_takes_either_terminal(self):
        flags = ["--permission-mode", "plan", "--preset", "minimal", "--yes"]

        self.assertEqual(self.run_cli("setup", "--terminal", "apple-terminal", *flags), 0)
        self.assertEqual(self.saved().terminal, "apple-terminal")

        self.assertEqual(self.run_cli("setup", "--terminal", "warp", *flags), 0)
        self.assertEqual(self.saved().terminal, "warp")

    def test_the_terminal_flag_takes_none_unless_a_linked_project_opens_tabs(self):
        flags = ["--terminal", "none", "--permission-mode", "plan", "--preset", "minimal", "--yes"]

        self.assertEqual(self.run_cli("setup", *flags), 0)

        self.assertEqual(self.saved(), config.Config(None, (), config.Defaults("plan", ("server",))))
        self.configure(defaults=config.Defaults("plan", ("server",)), shop=("ready-session", "tabs"))
        self.printed.clear()

        self.assertEqual(self.run_cli("setup", *flags), 1)

        self.assertEqual(self.printed, ['terminal: required by "tabs" of the project "shop"', "Nothing was changed."])
        self.assertEqual(self.saved().terminal, "warp")

    def test_the_permission_modes_are_those_claude_lists_and_none_is_preselected(self):
        keys = standins.Keys(ENTER, ENTER, "q")

        self.run_cli("setup", keys=keys)

        modes = keys.last("Default permission mode")
        self.assertIsInstance(modes, Choice)
        self.assertEqual(tuple(item.value for item in modes.items), MODES)
        self.assertIsNone(modes.current)
        self.assertEqual(self.mac.asked, [["/tools/claude", "--help"]])

    def test_modes_that_cannot_be_read_are_typed(self):
        del self.mac.outputs[CLAUDE_HELP]
        keys = standins.Keys(ENTER, ENTER, "p", "l", "a", "n", ENTER, ENTER, ENTER, "y")

        self.assertEqual(self.run_cli("setup", keys=keys), 0)

        self.assertIsInstance(keys.last("Default permission mode"), TextField)
        self.assertEqual(self.saved().defaults.permission_mode, "plan")

    def test_the_features_start_from_the_recommended_preset(self):
        keys = standins.Keys(ENTER, ENTER, ENTER, "q")

        self.run_cli("setup", keys=keys)

        self.assertEqual(keys.last("Default features").checked, set(config.FEATURES))

    def test_a_rerun_preselects_the_current_values(self):
        self.configure(defaults=config.Defaults("plan", ("server",)))
        keys = standins.Keys(ENTER, ENTER, ENTER, ENTER, "y")

        self.assertEqual(self.run_cli("setup", keys=keys), 0)

        self.assertEqual(keys.last("Terminal").current, "warp")
        self.assertEqual(keys.last("Default permission mode").current, "plan")
        self.assertEqual(keys.last("Default features").checked, {"server"})
        self.assertEqual(self.saved().defaults, config.Defaults("plan", ("server",)))

    def test_saving_keeps_the_projects_and_applies_without_touching_their_running_servers(self):
        configuration = self.configure(shop=("server",))
        agents.apply(configuration, self.mac, lambda line: None)
        self.mac.found["tmux"] = "/elsewhere/bin/tmux"  # every definition changes
        self.mac.launchctl.calls.clear()
        keys = standins.Keys(ENTER, ENTER, ENTER, ENTER, ENTER, "y")

        self.assertEqual(self.run_cli("setup", keys=keys), 0)

        self.assertEqual([project.name for project in self.saved().projects], ["shop"])
        self.assertEqual(self.saved().defaults, config.Defaults("acceptEdits", config.PRESETS["recommended"]))
        self.assertNotIn(("unload", SHOP), self.mac.launchctl.did())
        self.assertIn(SHOP + ": left running as it is, though its definition changed", self.printed)
        self.assertNotIn("Next: in a project's folder, run: porchlight init", self.printed)

    def test_quitting_or_answering_no_changes_nothing(self):
        for keys in (
            standins.Keys("q"),
            standins.Keys(ENTER, CTRL_C),
            standins.Keys(ENTER, ENTER, ENTER, ENTER, ENTER, "n"),
        ):
            self.printed.clear()

            self.assertEqual(self.run_cli("setup", keys=keys), 1)

            self.assertFalse(self.file.exists())
            self.assertEqual(self.printed, ["Nothing was changed."])

    def test_flags_and_yes_ask_nothing(self):
        arguments = ["--terminal", "warp", "--permission-mode", "plan", "--feature", "server"]

        self.assertEqual(self.run_cli("setup", *arguments, "--feature", "resume-list", "--yes"), 0)

        self.assertEqual(self.keys.asked, 0)
        self.assertEqual(self.saved(), config.Config("warp", (), config.Defaults("plan", ("server", "resume-list"))))

    def test_yes_takes_the_current_values_for_what_no_flag_gives(self):
        self.configure(defaults=config.Defaults("plan", ("server",)))

        self.assertEqual(self.run_cli("setup", "--yes"), 0)

        self.assertEqual(self.saved().defaults, config.Defaults("plan", ("server",)))

    def test_without_a_terminal_a_missing_answer_is_a_usage_error_naming_its_flag(self):
        for arguments, flag in (
            (["--terminal", "warp", "--yes"], "--permission-mode"),
            (["--permission-mode", "plan", "--preset", "minimal", "--yes"], "--terminal"),
            (["--terminal", "warp", "--permission-mode", "plan", "--preset", "minimal"], "--yes"),
        ):
            self.assertEqual(self.run_cli("setup", *arguments), 2, arguments)

            self.assertIn("usage: porchlight setup", self.errors)
            self.assertIn("[--yes]", self.errors, "the usage has the command's own flags")
            self.assertIn(flag, self.errors.splitlines()[-1])
            self.assertFalse(self.file.exists())

    def test_flags_are_checked_before_anything_is_asked(self):
        for arguments, problem in (
            (["--permission-mode", "sometimes"], "claude lists"),
            (["--permission-mode", "two words"], "one word"),
            (["--feature", "live-view"], '"live-view" needs "server"'),
            (["--preset", "minimal", "--feature", "server"], "not allowed with"),
            (["--terminal", "kitty"], "invalid choice"),
        ):
            keys = standins.Keys()

            self.assertEqual(self.run_cli("setup", *arguments, keys=keys), 2, arguments)

            self.assertIn(problem, self.errors)
            self.assertEqual(keys.asked, 0)


class InstallingWhatIsMissing(Linking):
    def setUp(self):
        super().setUp()
        self.mac.found["brew"] = "/tools/brew"

    def test_with_homebrew_and_something_missing_it_warns_and_offers_to_install_starting_on_skip(self):
        del self.mac.found["tmux"]
        self.mac.apps["warp"].is_installed = False
        keys = standins.Keys(ENTER, "q")

        self.assertEqual(self.run_cli("setup", keys=keys), 1)

        self.assertEqual(keys.titles(), ["Prerequisites", INSTALL])
        body = keys.last("Prerequisites").body
        self.assertEqual(body[-2:], ("", WARNING))
        self.assertNotIn(NOTHING_INSTALLED, body)
        offer = keys.last(INSTALL)
        self.assertIsInstance(offer, Choice)
        self.assertEqual(
            [(item.value, item.label, item.note) for item in offer.items],
            [
                ("yes", "Install with Homebrew", "brew install tmux; brew install --cask warp"),
                ("no", "Skip", "install them yourself; `porchlight doctor` lists them"),
            ],
        )
        self.assertEqual((offer.cursor, offer.current), (1, None), "it starts on Skip, marked as nothing saved")
        self.assertEqual(self.mac.installs, [])
        self.assertEqual(self.printed, ["Nothing was changed."])

    def test_without_homebrew_or_with_nothing_missing_nothing_is_offered_and_the_body_is_as_before(self):
        for missing, brew in ((True, False), (False, True)):
            if missing:
                del self.mac.found["tmux"]
            else:
                self.mac.found["tmux"] = "/tools/tmux"
            if not brew:
                del self.mac.found["brew"]
            else:
                self.mac.found["brew"] = "/tools/brew"
            keys = standins.Keys(ENTER, "q")

            self.run_cli("setup", keys=keys)

            self.assertEqual(keys.titles(), ["Prerequisites", "Terminal"])
            body = keys.last("Prerequisites").body
            self.assertEqual(body[-2:], ("", NOTHING_INSTALLED))
            self.assertNotIn(WARNING, body)

    def test_install_is_listed_in_the_summary_and_runs_after_its_yes_before_saving(self):
        del self.mac.found["tmux"]
        self.mac.apps["warp"].is_installed = False
        keys = standins.Keys(ENTER, UP, ENTER, ENTER, ENTER, ENTER, ENTER, "y")

        self.assertEqual(self.run_cli("setup", keys=keys), 0)

        self.assertEqual(
            keys.titles(),
            ["Prerequisites", INSTALL, "Terminal", "Default permission mode", "Default features", "Keep the Mac awake", "Summary"],
        )
        self.assertEqual(keys.last("Summary").body[-1], "Install with Homebrew: tmux, Warp")
        self.assertEqual(self.mac.installs, [["/tools/brew", "install", "tmux"], ["/tools/brew", "install", "--cask", "warp"]])
        self.assertEqual(
            self.printed,
            [
                "Installing tmux: brew install tmux",
                "Installing Warp: brew install --cask warp",
                "Saved the configuration in %s." % self.file,
                NEXT_INIT,
            ],
        )
        self.assertEqual(self.saved().terminal, "warp")

    def test_skip_installs_nothing_and_the_summary_does_not_list_it(self):
        del self.mac.found["tmux"]
        keys = standins.Keys(ENTER, ENTER, ENTER, ENTER, ENTER, ENTER, "y")

        self.assertEqual(self.run_cli("setup", keys=keys), 0)

        self.assertFalse([line for line in keys.last("Summary").body if line.startswith("Install with Homebrew")])
        self.assertEqual(self.mac.installs, [])
        self.assertEqual(self.printed, ["Saved the configuration in %s." % self.file, NEXT_INIT])

    def test_the_final_no_or_quitting_after_choosing_to_install_installs_nothing(self):
        del self.mac.found["tmux"]
        for keys in (
            standins.Keys(ENTER, UP, ENTER, ENTER, ENTER, ENTER, ENTER, "n"),
            standins.Keys(ENTER, UP, ENTER, ENTER, "q"),
        ):
            self.printed.clear()

            self.assertEqual(self.run_cli("setup", keys=keys), 1)

            self.assertEqual(self.mac.installs, [])
            self.assertEqual(self.printed, ["Nothing was changed."])
            self.assertFalse(self.file.exists())

    def test_yes_alone_installs_nothing(self):
        del self.mac.found["tmux"]

        self.assertEqual(self.run_cli("setup", "--terminal", "warp", "--permission-mode", "plan", "--yes"), 0)

        self.assertEqual(self.keys.asked, 0)
        self.assertEqual(self.mac.installs, [])
        self.assertEqual(self.printed, ["Saved the configuration in %s." % self.file, NEXT_INIT])

    def test_install_missing_with_yes_installs_reports_a_failure_goes_on_saves_and_exits_one(self):
        del self.mac.found["claude"]
        del self.mac.found["git"]
        self.mac.install_codes["/tools/brew install git"] = 1

        code = self.run_cli("setup", "--terminal", "warp", "--permission-mode", "plan", "--install-missing", "--yes")

        self.assertEqual(code, 1)
        self.assertEqual(self.keys.asked, 0)
        self.assertEqual(
            self.mac.installs,
            [["/tools/brew", "install", "--cask", "claude-code"], ["/tools/brew", "install", "git"]],
        )
        self.assertEqual(
            self.printed,
            [
                "Installing Claude Code (claude): brew install --cask claude-code",
                SIGN_IN,
                "Installing git: brew install git",
                "Could not install git: brew exited 1.",
                "Saved the configuration in %s." % self.file,
                NEXT_INIT,
            ],
        )
        self.assertEqual(self.saved().defaults.permission_mode, "plan")

    def test_a_failed_claude_code_install_does_not_say_to_sign_in(self):
        del self.mac.found["claude"]
        self.mac.install_codes["/tools/brew install --cask claude-code"] = 7

        code = self.run_cli("setup", "--terminal", "warp", "--permission-mode", "plan", "--install-missing", "--yes")

        self.assertEqual(code, 1)
        self.assertEqual(
            self.printed[:2],
            ["Installing Claude Code (claude): brew install --cask claude-code", "Could not install Claude Code (claude): brew exited 7."],
        )
        self.assertNotIn(SIGN_IN, self.printed)

    def test_the_install_missing_flag_answers_the_screen_and_the_summary_still_asks(self):
        del self.mac.found["tmux"]
        keys = standins.Keys(ENTER, ENTER, ENTER, ENTER, ENTER, "n")

        self.assertEqual(self.run_cli("setup", "--install-missing", keys=keys), 1)

        self.assertNotIn(INSTALL, keys.titles())
        self.assertEqual(keys.last("Summary").body[-1], "Install with Homebrew: tmux")
        self.assertEqual(self.mac.installs, [])

    def test_with_projects_the_exit_code_is_applys_unless_an_install_failed(self):
        self.configure(shop=("server",))
        self.mac.apps["warp"].is_installed = False
        arguments = ("setup", "--permission-mode", "plan", "--install-missing", "--yes")

        self.assertEqual(self.run_cli(*arguments), 0)
        self.assertEqual(self.mac.installs, [["/tools/brew", "install", "--cask", "warp"]])
        self.assertEqual(self.printed[:2], ["Installing Warp: brew install --cask warp", "Saved the configuration in %s." % self.file])

        self.mac.install_codes["/tools/brew install --cask warp"] = 1
        self.printed.clear()

        self.assertEqual(self.run_cli(*arguments), 1)
        self.assertIn("Could not install Warp: brew exited 1.", self.printed)
        self.assertIn("Saved the configuration in %s." % self.file, self.printed)


class InstallingEdgeCases(Linking):
    """The independent check's probes, kept: order, leaving on the way, and the flag that
    cannot be honored."""

    FLAGS = ("setup", "--terminal", "warp", "--permission-mode", "plan", "--install-missing", "--yes")

    def setUp(self):
        super().setUp()
        self.mac.found["brew"] = "/tools/brew"

    def all_missing(self):
        for name in ("claude", "git", "tmux"):
            del self.mac.found[name]
        self.mac.apps["warp"].is_installed = False

    def test_installs_all_four_in_order_with_their_exact_commands(self):
        self.all_missing()

        self.assertEqual(self.run_cli(*self.FLAGS), 0)

        self.assertEqual(
            self.mac.installs,
            [
                ["/tools/brew", "install", "--cask", "claude-code"],
                ["/tools/brew", "install", "git"],
                ["/tools/brew", "install", "tmux"],
                ["/tools/brew", "install", "--cask", "warp"],
            ],
        )

    def test_ctrl_c_on_the_install_screen_installs_and_writes_nothing(self):
        self.all_missing()

        code = self.run_cli("setup", keys=standins.Keys(ENTER, UP, CTRL_C))

        self.assertEqual((code, self.printed, self.mac.installs), (1, ["Nothing was changed."], []))
        self.assertFalse(self.file.exists())

    def test_going_back_from_install_to_skip_installs_nothing(self):
        del self.mac.found["tmux"]
        keys = standins.Keys(ENTER, UP, ENTER, ESC, DOWN, ENTER, ENTER, ENTER, ENTER, ENTER, "y")

        self.run_cli("setup", keys=keys)

        self.assertEqual(self.mac.installs, [])
        self.assertFalse(any("Homebrew" in line for line in keys.last("Summary").body))

    def test_a_brew_that_cannot_start_is_reported_as_a_failure(self):
        del self.mac.found["git"]
        self.mac.install_codes["/tools/brew install git"] = 127

        self.assertEqual(self.run_cli(*self.FLAGS), 1)

        self.assertIn("Could not install git: brew exited 127.", self.printed)

    def test_install_missing_without_homebrew_says_why_nothing_was_installed_and_exits_one(self):
        del self.mac.found["brew"]
        del self.mac.found["tmux"]

        self.assertEqual(self.run_cli(*self.FLAGS), 1)

        self.assertEqual(self.mac.installs, [])
        self.assertEqual(self.printed[0], linking.NO_HOMEBREW % "tmux")
        self.assertIn("Saved the configuration in %s." % self.file, self.printed)

    def test_install_missing_with_nothing_missing_says_so(self):
        self.assertEqual(self.run_cli(*self.FLAGS), 0)

        self.assertEqual(self.mac.installs, [])
        self.assertEqual(self.printed[0], linking.NOTHING_MISSING)


class RunInView(unittest.TestCase):
    def test_runs_a_program_with_the_terminal_and_gives_its_exit_code(self):
        from porchlight.mac import Mac

        mac = Mac()
        self.assertEqual(mac.run_in_view(["/usr/bin/true"]), 0)
        self.assertEqual(mac.run_in_view(["/usr/bin/false"]), 1)
        self.assertEqual(mac.run_in_view([str(Path(tempfile.gettempdir()) / "no-such-program-here")]), 127)


class Init(Linking):
    def test_a_folder_in_no_git_repository_is_linked_as_it_is(self):
        notes = self.root / "notes"
        inner = notes / "drafts"
        inner.mkdir(parents=True)
        for folder in (notes, inner):
            with self.subTest(folder=folder.name):
                self.file.unlink(missing_ok=True)
                self.printed.clear()

                self.assertEqual(self.run_cli("init", str(folder), "--permission-mode", "plan", "--preset", "minimal", "--yes"), 0)

                (project,) = self.saved().projects
                self.assertEqual((project.name, project.path), (folder.name, str(folder)), "the folder itself")
                self.assertIn('Linked "%s" (%s) in %s.' % (folder.name, folder, self.file), self.printed)
                self.assertEqual(self.printed[-1], NEXT_SERVER)

    def test_a_repository_with_no_commit_yet_is_linked_and_so_is_its_top_folder(self):
        site = self.repository("site")
        self.without_commits.append(site)

        self.assertEqual(self.run_cli("init", str(site), "--permission-mode", "plan", "--preset", "minimal", "--yes"), 0)

        (project,) = self.saved().projects
        self.assertEqual((project.name, project.path), ("site", str(site)))
        self.assertEqual(self.printed[-1], NEXT_SERVER)

    def test_inside_a_repositorys_own_git_folder_it_refuses_saying_why(self):
        shop = self.repository("shop")
        inside = shop / ".git"
        inside.mkdir()
        answer = self.git
        self.mac.git_runner.answers = lambda words: (
            standins.result(128, stderr="fatal: this operation must be run in a work tree\n")
            if "--show-toplevel" in words and words[2] == str(inside)
            else answer(words)
        )

        self.assertEqual(self.run_cli("init", str(inside), keys=standins.Keys()), 1)

        self.assertEqual(
            self.printed,
            [
                "%s is in a git repository but not among its files (its .git folder, or a bare repository): run "
                "`porchlight init` in the repository's folder. Nothing was changed." % inside
            ],
        )
        self.assertFalse(self.file.exists())

    def test_without_setup_it_asks_everything_then_saves_applies_and_says_what_next(self):
        shop = self.repository("shop")
        keys = standins.Keys(ENTER, DOWN, DOWN, DOWN, ENTER, ENTER, ENTER, "y")

        self.assertEqual(self.run_cli("init", str(shop), keys=keys), 0)

        self.assertEqual(keys.titles(), ["Project name", "Permission mode", "Features", "Terminal", "Summary"])
        project = config.Project("shop", str(shop), "manual", tuple(config.FEATURES), None, "shop")
        self.assertEqual(self.saved(), config.Config("warp", (project,)))
        self.assertEqual(self.mac.launchctl.did(), [("load", SERVICE), ("load", SHOP)])
        self.assertIn(SHOP + ": loaded", self.printed)
        self.assertEqual(self.printed[-1], NEXT_READY)

    def test_a_folder_inside_a_repository_links_the_repository(self):
        shop = self.repository("shop")
        inner = shop / "src" / "pages"
        inner.mkdir(parents=True)

        self.assertEqual(self.run_cli("init", str(inner), "--permission-mode", "plan", "--preset", "minimal", "--yes"), 0)

        (project,) = self.saved().projects
        self.assertEqual((project.name, project.path), ("shop", str(shop)))
        self.assertEqual(self.printed[-1], NEXT_SERVER)

    def test_a_repository_with_a_commit_asks_git_whether_it_has_one_then_its_top_folder_and_nothing_else(self):
        shop = self.repository("shop")

        code = self.run_cli(
            "init", str(shop), "--permission-mode", "plan", "--feature", "ready-session", "--feature", "server", "--yes"
        )

        self.assertEqual(code, 0)
        self.assertEqual(
            self.mac.git_runner.calls,
            [
                ["/tools/git", "-C", str(shop), "show-ref", "--head", "--quiet"],
                ["/tools/git", "-C", str(shop), "rev-parse", "--show-toplevel"],
            ],
        )
        (project,) = self.saved().projects
        self.assertEqual((project.path, project.features), (str(shop), ("server", "ready-session")))
        self.assertEqual(self.mac.launchctl.did(), [("load", SERVICE), ("load", SHOP)])
        self.assertEqual(self.printed[-1], NEXT_READY)

    def test_the_suggested_name_is_the_folders_made_valid_and_unique(self):
        self.configure(**{"my-shop-app": ("server",)})
        for folder, suggested in (
            ("My Shop_App!", "my-shop-app-2"),
            ("Very Long Folder Name For A Project Of Ours", "very-long-folder-name-for-a-proj"),
        ):
            keys = standins.Keys(CTRL_C)

            self.assertEqual(self.run_cli("init", str(self.repository(folder)), keys=keys), 1)

            self.assertEqual(keys.last("Project name").value, suggested)

    def test_the_name_is_checked_when_it_is_accepted(self):
        self.configure(blog=("server",))
        keys = standins.Keys(*[BACKSPACE] * 4, "b", "l", "o", "g", ENTER, CTRL_C)

        self.run_cli("init", str(self.repository("shop")), keys=keys)

        self.assertEqual(keys.last("Project name").error, 'the project "blog" already has this name')

    def test_the_screens_start_from_the_defaults(self):
        self.configure(defaults=config.Defaults("plan", ("server", "resume-list")))
        shop = self.repository("shop")
        keys = standins.Keys(ENTER, ENTER, ENTER, "y")

        self.assertEqual(self.run_cli("init", str(shop), keys=keys), 0)

        self.assertEqual(keys.titles(), ["Project name", "Permission mode", "Features", "Summary"], "a terminal is set")
        self.assertEqual(keys.last("Permission mode").current, "plan")
        self.assertEqual(keys.last("Features").checked, {"server", "resume-list"})
        (project,) = self.saved().projects
        self.assertEqual((project.permission_mode, project.features), ("plan", ("server", "resume-list")))

    def test_the_terminal_is_asked_only_when_the_features_need_one_and_none_is_set(self):
        config.save(config.Config(None, (), config.Defaults("plan", ("server",))), self.file)
        keys = standins.Keys(ENTER, ENTER, ENTER, "y")

        self.assertEqual(self.run_cli("init", str(self.repository("shop")), keys=keys), 0)

        self.assertNotIn("Terminal", keys.titles())
        self.assertIsNone(self.saved().terminal)
        blog = self.repository("blog")
        self.assertEqual(self.run_cli("init", str(blog), "--preset", "recommended", "--yes"), 2)
        self.assertIn("--terminal", self.errors.splitlines()[-1])
        self.assertEqual(self.run_cli("init", str(blog), "--preset", "recommended", "--terminal", "warp", "--yes"), 0)
        self.assertEqual(self.saved().terminal, "warp")

    def test_the_terminal_flag_of_init_takes_terminal(self):
        config.save(config.Config(None, (), config.Defaults("plan", ("server",))), self.file)
        blog = self.repository("blog")

        self.assertEqual(self.run_cli("init", str(blog), "--preset", "recommended", "--terminal", "apple-terminal", "--yes"), 0)

        self.assertEqual(self.saved().terminal, "apple-terminal")

    def test_a_linked_folder_shows_its_current_values_and_is_replaced_in_place(self):
        self.configure(shop=("server",), blog=("server",))
        keys = standins.Keys(ENTER, ENTER, DOWN, DOWN, DOWN, DOWN, DOWN, SPACE, ENTER, "y")

        self.assertEqual(self.run_cli("init", str(self.root / "shop"), keys=keys), 0)

        self.assertEqual(keys.last("Project name").value, "shop")
        self.assertEqual(keys.last("Permission mode").current, "plan")
        self.assertEqual(keys.last("Features").checked, {"server", "resume-list"})
        shop, blog = self.saved().projects
        self.assertEqual((shop.name, shop.path, shop.features), ("shop", str(self.root / "shop"), ("server", "resume-list")))
        self.assertEqual(blog.name, "blog")

    def test_a_new_name_for_a_linked_folder_says_it_renames_that_project(self):
        self.configure(shop=("server",))
        keys = standins.Keys(*[BACKSPACE] * 4, "s", "t", "o", "r", "e", ENTER, ENTER, ENTER, "y")

        self.assertEqual(self.run_cli("init", str(self.root / "shop"), keys=keys), 0)

        summary = keys.last("Summary")
        self.assertEqual(summary.question, "Rename it?")
        self.assertIn(
            'This folder is linked already, as "shop": this renames that project to "store".', summary.body
        )
        self.assertIn('Renamed "shop" to "store".', self.printed)

    def test_renaming_a_project_whose_server_runs_says_the_old_server_holds_the_folder(self):
        configuration = self.configure(shop=("server",))
        agents.apply(configuration, self.mac, lambda line: None)
        self.mac.launchctl.calls.clear()

        self.assertEqual(self.run_cli("init", str(self.root / "shop"), "--name", "store", "--yes"), 1)

        self.assertEqual([project.name for project in self.saved().projects], ["store"])
        self.assertEqual(self.mac.launchctl.loaded, {SERVICE, SHOP})
        self.assertIn(
            'The server of "shop" still runs in this folder, so the server of "store" did not start. To replace it '
            "(the sessions it started end): porchlight apply --servers",
            self.printed,
        )

    def test_yes_fills_what_no_flag_gives_from_the_defaults_and_asks_nothing(self):
        self.configure(defaults=config.Defaults("plan", ("server",)))
        shop = self.repository("shop")

        self.assertEqual(self.run_cli("init", str(shop), "--yes", "--base", "develop"), 0)

        self.assertEqual(self.keys.asked, 0)
        self.assertEqual(self.saved().projects, (config.Project("shop", str(shop), "plan", ("server",), "develop", "shop"),))

    def test_a_base_that_git_would_take_for_an_option_is_refused_and_nothing_is_saved(self):
        self.configure(defaults=config.Defaults("plan", ("server",)))
        shop = self.repository("shop")
        before = self.file.read_text()

        self.assertEqual(self.run_cli("init", str(shop), "--yes", "--base=--upload-pack=touch x"), 1)

        self.assertEqual(self.printed, ["projects.shop.base: must not start with -", "Nothing was changed."])
        self.assertEqual(self.file.read_text(), before)
        self.assertEqual(self.mac.launchctl.loaded, set())

    def test_without_a_terminal_a_missing_value_is_a_usage_error_naming_its_flag(self):
        shop = self.repository("shop")
        for arguments, flag in (
            (["--yes"], "--permission-mode"),
            (["--permission-mode", "plan", "--preset", "minimal"], "--name"),
            (["--name", "shop", "--permission-mode", "plan", "--preset", "minimal"], "--yes"),
        ):
            self.assertEqual(self.run_cli("init", str(shop), *arguments), 2, arguments)

            self.assertIn("usage: porchlight init", self.errors)
            self.assertIn("[--name <name>]", self.errors, "the usage has the command's own flags")
            self.assertIn(flag, self.errors.splitlines()[-1])
        self.assertFalse(self.file.exists())

    def test_quitting_or_answering_no_changes_nothing(self):
        shop = self.repository("shop")
        for keys in (standins.Keys(CTRL_C), standins.Keys(ENTER, ENTER, ENTER, ENTER, "n")):
            self.printed.clear()

            self.assertEqual(self.run_cli("init", str(shop), keys=keys), 1)

            self.assertEqual(self.printed, ["Nothing was changed."])
            self.assertFalse(self.file.exists())
            self.assertEqual(self.mac.launchctl.did(), [])

    def test_flags_are_checked_before_anything_is_asked(self):
        self.configure(blog=("server",))
        shop = self.repository("shop")
        for arguments, problem in (
            (["--name", "Shop"], "lowercase"),
            (["--name", "blog"], 'the project "blog" already has this name'),
            (["--permission-mode", "sometimes"], "claude lists"),
            (["--feature", "tabs"], '"tabs" needs "ready-session"'),
            (["--terminal", "none"], "invalid choice"),  # only setup may leave the terminal out
        ):
            keys = standins.Keys()

            self.assertEqual(self.run_cli("init", str(shop), *arguments, keys=keys), 2, arguments)

            self.assertIn(problem, self.errors)
            self.assertEqual(keys.asked, 0)


class Deinit(Linking):
    def setUp(self):
        super().setUp()
        self.both = self.configure(shop=("server", "ready-session"), blog=("server",))
        self.shop, self.blog = self.both.projects
        agents.apply(self.both, self.mac, lambda line: None)
        self.mac.launchctl.calls.clear()

    def ready_session(self, project, session, state_of, pid, in_the_folder=False):
        """A ready session in a project's state, its worktree and its process; or, with
        `in_the_folder`, one that runs in the project's folder itself, with no branch."""
        worktree = names.repository(project) / ".claude" / "worktrees" / names.worktree(project, session)
        if in_the_folder:
            worktree = names.repository(project)
        worktree.mkdir(parents=True, exist_ok=in_the_folder)
        record = {
            "state": state_of,
            "started": self.mac.now,
            "changed": self.mac.now,
            "worktree": str(worktree),
            "branch": "" if in_the_folder else names.branch(project, session),
            "prompt": "" if state_of == "free" else "Fix the header",
            "title": "",
            "cse": "",
            "tidied": False,
            "shown": state_of != "free",
            "tmux": names.tmux_session(project, session),
        }
        store = self.mac.store(project, ready_sessions.STATE)
        saved = ready_sessions.load_state(store)
        saved["sessions"][session] = record
        store.save(saved)
        self.mac.ps += f"{pid} claude --session-id {session} --remote-control\n"

    def server_session(self, project, session, pid):
        """A session its server started, which ends when the server is unloaded."""
        worktrees.of_server_session(names.repository(project), session).mkdir(parents=True)
        line = f"{pid} claude --print --sdk-url wss://example.invalid/x --session-id {session}\n"
        self.mac.ps += line

        def unloaded(label):
            if label == names.server_label(project.name, self.mac.environ):
                self.mac.ps = self.mac.ps.replace(line, "")

        self.mac.launchctl.on_unload = unloaded

    def ends_when_asked(self):
        def terminate(pid):
            self.mac.terminated.append(pid)
            self.mac.ps = "".join(line for line in self.mac.ps.splitlines(True) if not line.startswith("%d " % pid))

        self.mac.terminate = terminate

    def delete(self, folder):
        """A project's folder deleted by hand: git no longer finds a repository there."""
        shutil.rmtree(folder)
        self.repositories.remove(folder)

    def typed_in(self, project, session, prompt):
        """What the user wrote in a session since the last pass, in its transcript."""
        record = self.mac.store(project, ready_sessions.STATE).load({})["sessions"][session]
        folder = self.mac.transcripts / transcripts.folder_name(record["worktree"])
        folder.mkdir(parents=True, exist_ok=True)
        entry = {"type": "user", "message": {"content": prompt}}
        (folder / (session + ".jsonl")).write_text(json.dumps(entry) + "\n", encoding="utf8")

    def test_a_folder_no_project_has_is_refused_listing_the_linked_ones(self):
        notes = self.repository("notes")

        self.assertEqual(self.run_cli("deinit", str(notes)), 1)

        self.assertEqual(
            self.printed,
            [
                "No project is linked to %s. The linked projects: shop (%s), blog (%s)"
                % (notes, self.root / "shop", self.root / "blog")
            ],
        )
        self.assertEqual(self.mac.launchctl.did(), [])
        self.assertEqual(self.saved(), self.both)

    def test_shows_the_plan_before_changing_anything(self):
        printed_before_unload = []
        self.mac.launchctl.on_unload = lambda label: printed_before_unload.append(len(self.printed))

        self.assertEqual(self.run_cli("deinit", str(self.root / "shop")), 0)

        plan = [
            'Unlinking "shop" (%s):' % (self.root / "shop"),
            "  - it is removed from the configuration",
            "  - its free ready session, if one waits, ends, and its worktree is removed when nothing in it would be lost",
            "  - its server %s is unloaded and removed" % SHOP,
            "  - the worktrees of its sessions in use in %s are left as they are" % worktrees.folder(self.root / "shop"),
        ]
        self.assertEqual(self.printed[: len(plan)], plan)
        self.assertGreaterEqual(printed_before_unload[0], len(plan))

    def test_a_repository_with_a_commit_asks_git_its_top_folder_then_whether_it_has_one_and_nothing_else(self):
        shop = self.root / "shop"
        self.mac.git_runner.calls.clear()

        self.assertEqual(self.run_cli("deinit", str(shop)), 0)

        self.assertEqual(
            self.mac.git_runner.calls,
            [
                ["/tools/git", "-C", str(shop), "rev-parse", "--show-toplevel"],
                ["/tools/git", "-C", str(shop), "show-ref", "--head", "--quiet"],
            ],
        )
        self.assertEqual(
            self.printed,
            [
                'Unlinking "shop" (%s):' % shop,
                "  - it is removed from the configuration",
                "  - its free ready session, if one waits, ends, and its worktree is removed when nothing in it would be lost",
                "  - its server %s is unloaded and removed" % SHOP,
                "  - the worktrees of its sessions in use in %s are left as they are" % worktrees.folder(shop),
                SERVICE + ": already loaded, nothing changed",
                BLOG + ": already loaded, nothing changed",
                SHOP + ": unloaded and removed",
                "Check with: porchlight status, porchlight doctor",
                'Removed "shop" from %s.' % self.file,
                "Left as they are: the worktrees of its sessions in use, and its logs.",
            ],
        )
        self.assertEqual(self.mac.launchctl.did(), [("unload", SHOP)])
        self.assertEqual(self.saved().projects, (self.blog,))

    def test_for_a_folder_without_worktrees_the_plan_and_what_is_left_name_none(self):
        notes = self.root / "notes"
        notes.mkdir()
        plain = config.Project("notes", str(notes), "plan", ("server", "ready-session"), None, "notes")
        configuration = config.Config("warp", self.both.projects + (plain,))
        config.save(configuration, self.file)
        agents.apply(configuration, self.mac, lambda line: None)

        self.assertEqual(self.run_cli("deinit", str(notes)), 0)

        self.assertEqual(
            self.printed[:4],
            [
                'Unlinking "notes" (%s):' % notes,
                "  - it is removed from the configuration",
                "  - its free ready session, if one waits, ends",
                "  - its server %s.server.notes is unloaded and removed" % standins.LABEL,
            ],
        )
        self.assertFalse([line for line in self.printed if "worktree" in line], self.printed)
        self.assertEqual(self.printed[-1], "Left as they are: its logs.")
        self.assertEqual(self.saved().projects, self.both.projects)

    def test_for_a_folder_without_worktrees_it_asks_while_any_servers_session_runs(self):
        notes = self.root / "notes"
        notes.mkdir()
        plain = config.Project("notes", str(notes), "plan", ("server", "ready-session"), None, "notes")
        configuration = config.Config("warp", self.both.projects + (plain,))
        config.save(configuration, self.file)
        agents.apply(configuration, self.mac, lambda line: None)
        # A server's session with no worktree: whose server started it cannot be told.
        self.mac.ps += f"702 claude --print --sdk-url wss://example.invalid/x --session-id {LIVE}\n"

        self.assertEqual(self.run_cli("deinit", str(notes)), 1)

        self.assertIn(
            "  - its server %s.server.notes is unloaded and removed: the sessions it started, if any, end"
            % standins.LABEL,
            self.printed,
        )
        self.assertEqual(
            self.printed[-1],
            "Its server may run sessions, which would end. Confirm in a terminal, or give --yes. Nothing was changed.",
        )
        self.assertEqual(self.saved().projects, configuration.projects)

        keys = standins.Keys("n")
        self.assertEqual(self.run_cli("deinit", str(notes), keys=keys), 1)
        self.assertEqual(keys.shown[-1].question, "End the sessions its server started, if any, and unlink it?")
        self.assertEqual(self.saved().projects, configuration.projects)

        self.assertEqual(self.run_cli("deinit", str(notes), "--yes"), 0)
        self.assertEqual(self.saved().projects, self.both.projects)

    def test_removes_the_project_and_its_server_and_leaves_the_other_running_servers_alone(self):
        self.mac.found["tmux"] = "/elsewhere/bin/tmux"  # every definition changes

        self.assertEqual(self.run_cli("deinit", str(self.root / "shop")), 0)

        self.assertEqual(self.saved().projects, (self.blog,))
        self.assertIn(("unload", SHOP), self.mac.launchctl.did())
        self.assertNotIn(("unload", BLOG), self.mac.launchctl.did())
        self.assertEqual(self.files(), [SERVICE + ".plist", BLOG + ".plist"])
        self.assertIn(BLOG + ": left running as it is, though its definition changed", self.printed)
        self.assertEqual(self.printed[-1], "Left as they are: the worktrees of its sessions in use, and its logs.")

    def test_a_folder_inside_a_project_finds_it(self):
        inner = self.root / "shop" / "src"
        inner.mkdir()

        self.assertEqual(self.run_cli("deinit", str(inner)), 0)

        self.assertEqual(self.saved().projects, (self.blog,))

    def test_the_last_project_takes_the_service_with_it_and_the_rest_of_the_configuration_stays(self):
        self.assertEqual(self.run_cli("deinit", str(self.root / "blog")), 0)
        self.printed.clear()

        self.assertEqual(self.run_cli("deinit", str(self.root / "shop")), 0)

        self.assertIn("  - the service %s is unloaded and removed: no project is left" % SERVICE, self.printed)
        self.assertEqual(self.files(), [])
        self.assertEqual(self.mac.launchctl.loaded, set())
        self.assertEqual(self.saved(), config.Config("warp", ()))

    def test_its_free_session_ends(self):
        self.ready_session(self.shop, A, "free", 601)
        self.ends_when_asked()

        self.assertEqual(self.run_cli("deinit", str(self.root / "shop")), 0)

        self.assertEqual(self.mac.terminated, [601])
        self.assertIn("shop: ended the free session it held", self.printed)
        self.assertIn(
            "removed the worktree " + names.worktree(self.shop, A),
            self.mac.log_text(self.shop),
            "as the plan says: nothing in it would be lost",
        )
        self.assertFalse(names.project_state(self.shop, self.mac.environ).exists())
        self.assertIn("Removed its state.", self.printed)

    def test_a_free_session_written_in_since_the_last_pass_keeps_running_and_is_not_said_to_end(self):
        self.ready_session(self.shop, A, "free", 601)
        self.typed_in(self.shop, A, "Fix the footer")
        self.ends_when_asked()

        self.assertEqual(self.run_cli("deinit", str(self.root / "shop")), 0)

        self.assertEqual(self.mac.terminated, [])
        self.assertFalse([line for line in self.printed if "ended the free session" in line], self.printed)
        self.assertIn("Its state was kept: a session of it still runs.", self.printed)

    def test_in_a_folder_that_is_gone_its_free_session_ends_all_the_same_and_its_state_goes(self):
        """A folder deleted by hand after its free session started there: the session ends,
        only nothing is tidied in the folder, and its state goes once nothing of it runs."""
        folder = self.root / "shop"
        self.ready_session(self.shop, A, "free", 601, in_the_folder=True)
        self.ends_when_asked()
        self.delete(folder)
        self.mac.git_runner.calls.clear()

        self.assertEqual(self.run_cli("deinit", str(folder), "--yes"), 0)

        self.assertEqual(self.saved().projects, (self.blog,))
        self.assertEqual(self.mac.terminated, [601])
        self.assertIn("shop: ended the free session it held; its folder %s is missing, so nothing in it was tidied" % folder, self.printed)
        self.assertIn("Removed its state.", self.printed)
        self.assertFalse(names.project_state(self.shop, self.mac.environ).exists())
        self.assertNotIn("worktree", self.mac.log_text(self.shop))
        self.assertEqual([call for call in self.mac.git_runner.calls if "worktree" in call], [], "no worktree is tidied")
        self.assertEqual(self.printed[-1], "Left as they are: its logs.")

    def test_in_a_folder_that_is_gone_its_free_session_in_a_worktree_ends_all_the_same(self):
        folder = self.root / "shop"
        self.ready_session(self.shop, A, "free", 601)
        self.ends_when_asked()
        self.delete(folder)

        self.assertEqual(self.run_cli("deinit", str(folder), "--yes"), 0)

        self.assertEqual(self.mac.terminated, [601])
        self.assertIn("Removed its state.", self.printed)
        self.assertFalse(folder.exists(), "nothing makes the folder again")

    def test_in_a_folder_that_is_gone_its_sessions_in_use_keep_running_and_its_state_stays(self):
        folder = self.root / "shop"
        self.ready_session(self.shop, A, "used", 601)
        self.ready_session(self.shop, B, "free", 602)
        self.typed_in(self.shop, B, "Fix the footer")  # in use, though the last pass saw it free
        self.ends_when_asked()
        self.delete(folder)

        self.assertEqual(self.run_cli("deinit", str(folder), "--yes"), 0)

        self.assertEqual(self.mac.terminated, [])
        self.assertFalse([line for line in self.printed if "ended the free session" in line], self.printed)
        self.assertIn("Its state was kept: a session of it still runs.", self.printed)
        sessions = self.mac.store(self.shop, ready_sessions.STATE).load({})["sessions"]
        self.assertEqual({session: record["state"] for session, record in sessions.items()}, {A: "used", B: "used"})

    def test_in_a_folder_that_is_gone_a_free_session_that_does_not_end_is_said_and_exits_one(self):
        folder = self.root / "shop"
        self.ready_session(self.shop, A, "free", 601)  # asked to end, it keeps running
        self.delete(folder)

        self.assertEqual(self.run_cli("deinit", str(folder), "--yes"), 1)

        self.assertEqual(set(self.mac.terminated), {601}, "asked to end, at each pass")
        self.assertIn("shop: the free session it holds did not end", self.printed)
        self.assertIn("Its state was kept: a session of it still runs.", self.printed)
        self.assertIn(A, self.mac.store(self.shop, ready_sessions.STATE).load({})["sessions"])

    def test_its_help_says_which_worktrees_go_and_which_stay(self):
        self.assertEqual(self.run_cli("deinit", "--help"), 0)

        text = " ".join(" ".join(self.printed).split())
        self.assertIn("end its free ready session, whose worktree is removed when nothing in it would be lost", text)
        self.assertIn("Sessions in use keep running, and their worktrees and the logs stay.", text)
        self.assertNotIn("the worktrees and the logs stay", text)

    def test_a_purge_after_it_removes_the_logs_it_left(self):
        """What a rehearsal ends with: deinit leaves the project's logs, and a purge, which no
        longer finds the project configured or in the state, removes them all the same."""
        self.ready_session(self.shop, A, "closed", 601)
        self.mac.ps = ""
        self.mac.log(self.shop, "something happened")
        self.assertEqual(self.run_cli("deinit", str(self.root / "shop")), 0)
        self.assertTrue(names.log_file(self.shop, self.mac.environ).exists())
        self.printed.clear()

        self.assertEqual(self.run_cli("uninstall", "--servers", "--purge"), 0)

        self.assertFalse(names.log_root(self.mac.environ).exists(), "its log and the folder's marker are gone")
        self.assertEqual(self.printed[-1], "Removed the configuration, the state and the logs.")

    def test_a_server_running_sessions_asks_before_they_end(self):
        self.server_session(self.shop, LIVE, 701)
        keys = standins.Keys("n")

        self.assertEqual(self.run_cli("deinit", str(self.root / "shop"), keys=keys), 1)

        self.assertIsInstance(keys.shown[-1], Confirm)
        self.assertEqual(self.mac.launchctl.did(), [])
        self.assertEqual(self.saved(), self.both)
        self.assertIn("  - its server %s is unloaded and removed: the 1 session it started ends" % SHOP, self.printed)
        self.assertEqual(self.printed[-1], "Nothing was changed.")

        self.assertEqual(self.run_cli("deinit", str(self.root / "shop"), keys=standins.Keys("y")), 0)

        self.assertIn(("unload", SHOP), self.mac.launchctl.did())
        self.assertEqual(self.saved().projects, (self.blog,))

    def test_without_a_terminal_it_ends_a_servers_sessions_only_with_yes(self):
        self.server_session(self.shop, LIVE, 701)

        self.assertEqual(self.run_cli("deinit", str(self.root / "shop")), 1)

        self.assertEqual(
            self.printed[-1],
            "Its server runs 1 session, which would end. Confirm in a terminal, or give --yes. Nothing was changed.",
        )
        self.assertEqual(self.mac.launchctl.did(), [])
        self.assertEqual(self.saved(), self.both)

        self.assertEqual(self.run_cli("deinit", str(self.root / "shop"), "--yes"), 0)

        self.assertEqual(self.saved().projects, (self.blog,))

    def test_sessions_in_use_keep_running_and_the_plan_says_how_to_reach_each(self):
        self.ready_session(self.shop, A, "used", 601)

        self.assertEqual(self.run_cli("deinit", str(self.root / "shop")), 0)

        attach = self.mac.tmux.attach(names.tmux_session(self.shop, A))
        self.assertIn('  - the session "Fix the header" keeps running; reach it with: %s' % attach, self.printed)
        self.assertEqual(self.mac.terminated, [])
        store = self.mac.store(self.shop, ready_sessions.STATE)
        self.assertIn(A, store.load({})["sessions"], "its state stays while a session of it runs")
        self.assertIn("Its state was kept: a session of it still runs.", self.printed)

    def test_its_state_is_removed_when_nothing_of_it_runs_and_its_logs_stay(self):
        self.ready_session(self.shop, A, "closed", 601)
        self.mac.ps = ""
        self.mac.log(self.shop, "something happened")

        self.assertEqual(self.run_cli("deinit", str(self.root / "shop")), 0)

        self.assertFalse(names.project_state(self.shop, self.mac.environ).exists())
        self.assertTrue(names.log_file(self.shop, self.mac.environ).exists())
        self.assertIn("Removed its state.", self.printed)

    def test_its_state_stays_in_a_folder_the_tool_did_not_make(self):
        self.ready_session(self.shop, A, "closed", 601)
        self.mac.ps = ""
        (names.state_root(self.mac.environ) / names.MARKER).unlink()

        self.assertEqual(self.run_cli("deinit", str(self.root / "shop")), 0)

        self.assertTrue(names.project_state(self.shop, self.mac.environ).exists())
        self.assertIn(
            "%s was left as it is: porchlight did not make that folder." % names.state_root(self.mac.environ),
            self.printed,
        )

    def test_a_server_that_does_not_unload_keeps_the_project_linked_and_exits_one(self):
        self.mac.launchctl.stuck.add(SHOP)

        self.assertEqual(self.run_cli("deinit", str(self.root / "shop")), 1)

        self.assertEqual(self.saved(), self.both)
        self.assertEqual(
            self.printed[-1], '"shop" stays in the configuration: its server could not be removed. Run this again.'
        )


class WithoutGit(Linking):
    """On a Mac without git, a folder in no git repository goes through init, doctor, a pass
    and deinit, and git is never needed."""

    def setUp(self):
        super().setUp()
        del self.mac.found["git"]
        del self.mac.git  # as on a Mac without git: asking for it fails
        self.notes = self.root / "notes"
        self.notes.mkdir()

        def answer(words):
            if "new-session" in words:
                session = words[-1].split("--session-id ")[1].split()[0]
                self.mac.ps += f"501 claude --session-id {session} --remote-control\n"

        def terminate(pid):
            self.mac.terminated.append(pid)
            self.mac.ps = "".join(line for line in self.mac.ps.splitlines(True) if not line.startswith("%d " % pid))

        self.mac.tmux_runner.answers = answer
        self.mac.terminate = terminate

    @standins.needs_kqueue
    def test_init_doctor_a_pass_and_deinit_work_in_the_folder_itself(self):
        self.assertFalse(worktrees.has_git_entry(self.notes), "no .git in the folder or above it")
        with self.assertRaises(tools.ToolNotFound):
            self.mac.git

        features = ("--feature", "ready-session", "--feature", "server")
        code = self.run_cli("init", str(self.notes), "--permission-mode", "plan", *features, "--yes")

        self.assertEqual(code, 0)
        (project,) = self.saved().projects
        self.assertEqual((project.name, project.path), ("notes", str(self.notes)))
        self.assertIn('Linked "notes" (%s) in %s.' % (self.notes, self.file), self.printed)
        self.printed.clear()

        self.assertEqual(self.run_cli("doctor"), 0)

        self.assertEqual(
            self.printed[self.printed.index("notes") :],
            [
                "notes",
                "  ok       folder %s" % self.notes,
                "  ok       Claude Code (claude) at /tools/claude",
                "  ok       tmux at /tools/tmux",
                "  ok       no worktrees: it is not a git repository, so its sessions run in the folder itself and share it",
                '  ok       permission mode "plan"',
                "  ok       server agent %s.server.notes" % standins.LABEL,
            ],
        )
        self.printed.clear()

        self.assertEqual(self.run_cli("run", "--once"), 0)

        self.assertEqual(self.printed, [])
        (started,) = self.mac.tmux_runner.having("new-session")
        self.assertEqual(started[started.index("-c") + 1], str(self.notes))
        state = ready_sessions.load_state(self.mac.store(project, ready_sessions.STATE))
        ((session, record),) = state["sessions"].items()
        self.assertEqual((record["state"], record["worktree"], record["branch"]), ("free", str(self.notes), ""))
        self.assertIn(f"--session-id {session} ", started[-1])
        self.assertIn("prepared the free session %s" % session[:8], self.mac.log_text(project))
        self.printed.clear()

        self.assertEqual(self.run_cli("deinit", str(self.notes), "--yes"), 0)

        self.assertEqual(self.saved().projects, ())
        self.assertIn("notes: ended the free session it held", self.printed)
        self.assertFalse([line for line in self.printed if "worktree" in line], self.printed)
        self.assertEqual(self.mac.terminated, [501])
        self.assertEqual(self.mac.git_runner.calls, [], "git is never run")
        self.assertEqual(sorted(path.name for path in self.notes.iterdir()), [], "nothing is made in the folder")


if __name__ == "__main__":
    unittest.main()
