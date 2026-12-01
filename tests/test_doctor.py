"""Tests of the checks `doctor` runs: this Mac's, then what each project's features need on
it. Git, the tools, the terminal, launchctl and what `claude --help`, `claude auth status`
and `claude --version` print are stand-ins: nothing is run."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from porchlight import agents, config, doctor
from porchlight.atoms import launchd, processes
from porchlight.features import ready_sessions
from tests import standins

# As Claude Code prints it: the choices run over several lines, and another option's
# description names an option at the start of a line.
HELP = """Usage: claude [options] [command] [prompt]

Options:
  --output-format <format>              Output format (only works with --print)
                                        (choices: "text", "json", "stream-json")
  --permission-mode <mode>              Permission mode to use for the session
                                        (choices: "acceptEdits", "auto",
                                        "bypassPermissions", "manual",
                                        "dontAsk", "plan")
  --permission-prompts <target>         Who answers permission prompts with
                                        no terminal (see also
                                        --permission-prompt-tool) or "none"
  -v, --version                         Output the version number
"""
MODES = ("acceptEdits", "auto", "bypassPermissions", "manual", "dontAsk", "plan")
# What asks the installed Claude Code whether someone is signed in. It exits 1 when no one
# is, so a shell runs it and always ends well: its answer is read either way.
SIGN_IN = ["/tools/claude", "auth", "status", "--json"]
# As `claude auth status --json` answers, with made-up account details doctor never prints.
ACCOUNT = {"email": "someone@example.com", "orgName": "Example Org", "orgId": "org-0000", "planTier": "plan-x"}
SIGNED_IN = json.dumps(dict(ACCOUNT, loggedIn=True, authMethod="claude.ai", apiProvider="firstParty"))
SIGNED_OUT = json.dumps({"loggedIn": False, "authMethod": "none", "apiProvider": "firstParty"})
VERSION = ["/tools/claude", "--version"]


class PermissionModes(unittest.TestCase):
    def test_reads_the_choices_of_the_option_over_several_lines(self):
        self.assertEqual(doctor.permission_modes(HELP), MODES)

    def test_reads_only_that_options_choices(self):
        without = HELP.replace(
            '(choices: "acceptEdits", "auto",\n'
            '                                        "bypassPermissions", "manual",\n'
            '                                        "dontAsk", "plan")\n',
            "\n",
        )

        self.assertIsNone(doctor.permission_modes(without), "the choices of another option are not its own")

    def test_knows_nothing_when_the_text_does_not_say(self):
        for text in (None, "", "Usage: claude\n", "  --permission-mode <mode>  Permission mode\n"):
            self.assertIsNone(doctor.permission_modes(text))


class Scratch(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.root = Path(self.scratch.name)
        self.terminal = standins.Terminal()
        self.mac = standins.StandInMac(self.root, self.terminal)
        self.mac.git_runner.answers = self.git
        self.mac.outputs["/tools/claude --help"] = HELP
        self.mac.outputs[" ".join(SIGN_IN)] = SIGNED_IN
        self.mac.outputs[" ".join(VERSION)] = "2.1.327 (Claude Code)\n"  # as Claude Code prints it
        self.repositories = True
        self.commits = True  # whether the repositories have a commit
        self.default_branch = "origin/trunk"
        self.origin = True
        self.printed = []

    def tearDown(self):
        self.scratch.cleanup()

    def git(self, words):
        if "--is-inside-work-tree" in words:
            return standins.result(stdout="true\n") if self.repositories else standins.result(returncode=128)
        if "show-ref" in words:
            return standins.result(0 if self.commits else 1) if self.repositories else standins.result(128)
        if "symbolic-ref" in words:
            return standins.result(stdout=self.default_branch + "\n") if self.default_branch else standins.result(1)
        if "get-url" in words and not self.origin:
            return standins.result(2)

    def project(self, name="shop", features=None, make=True, mode="plan", base=None):
        if make:
            (self.root / name).mkdir(exist_ok=True)
        return standins.project(name, str(self.root / name), mode=mode, base=base, features=features)

    def checks(self, project):
        return [(check.state, check.what, check.advice) for check in doctor.checks(project, self.mac)]

    def states(self, project):
        return {check.what: check.state for check in doctor.checks(project, self.mac)}

    def report(self, *projects):
        return doctor.report(config.Config("warp", projects), self.mac, out=self.printed.append)

    def install(self, *projects):
        """Write and load the agents of a configuration, as `apply` does."""
        self.assertEqual(agents.apply(config.Config("warp", projects), self.mac, out=[].append), 0)
        self.mac.launchctl.calls.clear()

    def section(self, heading):
        """The lines printed under a heading, up to the blank line that ends them."""
        start = self.printed.index(heading) + 1
        end = self.printed.index("", start) if "" in self.printed[start:] else len(self.printed)
        return self.printed[start:end]


class Checks(Scratch):
    def test_a_project_with_everything_in_place_passes_every_check(self):
        shop = self.project()

        self.assertEqual(
            self.checks(shop),
            [
                ("ok", "folder %s" % shop.directory, ""),
                ("ok", "Claude Code (claude) at /tools/claude", ""),
                ("ok", "git at /tools/git", ""),
                ("ok", "tmux at /tools/tmux", ""),
                ("ok", "Stand-in, the terminal its tabs open in", ""),
                ("ok", "git repository", ""),
                ("ok", "base branch origin/trunk", ""),
                ("ok", 'permission mode "plan"', ""),
            ],
        )

    def test_a_folder_that_is_missing_is_said_and_nothing_is_asked_of_it(self):
        shop = self.project(make=False)

        checks = self.checks(shop)

        self.assertEqual(
            checks[0],
            ("missing", "folder %s" % shop.directory, "create it, or correct `path` of the project in the configuration"),
        )
        self.assertNotIn("git repository", [what for _, what, _ in checks])
        self.assertEqual(self.mac.git_runner.calls, [], "git is not asked about a folder that is not there")

    def test_a_folder_that_is_no_git_repository_runs_its_sessions_in_itself_and_needs_no_git(self):
        self.repositories = False
        shop = self.project()

        self.assertEqual(
            self.checks(shop),
            [
                ("ok", "folder %s" % shop.directory, ""),
                ("ok", "Claude Code (claude) at /tools/claude", ""),
                ("ok", "tmux at /tools/tmux", ""),
                ("ok", "Stand-in, the terminal its tabs open in", ""),
                ("ok", "no worktrees", "it is not a git repository, so its sessions run in the folder itself and share it"),
                ("ok", 'permission mode "plan"', ""),
            ],
        )

    def test_a_repository_with_no_commit_yet_runs_its_sessions_in_its_folder_too(self):
        self.commits = False
        shop = self.project()

        checks = self.checks(shop)

        self.assertIn(
            ("ok", "no worktrees", "its git repository has no commit yet, so its sessions run in the folder itself and share it"),
            checks,
        )
        self.assertFalse([what for _, what, _ in checks if what.startswith(("git", "base branch"))], checks)
        self.assertFalse([check for check in checks if check[0] != "ok"], checks)

    def test_without_git_a_folder_with_no_git_entry_in_it_or_above_needs_none(self):
        del self.mac.found["git"]
        shop = self.project()

        checks = self.checks(shop)

        self.assertNotIn("git", [what for _, what, _ in checks])
        self.assertIn(("ok", "no worktrees", "it is not a git repository, so its sessions run in the folder itself and share it"), checks)
        self.assertEqual(self.mac.git_runner.calls, [], "git is not run")

    def test_names_the_command_that_installs_a_missing_tool(self):
        del self.mac.found["tmux"]
        del self.mac.found["git"]
        shop = self.project()
        (shop.directory / ".git").mkdir()  # a repository: git is needed to work in it

        checks = self.checks(shop)

        self.assertIn(("missing", "tmux", "install it with: brew install tmux"), checks)
        self.assertIn(("missing", "git", "install it with: brew install git"), checks)
        self.assertNotIn("git repository", [what for _, what, _ in checks], "without git nothing is asked of it")
        self.assertNotIn("no worktrees", [what for _, what, _ in checks])

    def test_names_the_homebrew_cask_of_claude_code_and_says_to_sign_in(self):
        del self.mac.found["claude"]

        checks = self.checks(self.project())

        ((state, what, advice),) = [check for check in checks if check[1].startswith("Claude Code")]
        self.assertEqual(
            (state, what, advice),
            ("missing", "Claude Code (claude)", "install it with: brew install --cask claude-code, then sign in by running `claude`"),
        )
        self.assertNotIn("http", advice)
        self.assertFalse([what for _, what, _ in checks if what.startswith("permission mode")])
        self.assertEqual(self.mac.asked, [], "a tool that is not there is not run")

    def test_asks_only_for_what_the_projects_features_need(self):
        server = self.project("blog", features=("server", "resume-list"))

        self.assertEqual(
            [what for _, what, _ in self.checks(server)],
            [
                "folder %s" % server.directory,
                "Claude Code (claude) at /tools/claude",
                "git at /tools/git",
                "git repository",
                'permission mode "plan"',
            ],
            "no tmux, no terminal and no base branch: nothing it has makes a worktree",
        )

        nothing = self.project("docs", features=("keep-awake",))
        self.mac.git_runner.calls.clear()
        self.assertEqual([what for _, what, _ in self.checks(nothing)], ["folder %s" % nothing.directory])
        self.assertEqual(self.mac.git_runner.calls, [])

    def test_the_terminal_is_asked_for_only_with_tabs_and_missing_when_its_app_is_not_installed(self):
        self.terminal.is_installed = False

        without = self.states(self.project("blog", features=("ready-session", "reopen")))
        with_tabs = self.checks(self.project())

        self.assertNotIn("Stand-in", without)
        self.assertIn(("missing", "Stand-in", "install the Stand-in app, or turn off `tabs` for this project"), with_tabs)
        self.assertEqual(self.terminal.asked, 0, "whether it runs is not doctor's question")

    def test_tabs_without_a_terminal_set_up_are_a_problem(self):
        self.mac.terminal = None

        self.assertIn(
            ("problem", "terminal", "set `terminal` in the configuration: tabs open in it"), self.checks(self.project())
        )

    def test_a_base_branch_that_cannot_be_determined_is_a_problem_until_the_project_sets_one(self):
        self.default_branch = None

        self.assertIn(
            (
                "problem",
                "base branch",
                "none could be determined: set `base` for the project in the configuration, "
                "or run `git remote set-head origin --auto` in the repository",
            ),
            self.checks(self.project()),
        )
        self.assertEqual(self.states(self.project(base="origin/main"))["base branch origin/main"], "ok")

    def test_without_origin_the_advice_names_only_the_configuration(self):
        self.default_branch = None
        self.origin = False  # and the main checkout is on no branch: the stand-in names none

        self.assertIn(
            ("problem", "base branch", "none could be determined: set `base` for the project in the configuration"),
            self.checks(self.project()),
        )

    def test_a_permission_mode_the_installed_claude_does_not_list_is_a_problem(self):
        checks = self.checks(self.project(mode="reckless"))

        self.assertIn(
            (
                "problem",
                'permission mode "reckless"',
                "claude lists: %s; correct `permission_mode` of the project" % ", ".join(MODES),
            ),
            checks,
        )
        self.assertEqual(self.mac.asked, [["/tools/claude", "--help"]])

    def test_modes_that_cannot_be_read_leave_the_mode_unknown_and_fail_nothing(self):
        self.install(self.project())
        for text in (None, "Usage: claude\n"):
            self.mac.outputs["/tools/claude --help"] = text
            shop = self.project()

            checks = doctor.checks(shop, self.mac)

            (mode,) = [check for check in checks if check.what.startswith("permission mode")]
            self.assertEqual((mode.state, mode.failed), ("unknown", False))
            self.assertEqual(mode.advice, "the modes `claude --help` lists could not be read")
            self.assertEqual(self.report(shop), 0)


    def a_session_running(self, project, pane):
        """A free session of the project, running and not in the app yet, whose pane shows
        `pane`; None for a pane that cannot be read."""
        session = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        record = {"state": "free", "started": self.mac.now, "changed": self.mac.now, "worktree": "/w", "branch": "",
                  "prompt": "", "title": "", "cse": "", "tidied": False, "shown": False, "tmux": "shop-aaaaaaaa"}  # fmt: skip
        self.mac.store(project, ready_sessions.STATE).save({"sessions": {session: record}})
        self.mac.ps = "301 claude --session-id %s --remote-control\n" % session
        self.mac.tmux_runner.answers = lambda words: (
            standins.result(1, stderr="no pane") if pane is None else standins.result(stdout=pane)
        )

    def test_a_ready_session_waiting_on_the_trust_question_is_a_problem_that_says_what_to_do(self):
        shop = self.project()
        self.a_session_running(shop, standins.TRUST_QUESTION)
        self.install(shop)

        self.assertEqual(self.report(shop), 1)

        self.assertEqual(
            self.section("shop")[-2],
            '  problem  ready session aaaaaaaa waits for you to trust the folder: answer "Yes, I trust this folder" '
            "in that session (attach with the command `porchlight status` prints), and run `claude` once in %s "
            "and trust it so the next sessions do not ask" % Path(os.path.realpath(shop.directory)),
        )
        self.assertEqual(self.section("shop")[-1], "  ok       server agent %s.server.shop" % standins.LABEL)
        self.assertEqual(len(self.section("shop")), 10)
        self.assertEqual(self.mac.tmux_runner.having("send-keys"), [], "the question is never answered")
        self.assertEqual([call[5:] for call in self.mac.tmux_runner.calls],
                         [["capture-pane", "-p", "-J", "-t", "=shop-aaaaaaaa:"]], "tmux is only asked")  # fmt: skip

    def test_several_waiting_sessions_are_one_problem_that_names_each(self):
        shop = self.project()
        self.a_session_running(shop, standins.TRUST_QUESTION)
        store = self.mac.store(shop, ready_sessions.STATE)
        state = store.load({})
        other = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
        state["sessions"][other] = dict(state["sessions"]["aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"], tmux="shop-bbbbbbbb")
        store.save(state)
        self.mac.ps += "302 claude --session-id %s --remote-control\n" % other

        (problem,) = [check for check in self.checks(shop) if check[0] == "problem"]

        self.assertEqual(problem[1], "ready sessions aaaaaaaa, bbbbbbbb wait for you to trust the folder")
        self.assertTrue(problem[2].startswith('answer "Yes, I trust this folder" in each of those sessions (attach'))

    def test_a_session_that_does_not_wait_or_whose_pane_cannot_be_read_adds_nothing(self):
        shop = self.project()
        before = self.checks(shop)

        for pane in ("Welcome to Claude Code\n", None):
            self.a_session_running(shop, pane)
            self.assertEqual(self.checks(shop), before)


class Prerequisites(Scratch):
    def test_each_missing_tool_and_warp_carries_the_homebrew_words_that_install_it(self):
        del self.mac.found["claude"]
        del self.mac.found["tmux"]
        self.mac.apps["warp"].is_installed = False

        checks = doctor.prerequisites(self.mac)

        self.assertEqual(
            [(check.state, check.what, check.install) for check in checks],
            [
                ("missing", "Claude Code (claude)", ("install", "--cask", "claude-code")),
                ("ok", "git at /tools/git", ()),
                ("missing", "tmux", ("install", "tmux")),
                ("missing", "Warp", ("install", "--cask", "warp")),
                ("ok", "%s, a terminal tabs can open in" % self.mac.apps["apple-terminal"].title, ()),
            ],
        )
        self.assertEqual(
            checks[3].line(),
            "missing  Warp: install the Warp app for the `tabs` feature with: brew install --cask warp, or leave that feature off",
        )
        self.assertEqual(doctor.installable(checks), [checks[0], checks[2], checks[3]])
        self.assertEqual(
            [doctor.brew_command(check) for check in doctor.installable(checks)],
            ["brew install --cask claude-code", "brew install tmux", "brew install --cask warp"],
        )

    def test_nothing_is_installable_when_nothing_is_missing(self):
        checks = doctor.prerequisites(self.mac)

        self.assertEqual(checks[3].line(), "ok       Warp, a terminal tabs can open in")
        self.assertEqual(doctor.installable(checks), [])

    def test_homebrew_is_found_the_way_the_other_tools_are(self):
        self.assertIsNone(doctor.homebrew(self.mac))

        self.mac.found["brew"] = "/tools/brew"

        self.assertEqual(doctor.homebrew(self.mac), "/tools/brew")


class Report(Scratch):
    def test_prints_this_macs_checks_then_one_line_for_each_check_under_the_projects_name_and_exits_zero(self):
        shop, blog = self.project(), self.project("blog", features=("server",))
        self.install(shop, blog)

        self.assertEqual(self.report(shop, blog), 0)

        self.assertEqual(
            self.printed[:5],
            [
                "This Mac",
                "  ok       Claude Code sign-in",
                "  ok       Claude Code version 2.1.327",
                "  ok       service agent %s" % standins.LABEL,
                "",
            ],
        )
        self.assertEqual(self.printed[5], "shop")
        self.assertEqual(self.printed[6], "  ok       folder %s" % shop.directory)
        self.assertEqual(self.printed[9], "  ok       tmux at /tools/tmux")
        self.assertEqual(self.printed[13], '  ok       permission mode "plan"')
        self.assertEqual(self.printed[14], "  ok       server agent %s.server.shop" % standins.LABEL)
        self.assertEqual(self.printed[15:17], ["", "blog"])
        self.assertTrue(all(line.startswith("  ok ") for line in self.printed[17:]))
        self.assertEqual(self.printed[-1], "  ok       server agent %s.server.blog" % standins.LABEL)
        self.assertEqual(len(self.printed), 23)
        self.assertEqual(
            self.mac.asked, [SIGN_IN, VERSION, ["/tools/claude", "--help"]], "claude is asked once for every project"
        )
        self.assertEqual(self.mac.launchctl.did(), [], "launchd is only asked")

    def test_exits_one_when_a_check_fails_and_says_what_to_do(self):
        del self.mac.found["tmux"]
        shop, blog = self.project(), self.project("blog", make=False, features=("server",))

        self.assertEqual(self.report(shop, blog), 1)

        self.assertIn("  missing  tmux: install it with: brew install tmux", self.printed)
        self.assertIn(
            "  missing  folder %s: create it, or correct `path` of the project in the configuration" % blog.directory,
            self.printed,
        )

    def test_one_project_whose_checks_fail_to_run_does_not_stop_the_next(self):
        shop, blog = self.project(), self.project("blog", features=("server",))
        real = self.mac.tool
        self.mac.tool = lambda name: (_ for _ in ()).throw(RuntimeError("broken")) if name == "tmux" else real(name)

        self.assertEqual(self.report(shop, blog), 1)

        self.assertEqual(self.section("shop"), ["  problem  its checks could not run: RuntimeError('broken')"])
        self.assertIn("blog", self.printed)

    def test_without_a_project_checks_the_sign_in_only_then_says_how_to_add_one(self):
        self.assertEqual(self.report(), 0)

        self.assertEqual(
            self.printed,
            [
                "This Mac",
                "  ok       Claude Code sign-in",
                "  ok       Claude Code version 2.1.327",
                "",
                "No project is configured. Add one from its folder with: porchlight init",
            ],
            "the service exists only with a project, so its agent is not asked for",
        )
        self.assertEqual(self.mac.launchctl.calls, [])


class SignIn(Scratch):
    def test_signed_in_is_ok_and_no_account_detail_is_printed(self):
        shop = self.project()
        self.install(shop)

        self.assertEqual(self.report(shop), 0)

        self.assertEqual(self.section("This Mac")[0], "  ok       Claude Code sign-in")
        self.assertIn(SIGN_IN, self.mac.asked)
        for detail in ACCOUNT.values():
            self.assertFalse([line for line in self.printed if detail in line], detail)

    def test_no_one_signed_in_is_a_problem_that_says_how_to_sign_in(self):
        self.mac.outputs[" ".join(SIGN_IN)] = SIGNED_OUT
        shop = self.project()
        self.install(shop)

        self.assertEqual(self.report(shop), 1)

        self.assertEqual(
            self.section("This Mac")[0], "  problem  Claude Code sign-in: no one is signed in: run `claude auth login`"
        )
        self.assertTrue(all(line.startswith("  ok ") for line in self.section("shop")), "only the sign-in failed")

    def test_signed_out_with_account_fields_and_exit_one_is_a_problem_that_prints_no_account_detail(self):
        answer = json.dumps(dict(ACCOUNT, loggedIn=False, authMethod="none"))
        ran = []

        def run(words, **options):
            ran.append(list(words))
            return standins.result(1, stdout=answer)

        asked = self.mac.output
        self.mac.output = lambda words, any_exit=False: (
            processes.output(words, run=run, any_exit=any_exit) if list(words) == SIGN_IN else asked(words, any_exit)
        )
        shop = self.project()
        self.install(shop)

        self.assertEqual(self.report(shop), 1)

        self.assertEqual(ran, [SIGN_IN])
        self.assertEqual(
            self.section("This Mac")[0], "  problem  Claude Code sign-in: no one is signed in: run `claude auth login`"
        )
        for detail in ACCOUNT.values():
            self.assertFalse([line for line in self.printed if detail in line], detail)

    def test_without_claude_the_tool_check_says_so_and_the_sign_in_is_not_asked(self):
        del self.mac.found["claude"]
        shop = self.project()
        self.install(shop)

        self.assertEqual(self.report(shop), 1)

        self.assertFalse([line for line in self.printed if "sign-in" in line])
        self.assertEqual(
            [line for line in self.printed if "Claude Code" in line],
            ["  missing  Claude Code (claude): " + doctor.INSTALL["claude"]],
            "no version line: the projects' checks already say it is missing",
        )
        self.assertEqual(self.mac.asked, [])

    def test_an_answer_that_cannot_be_read_leaves_it_unknown_and_fails_nothing(self):
        shop = self.project()
        self.install(shop)
        for answer in (None, "", "not json", "[]", '{"other": true}', '{"loggedIn": "yes"}'):
            self.mac.outputs[" ".join(SIGN_IN)] = answer
            self.printed.clear()

            self.assertEqual(self.report(shop), 0, answer)

            self.assertEqual(
                self.section("This Mac")[0], "  unknown  Claude Code sign-in: `claude auth status` could not say", answer
            )


class ClaudeVersion(Scratch):
    """The version `claude --version` prints, against the oldest one with every option
    porchlight uses (2.1.92) and the one recommended (2.1.327)."""

    def run_with(self, printed):
        self.mac.outputs[" ".join(VERSION)] = printed
        self.printed.clear()
        shop = self.project()
        self.install(shop)
        code = self.report(shop)
        return code, self.section("This Mac")

    def test_the_recommended_version_or_a_later_one_is_ok_without_advice(self):
        for printed, said in (
            ("2.1.327 (Claude Code)\n", "2.1.327"),
            ("2.1.1000 (Claude Code)\n", "2.1.1000"),  # a number, not text: 1000 comes after 327
            ("2.2.0 (Claude Code)\n", "2.2.0"),
            ("3.0.0\n", "3.0.0"),
        ):
            code, lines = self.run_with(printed)

            self.assertEqual(code, 0, printed)
            self.assertEqual(
                lines,
                [
                    "  ok       Claude Code sign-in",
                    "  ok       Claude Code version %s" % said,
                    "  ok       service agent %s" % standins.LABEL,
                ],
                printed,
            )
        self.assertIn(VERSION, self.mac.asked)

    def test_from_the_oldest_supported_to_below_the_recommended_one_is_ok_and_recommends_it(self):
        for printed, said in (
            ("2.1.92 (Claude Code)\n", "2.1.92"),
            ("2.1.326 (Claude Code)\n", "2.1.326"),
            ("2.1.100 (Claude Code)\n", "2.1.100"),  # a number, not text: 100 comes after 92
        ):
            code, lines = self.run_with(printed)

            self.assertEqual(code, 0, printed)
            self.assertEqual(
                lines[1],
                "  ok       Claude Code version %s: 2.1.327 or later is recommended: it stops a server in "
                "worktree mode without deleting its sessions' ignored files" % said,
                printed,
            )
            self.assertEqual(len(lines), 3, "the rest is as before")

    def test_older_than_the_oldest_supported_is_a_problem_that_says_both_ways_to_update(self):
        for printed, said in (
            ("2.1.91 (Claude Code)\n", "2.1.91"),
            ("2.1.9 (Claude Code)\n", "2.1.9"),  # a number, not text: 9 comes before 92
            ("2.0.999 (Claude Code)\n", "2.0.999"),
            ("1.9.0\n", "1.9.0"),
        ):
            code, lines = self.run_with(printed)

            self.assertEqual(code, 1, printed)
            self.assertEqual(
                lines[1],
                "  problem  Claude Code version %s: porchlight needs 2.1.92 or later: update it with "
                "`brew upgrade --cask claude-code` if Homebrew installed it, or with `claude update` "
                "if it is a native install" % said,
                printed,
            )
            self.assertTrue(all(line.startswith("  ok ") for line in self.section("shop")), "only the version failed")

    def test_an_answer_that_cannot_be_read_leaves_it_unknown_and_fails_nothing(self):
        for printed in (None, "", "\n", "Claude Code\n", "2.1\n", "v2.1.327\n", "2.1.327-beta\n", "2.1.x\n"):
            code, lines = self.run_with(printed)

            self.assertEqual(code, 0, printed)
            self.assertEqual(lines[1], "  unknown  Claude Code version: `claude --version` could not say", printed)

    def test_a_failing_claude_is_unknown_and_fails_nothing(self):
        ran = []

        def run(words, **options):
            ran.append(list(words))
            return standins.result(1, stdout="2.1.327 (Claude Code)\n")

        def broken(words, **options):
            raise OSError("cannot run")

        for runner in (run, broken):
            asked = self.mac.output
            self.mac.output = lambda words, any_exit=False, runner=runner, asked=asked: (
                processes.output(words, run=runner, any_exit=any_exit) if list(words) == VERSION else asked(words, any_exit)
            )
            self.printed.clear()
            shop = self.project()
            self.install(shop)

            self.assertEqual(self.report(shop), 0)

            self.assertEqual(
                self.section("This Mac")[1], "  unknown  Claude Code version: `claude --version` could not say"
            )
            self.mac.output = asked
        self.assertEqual(ran, [VERSION])


class LoginAgents(Scratch):
    def setUp(self):
        super().setUp()
        self.shop = self.project()
        self.blog = self.project("blog", features=("ready-session",))
        self.install(self.shop, self.blog)
        self.server = "%s.server.shop" % standins.LABEL

    def agent_lines(self):
        return [line for line in self.printed if " agent " in line]

    def test_loaded_agents_are_ok_and_only_a_project_with_server_has_a_server_line(self):
        self.assertEqual(self.report(self.shop, self.blog), 0)

        self.assertEqual(
            self.agent_lines(),
            ["  ok       service agent %s" % standins.LABEL, "  ok       server agent %s" % self.server],
        )
        self.assertIn("  ok       service agent %s" % standins.LABEL, self.section("This Mac"))
        self.assertIn("  ok       server agent %s" % self.server, self.section("shop"))
        self.assertFalse([line for line in self.section("blog") if " agent " in line])

    def test_an_agent_that_is_not_loaded_is_a_problem_porchlight_start_fixes(self):
        self.mac.launchctl.loaded.clear()

        self.assertEqual(self.report(self.shop, self.blog), 1)

        self.assertEqual(
            self.agent_lines(),
            [
                "  problem  service agent %s: not loaded: run `porchlight start`" % standins.LABEL,
                "  problem  server agent %s: not loaded: run `porchlight start`" % self.server,
            ],
        )
        self.assertEqual(self.mac.launchctl.did(), [], "nothing is loaded")

    def test_an_agent_whose_file_is_missing_is_a_problem_porchlight_apply_fixes(self):
        for label in (standins.LABEL, self.server):
            launchd.file(self.mac.launch_agents, label).unlink()

        self.assertEqual(self.report(self.shop, self.blog), 1)

        self.assertEqual(
            self.agent_lines(),
            [
                "  problem  service agent %s: its file is missing: run `porchlight apply`" % standins.LABEL,
                "  problem  server agent %s: its file is missing: run `porchlight apply`" % self.server,
            ],
        )

    def test_when_launchd_cannot_say_the_agents_are_unknown_and_fail_nothing(self):
        self.mac.launchctl.lists = False

        self.assertEqual(self.report(self.shop, self.blog), 0)

        self.assertEqual(
            self.agent_lines(),
            [
                "  unknown  service agent %s: launchd could not say whether it is loaded" % standins.LABEL,
                "  unknown  server agent %s: launchd could not say whether it is loaded" % self.server,
            ],
        )
        self.assertFalse([line for line in self.printed if "Nothing was changed" in line])


if __name__ == "__main__":
    unittest.main()
