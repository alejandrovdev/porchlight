"""Tests of the atoms: the process list, transcripts, git worktrees, tmux, the login shell's
environment, the terminal's tab opener, the state file, the log, text from a session made
printable and how the tool is named in a command. Each runs against scratch folders and
stand-ins."""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import porchlight
from porchlight import config
from porchlight.atoms import invocation, logs, processes, shell, state, terminal, text, tmux, transcripts, worktrees
from tests import standins


class Processes(unittest.TestCase):
    def test_reads_the_pid_the_program_and_its_arguments(self):
        ps = "  301 /bin/claude --resume x\n302 tmux\nnot a process line\n\n"

        self.assertEqual(
            list(processes.rows(ps)), [(301, "/bin/claude", ["--resume", "x"]), (302, "tmux", [])]
        )

    def test_asks_ps_for_every_process_with_its_command(self):
        runner = standins.Runner(lambda words: standins.result(stdout="1 launchd\n"))

        self.assertEqual(processes.listing(run=runner), "1 launchd\n")
        self.assertEqual(runner.calls, [["/bin/ps", "-axo", "pid=,command="]])

    def test_cannot_tell_the_command_of_a_process_when_ps_fails(self):
        failing = standins.Runner(lambda words: subprocess.TimeoutExpired(words, 10))

        self.assertIsNone(processes.command_of(301, run=failing))
        self.assertEqual(
            processes.command_of(301, run=standins.Runner(lambda words: standins.result(stdout="claude x\n"))),
            "claude x\n",
        )

    def test_reads_what_a_command_prints_and_nothing_when_it_cannot_run(self):
        runner = standins.Runner(lambda words: standins.result(stdout="Usage: claude\n"))

        self.assertEqual(processes.output(["/tools/claude", "--help"], run=runner), "Usage: claude\n")
        self.assertEqual(runner.calls, [["/tools/claude", "--help"]])
        self.assertIsNone(processes.output(["/nowhere/claude"], run=standins.Runner(lambda words: OSError("gone"))))
        failing = standins.Runner(lambda words: standins.result(returncode=1, stdout="half an answer"))
        self.assertIsNone(processes.output(["/tools/claude", "--help"], run=failing))

    def test_reads_when_the_mac_started_from_what_sysctl_prints_and_nothing_when_it_cannot_tell(self):
        said = "{ sec = 1796144224, usec = 935584 } Tue Dec  1 10:57:04 2026\n"

        self.assertEqual(processes.boot_time(said), 1796144224.0)
        self.assertEqual(processes.boot_time(None), 0.0, "sysctl could not be run")
        self.assertEqual(processes.boot_time("kern.boottime: unknown"), 0.0)

    def test_reads_what_a_failing_command_prints_when_any_exit_is_asked_for(self):
        failing = standins.Runner(lambda words: standins.result(returncode=1, stdout='{"loggedIn": false}'))

        self.assertEqual(processes.output(["/tools/claude", "auth"], run=failing, any_exit=True), '{"loggedIn": false}')
        self.assertIsNone(processes.output(["/nowhere/claude"], run=standins.Runner(lambda words: OSError("gone")), any_exit=True))


class Transcripts(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.folder = Path(self.scratch.name)

    def tearDown(self):
        self.scratch.cleanup()

    def test_names_a_folder_as_claude_code_does(self):
        self.assertEqual(transcripts.folder_name("/srv/my shop/.claude/x_1"), "-srv-my-shop--claude-x-1")

    def test_reads_only_the_finished_lines_written_since_the_last_read(self):
        path = self.folder / "session.jsonl"
        path.write_bytes(b'{"a":1}\nnot json\n[1]\n{"b":')

        entries, offset = transcripts.read_new(path, 0)
        self.assertEqual(entries, [{"a": 1}])

        path.write_bytes(b'{"a":1}\nnot json\n[1]\n{"b":2}\n')
        self.assertEqual(transcripts.read_new(path, offset), ([{"b": 2}], path.stat().st_size))

    def test_starts_over_when_the_transcript_became_shorter(self):
        path = self.folder / "session.jsonl"
        path.write_bytes(b'{"a":1}\n')

        self.assertEqual(transcripts.read_new(path, 500), ([{"a": 1}], 8))

    def test_a_transcript_that_is_not_there_yet_reads_as_nothing(self):
        self.assertEqual(transcripts.read_new(self.folder / "absent.jsonl", 7), ([], 7))


class Worktrees(unittest.TestCase):
    def test_reads_the_default_branch_of_the_repository_from_git(self):
        runner = standins.Runner(
            lambda words: standins.result(stdout="origin/trunk\n") if "symbolic-ref" in words else None
        )
        git = worktrees.Git("/tools/git", run=runner)

        self.assertEqual(worktrees.default_base(git, "/srv/shop"), "origin/trunk")
        self.assertEqual(
            runner.calls,
            [["/tools/git", "-C", "/srv/shop", "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"]],
        )

    def test_knows_no_default_branch_when_git_states_none(self):
        git = worktrees.Git("/tools/git", run=standins.Runner(lambda words: standins.result(returncode=1)))

        self.assertIsNone(worktrees.default_base(git, "/srv/shop"))

    def test_tells_whether_the_repository_has_a_remote(self):
        runner = standins.Runner()
        without = standins.Runner(lambda words: standins.result(returncode=2, stderr="error: No such remote 'origin'"))

        self.assertTrue(worktrees.has_remote(worktrees.Git("/tools/git", run=runner), "/srv/shop", "origin"))
        self.assertFalse(worktrees.has_remote(worktrees.Git("/tools/git", run=without), "/srv/shop", "origin"))
        self.assertEqual(runner.calls, [["/tools/git", "-C", "/srv/shop", "remote", "get-url", "origin"]])

    def test_tells_whether_a_folder_is_a_git_repository(self):
        inside = standins.Runner(lambda words: standins.result(stdout="true\n"))
        outside = standins.Runner(lambda words: standins.result(returncode=128, stderr="fatal: not a git repository"))

        self.assertTrue(worktrees.is_repository(worktrees.Git("/tools/git", run=inside), "/srv/shop"))
        self.assertFalse(worktrees.is_repository(worktrees.Git("/tools/git", run=outside), "/srv/shop"))
        self.assertEqual(inside.calls, [["/tools/git", "-C", "/srv/shop", "rev-parse", "--is-inside-work-tree"]])

    def test_keeps_its_worktrees_where_claude_code_keeps_a_repositorys(self):
        self.assertEqual(worktrees.folder("/srv/shop"), Path("/srv/shop/.claude/worktrees"))
        self.assertEqual(
            worktrees.of_server_session("/srv/shop", "cse_01AAA"), Path("/srv/shop/.claude/worktrees/bridge-cse_01AAA")
        )

    def test_a_worktree_is_added_locked_with_the_reason_given(self):
        runner = standins.Runner()
        git = worktrees.Git("/tools/git", run=runner)

        worktrees.add(git, "/srv/shop", "/srv/shop/w", "a reason", "origin/trunk", "-b", "new-branch")

        self.assertEqual(
            runner.calls[0][3:],
            ["worktree", "add", "--lock", "--reason", "a reason", "-b", "new-branch", "/srv/shop/w", "origin/trunk"],
        )

    def test_a_folder_gets_worktrees_only_in_a_git_repository_with_a_commit(self):
        # What `git show-ref --head --quiet` exits with: a reference found, none (`git init`
        # alone), and no repository at all.
        for code, gets in ((0, True), (1, False), (128, False)):
            with self.subTest(code=code):
                runner = standins.Runner(lambda words, code=code: standins.result(returncode=code))

                self.assertIs(worktrees.uses_worktrees(worktrees.Git("/tools/git", run=runner), "/srv/shop"), gets)
                self.assertEqual(runner.calls, [["/tools/git", "-C", "/srv/shop", "show-ref", "--head", "--quiet"]])

    def test_a_repository_whose_git_fails_keeps_its_worktrees_so_its_sessions_never_run_in_it(self):
        with tempfile.TemporaryDirectory() as scratch:
            shop = Path(scratch) / "shop"
            (shop / ".git").mkdir(parents=True)
            for code in (1, 128):  # Apple's git without its command line tools exits 1 to everything
                with self.subTest(code=code):
                    broken = standins.Runner(lambda words, code=code: standins.result(returncode=code, stderr="xcrun: error"))

                    self.assertTrue(worktrees.uses_worktrees(worktrees.Git("/tools/git", run=broken), shop))
            # git answers: a repository where nothing was committed yet runs in its folder.
            empty = standins.Runner(
                lambda words: standins.result(stdout="true\n") if "rev-parse" in words else standins.result(returncode=1)
            )

            self.assertFalse(worktrees.uses_worktrees(worktrees.Git("/tools/git", run=empty), shop))
            self.assertEqual(
                [call[3:] for call in empty.calls],
                [["show-ref", "--head", "--quiet"], ["rev-parse", "--is-inside-work-tree"]],
            )

    def test_without_git_only_a_folder_with_a_git_entry_in_it_or_above_is_taken_for_a_repository(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            notes = root / "notes" / "drafts"
            notes.mkdir(parents=True)
            shop = root / "shop"
            (shop / ".git").mkdir(parents=True)
            (shop / "src").mkdir()
            linked = root / "linked"  # a worktree or a submodule: its .git is a file
            linked.mkdir()
            (linked / ".git").write_text("gitdir: /srv/elsewhere\n", encoding="utf8")

            self.assertFalse(worktrees.uses_worktrees(None, notes))
            self.assertFalse(worktrees.uses_worktrees(None, root / "notes"))
            for folder in (shop, shop / "src", linked):
                with self.subTest(folder=folder.name):
                    self.assertTrue(worktrees.uses_worktrees(None, folder), "git would be needed to tell")

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_real_git_tells_a_plain_folder_and_a_repository_with_no_commit_from_one_with_a_commit(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            git = worktrees.Git(shutil.which("git"))
            for name in ("plain", "empty", "shop"):
                (root / name).mkdir()
            clean = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
            with mock.patch.dict(os.environ, clean):
                for name in ("empty", "shop"):
                    git(root / name, "init", "-q")
                git(root / "shop", "-c", "user.name=Test", "-c", "user.email=t@example.com", "commit", "-q",
                    "--allow-empty", "-m", "start")  # fmt: skip
                (root / "shop" / "src").mkdir()

                found = {name: worktrees.uses_worktrees(git, root / name) for name in ("plain", "empty", "shop", "shop/src")}

        self.assertEqual(found, {"plain": False, "empty": False, "shop": True, "shop/src": True})

    def test_only_a_folder_right_inside_the_repositorys_worktrees_folder_is_one_to_tidy(self):
        inside = worktrees.in_worktrees_folder
        self.assertTrue(inside("/srv/shop", "/srv/shop/.claude/worktrees/porchlight-shop-aaaaaaaa"))
        self.assertTrue(inside("/srv/shop", "/srv/shop/.claude/worktrees/bridge-cse_01AAA"))
        for path in (
            "/srv/shop",
            "/srv/shop/",
            "/srv/shop/.claude/worktrees",
            "/srv/shop/.claude/worktrees/..",
            "/srv/shop/.claude/worktrees/one/two",
            "/srv/shop/src",
            "/srv/blog/.claude/worktrees/porchlight-blog-aaaaaaaa",
            "/srv",
            "",
        ):
            with self.subTest(path=path):
                self.assertFalse(inside("/srv/shop", path))

    def test_a_link_in_the_worktrees_folder_counts_where_it_leads(self):
        with tempfile.TemporaryDirectory() as scratch:
            shop = Path(os.path.realpath(scratch)) / "shop"
            folder = shop / ".claude" / "worktrees"
            folder.mkdir(parents=True)
            (folder / "to-the-project").symlink_to(shop)
            (folder / "to-elsewhere").symlink_to(shop.parent)
            (folder / "real").mkdir()

            self.assertFalse(worktrees.in_worktrees_folder(shop, folder / "to-the-project"))
            self.assertFalse(worktrees.in_worktrees_folder(shop, folder / "to-elsewhere"))
            self.assertTrue(worktrees.in_worktrees_folder(shop, folder / "real"))


class Tmux(unittest.TestCase):
    def tmux(self, runner=None, environ=None):
        return tmux.Tmux(
            "/tools/tmux", "porchlight-test", "/package/tmux.conf", "/tools:/usr/bin", run=runner, environ=environ or {}
        )

    def test_a_session_starts_detached_in_a_folder_from_a_login_shell(self):
        words = self.tmux().new_session("shop-aaaaaaaa", "/srv/shop/w", "exec claude --remote-control")

        self.assertEqual(words[:5], ["/tools/tmux", "-L", "porchlight-test", "-f", "/package/tmux.conf"])
        self.assertIn("-d", words)
        self.assertEqual(words[words.index("-s") + 1], "shop-aaaaaaaa")
        self.assertEqual(words[words.index("-c") + 1], "/srv/shop/w")
        self.assertEqual(shlex.split(words[-1]), ["/bin/zsh", "-lic", "exec claude --remote-control"])

    def test_an_ordinary_folder_reaches_tmux_as_it_is(self):
        words = self.tmux().new_session("shop-aaaaaaaa", "/srv/shop/w", "exec claude --remote-control")

        self.assertEqual(
            words,
            ["/tools/tmux", "-L", "porchlight-test", "-f", "/package/tmux.conf", "-u", "new-session", "-d",
             "-s", "shop-aaaaaaaa", "-x", "200", "-y", "50", "-c", "/srv/shop/w",
             "/bin/zsh -lic 'exec claude --remote-control'"],
        )  # fmt: skip

    def test_a_folder_with_a_hash_is_reached_by_the_shell_not_by_tmux(self):
        # tmux reads -c as a format: #S, #{...} and #(...) would be replaced, and doubling the
        # # does not survive #[. The shell goes there instead; tmux reads no format in it.
        for folder in ("/srv/shop/w#S", "/srv/shop/w#(touch x)", "/srv/#{session_name}/##", "/r/k#[draft]", "/r/l#["):
            words = self.tmux().new_session("shop-aaaaaaaa", folder, "exec claude")

            self.assertNotIn("-c", words, folder)
            self.assertEqual(
                shlex.split(words[-1]), ["/bin/zsh", "-lic", "cd -- %s && exec claude" % shlex.quote(folder)], folder
            )
            self.assertEqual(shlex.split(shlex.split(words[-1])[2])[:3], ["cd", "--", folder], folder)

    def test_every_command_goes_to_its_own_server_with_a_clean_environment(self):
        runner = standins.Runner()
        environ = {"HOME": "/home/x", "LANG": "C", "CLAUDE_CODE_SESSION": "leaks", "PATH": "/somewhere"}

        self.tmux(runner, environ).kill_session("shop-aaaaaaaa")

        self.assertEqual(
            runner.calls,
            [["/tools/tmux", "-L", "porchlight-test", "-f", "/package/tmux.conf", "kill-session", "-t", "=shop-aaaaaaaa"]],
        )
        self.assertEqual(
            runner.options[0]["env"],
            {"HOME": "/home/x", "SHELL": "/bin/zsh", "PATH": "/tools:/usr/bin", "LANG": "en_US.UTF-8"},
            "nothing of the calling process reaches the sessions",
        )

    def test_keeps_a_language_that_is_utf8(self):
        environment = tmux.clean_environment({"LANG": "es_MX.UTF-8"}, "/usr/bin")

        self.assertEqual(environment["LANG"], "es_MX.UTF-8")

    def test_tells_whether_a_tab_shows_a_session(self):
        shown = standins.Runner(lambda words: standins.result(stdout="4242\n"))
        hidden = standins.Runner(lambda words: standins.result(stdout=""))
        gone = standins.Runner(lambda words: standins.result(returncode=1, stdout="no such session"))

        self.assertTrue(self.tmux(shown).attached("shop-aaaaaaaa"))
        self.assertFalse(self.tmux(hidden).attached("shop-aaaaaaaa"))
        self.assertFalse(self.tmux(gone).attached("shop-aaaaaaaa"))
        self.assertEqual(shown.calls[0][5:], ["list-clients", "-t", "=shop-aaaaaaaa", "-F", "#{client_pid}"])

    def test_the_command_that_attaches_to_a_session_is_what_a_tab_runs_without_exec(self):
        attach = self.tmux().attach("shop-aaaaaaaa")

        self.assertEqual(attach, "/tools/tmux -L porchlight-test -u attach-session -t '=shop-aaaaaaaa'")
        self.assertEqual(self.tmux().attach_command("shop-aaaaaaaa"), "exec " + attach)

    def test_the_attach_command_quotes_any_session_name(self):
        for name in ("shop's session", "shop $(touch x)", "shop;ls", "shop `id`"):
            attach = self.tmux().attach(name)

            self.assertEqual(
                shlex.split(attach), ["/tools/tmux", "-L", "porchlight-test", "-u", "attach-session", "-t", "=" + name], name
            )
            self.assertTrue(attach.endswith(shlex.quote("=" + name)), "zsh never sees a word that starts with =")

    def test_a_shown_session_ends_with_its_tab(self):
        runner = standins.Runner()

        self.tmux(runner).end_with_its_tab("shop-aaaaaaaa")

        self.assertEqual(runner.calls[0][5:], ["set-option", "-t", "=shop-aaaaaaaa:", "destroy-unattached", "on"])

    def test_reads_the_text_a_session_shows_and_knows_nothing_when_it_cannot(self):
        shows = standins.Runner(lambda words: standins.result(stdout="Quick safety check\n"))
        gone = standins.Runner(lambda words: standins.result(returncode=1, stderr="can't find session: shop-aaaaaaaa"))
        stuck = standins.Runner(lambda words: subprocess.TimeoutExpired(words, 30))
        missing = standins.Runner(lambda words: FileNotFoundError(words[0]))

        self.assertEqual(self.tmux(shows).pane_text("shop-aaaaaaaa"), "Quick safety check\n")
        self.assertEqual(shows.calls, [["/tools/tmux", "-L", "porchlight-test", "-f", "/package/tmux.conf",
                                        "capture-pane", "-p", "-J", "-t", "=shop-aaaaaaaa:"]])  # fmt: skip
        for runner in (gone, stuck, missing):
            self.assertIsNone(self.tmux(runner).pane_text("shop-aaaaaaaa"), "what cannot be read is not known")
            self.assertEqual(len(runner.calls), 1)

    def test_the_configuration_ships_inside_the_package(self):
        path = tmux.packaged_config()
        text = path.read_text(encoding="utf8")

        self.assertTrue(path.is_file())
        self.assertEqual(path.name, "tmux.conf")
        self.assertIn("set -g status off", text)
        self.assertIn("set -g mouse on", text)
        self.assertIn("set -g allow-passthrough on", text)
        self.assertNotIn("destroy-unattached", text, "a hidden session must outlive having no tab")


class LoginShell(unittest.TestCase):
    """The environment of the user's login shell, asked of a stand-in for the shell."""

    ENVIRON = {"HOME": "/home/x", "USER": "x", "LANG": "C", "CLAUDE_CODE_SESSION": "leaks", "PATH": "/somewhere"}
    PATH = "/opt/homebrew/bin:/usr/bin"

    def ask(self, answer):
        self.runner = standins.Runner(lambda words: answer)
        self.reasons = []
        return shell.login_environment(self.ENVIRON, self.PATH, run=self.runner, log=self.reasons.append)

    def printed(self, *entries, before=b""):
        """What the shell prints: anything before the marker, then each variable ended by a NUL."""
        return standins.result(stdout=before + shell.MARKER.encode() + b"\0" + b"".join(e + b"\0" for e in entries))

    def test_asks_the_login_shell_starting_from_the_environment_a_hidden_sessions_shell_gets(self):
        self.ask(self.printed(b"HOME=/home/x"))

        self.assertEqual(self.runner.calls, [["/bin/zsh", "-lic", shell.PROGRAM]])
        self.assertEqual(
            self.runner.options,
            [{"stdin": subprocess.DEVNULL, "capture_output": True, "timeout": 15,
              "env": tmux.clean_environment(self.ENVIRON, self.PATH)}],
        )  # fmt: skip
        self.assertNotIn("CLAUDE_CODE_SESSION", self.runner.options[0]["env"], "nothing of the calling process leaks")

    def test_the_program_prints_a_marker_then_every_variable_ended_by_a_nul(self):
        self.assertEqual(
            shell.PROGRAM, "printf '%%s\\0' %s; exec /usr/bin/env -0" % shell.MARKER, "nothing runs after env"
        )

    def test_reads_every_variable_printed_after_the_marker(self):
        found = self.ask(
            self.printed(
                b"PATH=/home/x/.fnm/bin:/usr/bin", b"HOME=/home/x", b"TOKEN=a=b\nc", b"EMPTY=",
                before=b"Welcome back!\n\x1b[1mtoday\x1b[0m\n",
            )
        )  # fmt: skip

        self.assertEqual(
            found, {"PATH": "/home/x/.fnm/bin:/usr/bin", "HOME": "/home/x", "TOKEN": "a=b\nc", "EMPTY": ""}
        )
        self.assertEqual(self.reasons, [])

    def test_leaves_out_what_belongs_to_the_shell_that_answered(self):
        found = self.ask(
            self.printed(b"HOME=/home/x", b"PWD=/srv/shop", b"OLDPWD=/", b"SHLVL=2", b"_=/usr/bin/env")
        )

        self.assertEqual(found, {"HOME": "/home/x"})

    def test_what_follows_the_last_nul_is_no_variable(self):
        answer = self.printed(b"HOME=/home/x")
        answer.stdout += b"Bye"

        self.assertEqual(self.ask(answer), {"HOME": "/home/x"})

    def test_no_environment_when_the_shell_cannot_tell_it(self):
        cases = [
            (self.printed(b"HOME=/home/x", before=b"oops\n"), None),
            (standins.result(1, stdout=self.printed(b"HOME=/home/x").stdout), "it exited with status 1"),
            (subprocess.TimeoutExpired(["/bin/zsh"], 15), "it took longer than 15 seconds"),
            (
                FileNotFoundError(2, "No such file or directory"),
                "it could not start: [Errno 2] No such file or directory",
            ),
            (standins.result(stdout=b"HOME=/home/x\0"), "it printed no environment"),
            (self.printed(), "it printed no environment"),
        ]
        self.assertEqual(self.ask(cases[0][0]), {"HOME": "/home/x"}, "something printed before the marker is no matter")
        for answer, why in cases[1:]:
            with self.subTest(why=why):
                self.assertIsNone(self.ask(answer))
                self.assertEqual(self.reasons, [why])
                self.assertEqual(len(self.runner.calls), 1, "asked once")


class Warp(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.configs = Path(self.scratch.name) / "tab_configs"
        self.now = 0.0
        self.seen = []

    def tearDown(self):
        self.scratch.cleanup()

    def sleep(self, seconds):
        self.now += seconds

    def warp(self, runner):
        return terminal.Warp(self.configs, run=runner, clock=lambda: self.now, sleep=self.sleep)

    def opening(self, words):
        # What Warp would find when it is asked to open the tab.
        self.seen.append((self.now, sorted(path.name for path in self.configs.iterdir())))

    def test_tells_whether_the_app_runs(self):
        warp = terminal.Warp(self.configs)

        self.assertTrue(warp.runs("77 /Applications/Warp.app/Contents/MacOS/stable\n"))
        self.assertFalse(warp.runs("77 /Applications/Other.app/Contents/MacOS/other\n78 grep Warp.app\n"))

    def test_tells_whether_the_app_is_installed_without_starting_it(self):
        applications = Path(self.scratch.name) / "Applications"
        runner = standins.Runner()
        warp = terminal.Warp(self.configs, run=runner, applications=[applications])

        self.assertFalse(warp.installed())
        (applications / "Warp.app").mkdir(parents=True)
        self.assertTrue(warp.installed())
        self.assertEqual(runner.calls, [], "nothing is run to find out")

    def test_opens_a_tab_through_a_configuration_it_removes_afterwards(self):
        runner = standins.Runner(self.opening)

        found = self.warp(runner).open_tab("porchlight_ready_shop-aaaaaaaa", "shop · Fix", "/srv", "exec x", lambda: 301)

        self.assertEqual(found, 301)
        self.assertEqual(runner.calls, [["/usr/bin/open", "-g", "warp://tab_config/porchlight_ready_shop-aaaaaaaa"]])
        self.assertEqual(
            self.seen, [(1.5, ["porchlight_ready_shop-aaaaaaaa.toml"])], "written a moment before it is opened"
        )
        self.assertEqual(list(self.configs.iterdir()), [])

    SESSION = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"

    def announced(self, directory, shell, plugins=()):
        """What a tab that shows a Claude Code session writes to Warp, run by a shell, and
        the notice in it: (the sequence, the notice, what the command itself printed)."""
        warp = terminal.Warp(self.configs)
        command = warp.announce_claude("exec printf shown", self.SESSION, directory, lambda: plugins)
        done = subprocess.run([*shell, command], capture_output=True, timeout=10, cwd=self.scratch.name)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        start, end = b"\x1b]777;notify;warp://cli-agent;", b"\x07"
        self.assertTrue(done.stdout.startswith(start), done.stdout)
        notice, shown = done.stdout[len(start) :].split(end, 1)
        return notice, json.loads(notice.decode("ascii")), shown

    def test_the_tab_of_a_claude_session_tells_warp_so_before_it_runs_its_command(self):
        for shell in (["/bin/zsh", "-f", "-c"], ["/bin/sh", "-c"]):
            if not os.path.exists(shell[0]):
                continue  # zsh is not on every system; the sh run still checks the notice
            with self.subTest(shell=shell[0]):
                _, notice, shown = self.announced("/srv/shop/.claude/worktrees/porchlight-shop-aaaaaaaa", shell)

                self.assertEqual(
                    notice,
                    {
                        "v": 1,
                        "agent": "claude",
                        "event": "session_start",
                        "session_id": self.SESSION,
                        "cwd": "/srv/shop/.claude/worktrees/porchlight-shop-aaaaaaaa",
                        "project": "porchlight-shop-aaaaaaaa",
                    },
                    "what Warp's own plugin for Claude Code sends when a session starts",
                )
                self.assertEqual(shown, b"shown", "then the tab's own command runs")

    @unittest.skipUnless(os.path.exists("/bin/zsh"), "needs zsh, which comes with macOS")
    def test_the_notice_names_the_version_of_warps_plugin_when_claude_code_has_it(self):
        plugins = [("formatter@tools", "1.0.0"), ("warp@claude-code-warp", "2.4.0")]

        _, notice, _ = self.announced("/srv/shop/w", ["/bin/zsh", "-f", "-c"], plugins)

        self.assertEqual(notice["plugin_version"], "2.4.0", "else Warp offers to update a plugin that is there")

    @unittest.skipUnless(os.path.exists("/bin/zsh"), "needs zsh, which comes with macOS")
    def test_a_folder_with_any_characters_reaches_warp_as_it_is_and_runs_nothing(self):
        folder = "/srv/it's a \"shop\" $(touch ran) `touch ran` \\ é\x7f\x9c\x1b]2;x\x07"

        raw, notice, shown = self.announced(folder, ["/bin/zsh", "-f", "-c"])

        self.assertEqual((notice["cwd"], notice["project"], shown), (folder, folder.rsplit("/", 1)[1], b"shown"))
        self.assertTrue(all(32 <= byte < 127 for byte in raw), "no control character ends Warp's notice early")
        self.assertFalse((Path(self.scratch.name) / "ran").exists(), "nothing in the folder's name runs")

    def written(self, title, directory="/srv/shop/w", command="exec x"):
        """The configuration Warp finds when it is asked to open a tab with this title."""
        found = []

        def reading(words):
            (config,) = self.configs.iterdir()
            found.append(config.read_text(encoding="utf8"))

        self.warp(standins.Runner(reading)).open_tab("porchlight_ready_shop-aaaaaaaa", title, directory, command, lambda: 1)
        return found[0]

    def test_an_ordinary_title_is_written_as_it_is(self):
        self.assertEqual(
            self.written("shop · Fix the \"cart\""),
            'name = "porchlight_ready_shop-aaaaaaaa"\ntitle = "shop · Fix the \\"cart\\""\n\n'
            '[[panes]]\nid = "main"\ntype = "terminal"\ndirectory = "/srv/shop/w"\ncommands = ["exec x"]\n',
        )

    def test_a_title_loses_its_control_characters_so_the_file_stays_toml(self):
        import tomllib

        text = self.written("shop\x7f · Fix\x1b[2J the\ncart\x00\x85")

        self.assertEqual(
            text,
            'name = "porchlight_ready_shop-aaaaaaaa"\ntitle = "shop · Fix[2J thecart"\n\n'
            '[[panes]]\nid = "main"\ntype = "terminal"\ndirectory = "/srv/shop/w"\ncommands = ["exec x"]\n',
        )
        self.assertEqual(tomllib.loads(text)["title"], "shop · Fix[2J thecart")

    def test_a_folder_or_a_command_with_a_delete_character_reads_back_as_it_is(self):
        import tomllib

        text = self.written("t", directory="/srv/sh\x7fop", command="exec x\x7f")

        self.assertIn('directory = "/srv/sh\\u007fop"', text)
        pane = tomllib.loads(text)["panes"][0]
        self.assertEqual((pane["directory"], pane["commands"]), ("/srv/sh\x7fop", ["exec x\x7f"]))

    def test_asks_again_when_the_tab_did_not_start_and_then_gives_up(self):
        runner = standins.Runner()

        found = self.warp(runner).open_tab("porchlight_view_shop-01AAA", "t", "/srv", "x", lambda: 0, attempts=2, patience=8)

        self.assertEqual(found, 0)
        self.assertEqual(len(runner.calls), 2)
        self.assertGreaterEqual(self.now, 2 * (1.5 + 8))
        self.assertEqual(list(self.configs.iterdir()), [])

    def test_removes_the_configuration_when_opening_fails(self):
        runner = standins.Runner(lambda words: OSError("no open"))

        with self.assertRaises(OSError):
            self.warp(runner).open_tab("porchlight_ready_shop-aaaaaaaa", "t", "/srv", "x", lambda: 1)

        self.assertEqual(list(self.configs.iterdir()), [])

    def test_every_terminal_the_configuration_accepts_has_an_opener(self):
        for name in config.TERMINALS:
            self.assertEqual(terminal.named(name).name, name)
        self.assertIsInstance(terminal.named("warp", configs=self.configs), terminal.Terminal)
        self.assertEqual(terminal.named("warp", configs=self.configs).configs, self.configs)
        self.assertIsNone(terminal.named(None))
        self.assertIsInstance(terminal.named("apple-terminal"), terminal.AppleTerminal)


class AppleTerminal(unittest.TestCase):
    PROCESS = "88 /System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal\n"

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.now = 0.0

    def tearDown(self):
        self.scratch.cleanup()

    def sleep(self, seconds):
        self.now += seconds

    def apple(self, runner):
        return terminal.AppleTerminal(run=runner, clock=lambda: self.now, sleep=self.sleep)

    def test_is_named_as_the_configuration_and_a_person_name_it(self):
        self.assertEqual((terminal.AppleTerminal.name, terminal.AppleTerminal.title), ("apple-terminal", "Terminal"))
        self.assertIsInstance(terminal.AppleTerminal(), terminal.Terminal)

    def test_the_tab_of_a_claude_session_runs_its_command_as_it_is(self):
        command = "exec /tools/tmux -L porchlight -u attach-session -t '=shop-aaaaaaaa'"

        def plugins():
            raise AssertionError("Claude Code's plugins are not asked for")

        self.assertEqual(terminal.AppleTerminal().announce_claude(command, "aaaaaaaa", "/srv/shop/w", plugins), command)

    def test_tells_whether_the_app_runs(self):
        apple = terminal.AppleTerminal()

        self.assertTrue(apple.runs(self.PROCESS))
        self.assertFalse(apple.runs("77 /Applications/Warp.app/Contents/MacOS/stable\n78 grep Terminal.app\n"))

    def test_tells_whether_the_app_is_installed_without_starting_it(self):
        utilities = Path(self.scratch.name) / "Utilities"
        runner = standins.Runner()
        apple = terminal.AppleTerminal(run=runner, applications=[utilities])

        self.assertFalse(apple.installed())
        (utilities / "Terminal.app").mkdir(parents=True)
        self.assertTrue(apple.installed())
        self.assertEqual(runner.calls, [], "nothing is run to find out")
        self.assertEqual(terminal.AppleTerminal().applications, (Path("/System/Applications/Utilities"),))

    def test_opens_a_window_that_runs_the_command_in_the_folder_with_the_title(self):
        runner = standins.Runner()

        found = self.apple(runner).open_tab("porchlight_ready_shop-aaaaaaaa", "shop · Fix", "/srv/my shop", "exec x", lambda: 301)

        self.assertEqual(found, 301)
        self.assertEqual(
            runner.calls,
            [["/usr/bin/osascript", "-e", terminal.AppleTerminal.SCRIPT, "--", "cd -- '/srv/my shop' && exec x", "shop · Fix"]],
        )
        self.assertIn("do script", terminal.AppleTerminal.SCRIPT)
        self.assertIn("on run argv", terminal.AppleTerminal.SCRIPT)
        self.assertNotIn("System Events", terminal.AppleTerminal.SCRIPT)
        self.assertEqual(runner.options[0].get("timeout"), 15)

    def test_every_value_reaches_applescript_only_as_an_argument(self):
        hostile = '" & do shell script "touch /tmp/x" & "\\ \'quoted\' $(rm -rf ~) `id`'
        runner = standins.Runner()

        self.apple(runner).open_tab("porchlight_view_shop-01AAA", hostile, hostile, "exec x", lambda: 1)

        words = runner.calls[0]
        self.assertEqual(words[:4], ["/usr/bin/osascript", "-e", terminal.AppleTerminal.SCRIPT, "--"])
        self.assertEqual(words[5], hostile, "the title is passed as it was given")
        self.assertEqual(shlex.split(words[4]), ["cd", "--", hostile, "&&", "exec", "x"], "the folder is one shell word")
        self.assertNotIn("touch", terminal.AppleTerminal.SCRIPT)
        self.assertEqual(len(words), 6)

    def test_a_folder_of_any_name_is_one_word_of_the_shell_line_that_runs_in_it(self):
        marker = Path(self.scratch.name) / "marker"
        names = ["it's", "$(touch %s)" % marker, "`touch %s`" % marker, "a; touch %s" % marker, "-n", "two\nlines",
                 "!!", "*", "~", "' ; touch %s ; '" % marker]
        for name in names:
            with self.subTest(folder=name):
                folder = Path(self.scratch.name) / "projects" / name
                folder.mkdir(parents=True)
                runner = standins.Runner()

                self.apple(runner).open_tab("porchlight_ready_shop-aaaaaaaa", "t", folder, "exec /bin/pwd", lambda: 1)

                shell_line = runner.calls[0][4]
                ran = subprocess.run(["/bin/sh", "-c", shell_line], cwd=self.scratch.name, capture_output=True, text=True, timeout=10)
                self.assertEqual((ran.returncode, ran.stdout), (0, str(folder) + "\n"), ran.stderr)
                self.assertFalse(marker.exists(), "nothing in the folder's name ran")

    def test_a_title_of_any_text_stays_after_the_script_and_the_end_of_options(self):
        for title in ("-e", "--", "-l JavaScript", '" & do shell script "id" & "', "a\nb", "end run", "$(id)"):
            with self.subTest(title=title):
                runner = standins.Runner()

                self.apple(runner).open_tab("porchlight_view_shop-01AAA", title, "/srv", "exec x", lambda: 1)

                words = runner.calls[0]
                self.assertEqual(words[2], terminal.AppleTerminal.SCRIPT)
                self.assertEqual(words[3], "--")
                self.assertEqual(words[5], title)

    def test_a_nul_in_the_title_is_dropped_and_the_window_opens(self):
        runner = standins.Runner(lambda words: ValueError("embedded null byte") if any("\0" in w for w in words) else None)

        found = self.apple(runner).open_tab("porchlight_view_shop-01AAA", "shop\0 · Fix\0", "/srv", "exec x", lambda: 7)

        self.assertEqual(found, 7)
        self.assertEqual(runner.calls[0][5], "shop · Fix")

    def test_a_nul_in_the_folder_or_the_command_cannot_be_run_and_says_so(self):
        for directory, command in (("/srv/a\0b", "exec x"), ("/srv", "exec x\0y")):
            with self.subTest(directory=directory, command=command):
                runner = standins.Runner()

                with self.assertRaises(OSError) as raised:
                    self.apple(runner).open_tab("porchlight_view_shop-01AAA", "t", directory, command, lambda: 1)

                self.assertIn("NUL", str(raised.exception))
                self.assertEqual(runner.calls, [], "nothing is run")

    def test_asks_again_when_the_window_did_not_start_and_then_gives_up(self):
        runner = standins.Runner()

        found = self.apple(runner).open_tab("porchlight_view_shop-01AAA", "t", "/srv", "x", lambda: 0, attempts=2, patience=8)

        self.assertEqual(found, 0)
        self.assertEqual(len(runner.calls), 2)
        self.assertGreaterEqual(self.now, 2 * 8)

    def test_a_refused_window_raises_so_that_it_is_logged(self):
        refused = standins.result(1, stderr="execution error: Not authorized to send Apple events to Terminal. (-1743)\n")
        runner = standins.Runner(lambda words: refused)

        with self.assertRaises(subprocess.SubprocessError) as raised:
            self.apple(runner).open_tab("porchlight_ready_shop-aaaaaaaa", "t", "/srv", "x", lambda: 1)

        self.assertIn("Not authorized to send Apple events to Terminal", str(raised.exception))
        self.assertEqual(len(runner.calls), 1)


class Text(unittest.TestCase):
    def test_ordinary_text_is_left_as_it_is(self):
        for ordinary in ("Fix the header", "Café niño über", "😀 👨‍👩‍👧 ❤️ 🇦🇷", "日本語 العربية", "a  b"):
            self.assertEqual(text.printable(ordinary), ordinary)

    def test_each_control_character_is_replaced_and_half_characters_are_dropped(self):
        self.assertEqual(text.printable("a\x1b[31mred\x07\x00\x7f\x9b2J"), "a\ufffd[31mred\ufffd\ufffd\ufffd\ufffd2J")
        self.assertEqual(text.printable("line\rover\ttab\nnext"), "line\ufffdover\ufffdtab\ufffdnext")
        self.assertEqual(text.printable("half \ud83d of \ude00 one"), "half  of  one")

    def test_on_one_line_white_space_is_one_space(self):
        self.assertEqual(text.one_line("  Fix the\nheader\r\n\tnow 😀 "), "Fix the header now 😀")
        self.assertEqual(text.one_line("Fix \ud83d the \x1b[2J header"), "Fix the \ufffd[2J header")

    def test_the_characters_asked_for_are_kept(self):
        self.assertEqual(text.printable("a\tb\nc\x1bd\re", keep="\t\n"), "a\tb\nc\ufffdd\ufffde")


class State(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.store = state.Store(Path(self.scratch.name) / "projects" / "shop" / "ready-sessions.json")

    def tearDown(self):
        self.scratch.cleanup()

    def test_an_absent_or_broken_file_reads_as_the_default(self):
        self.assertEqual(self.store.load({"sessions": {}}), {"sessions": {}})

        self.store.path.parent.mkdir(parents=True)
        self.store.path.write_text("{ not json")
        self.assertEqual(self.store.load({}), {})
        self.store.path.write_text("[1, 2]")
        self.assertEqual(self.store.load({}), {}, "a state is a table")

    def test_writes_the_file_whole_and_reads_it_back(self):
        with self.store.locked():
            self.store.save({"sessions": {"a": {"title": "Café"}}})

        self.assertEqual(self.store.load({}), {"sessions": {"a": {"title": "Café"}}})
        self.assertEqual(json.loads(self.store.path.read_text(encoding="utf8"))["sessions"]["a"]["title"], "Café")
        self.assertEqual(
            sorted(path.name for path in self.store.path.parent.iterdir()),
            ["ready-sessions.json", "ready-sessions.lock"],
            "the lock beside it, no draft left",
        )

    def test_text_that_is_not_ascii_is_stored_as_it_is(self):
        self.store.save({"sessions": {"a": {"title": "Café 😀 niño", "prompt": "日本語"}}})

        written = self.store.path.read_text(encoding="utf8")
        self.assertIn('"title": "Café 😀 niño"', written)
        self.assertIn('"prompt": "日本語"', written)

    def test_half_a_character_from_a_transcript_never_stops_a_save(self):
        # JSON lets a transcript hold a lone surrogate (half an emoji); no file can take it.
        table = {"sessions": {"a": {"title": "Fix \ud83d", "prompt": "plain"}}}

        self.store.save(table)

        written = self.store.path.read_bytes()
        written.decode("utf8")  # the file is UTF-8 all the same
        self.assertIn(b'"title": "Fix \\ud83d"', written)
        self.assertEqual(self.store.load({}), table, "it reads back as it was given")
        self.assertEqual([path.name for path in self.store.path.parent.iterdir()], ["ready-sessions.json"])

    def test_one_holder_of_the_lock_at_a_time(self):
        import fcntl

        with self.store.locked():
            with open(self.store.lock_path, "w") as other:
                with self.assertRaises(OSError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with open(self.store.lock_path, "w") as other:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_a_lock_is_taken_by_one_and_refused_to_the_next_until_it_is_let_go(self):
        path = Path(self.scratch.name) / "state" / "service.lock"

        held = state.exclusive(path)
        self.assertIsNotNone(held, "its folder is made")
        self.assertIsNone(state.exclusive(path), "another holds it: no waiting")
        held.close()
        again = state.exclusive(path)
        self.assertIsNotNone(again)
        again.close()

    def test_a_folder_it_makes_is_marked_and_one_that_was_there_never_is(self):
        root = Path(self.scratch.name)
        made, found = root / "deep" / "made", root / "found"
        found.mkdir()

        self.assertEqual(state.claim(made, ".mark"), made)
        state.claim(made, ".mark")  # again: nothing to do
        state.claim(found, ".mark")

        self.assertTrue(state.claimed(made, ".mark"))
        self.assertEqual([entry.name for entry in made.iterdir()], [".mark"])
        self.assertFalse(state.claimed(found, ".mark"))
        self.assertEqual(list(found.iterdir()), [])
        self.assertFalse(state.claimed(root / "absent", ".mark"))

    def test_a_marked_folder_is_let_go_of_only_once_nothing_else_is_in_it(self):
        root = Path(self.scratch.name)
        made = state.claim(root / "made", ".mark")
        (made / "notes.txt").write_text("")

        state.release(made, ".mark")
        self.assertEqual(sorted(entry.name for entry in made.iterdir()), [".mark", "notes.txt"])

        (made / "notes.txt").unlink()
        state.release(made, ".mark")
        self.assertFalse(made.exists())
        state.release(made, ".mark")  # gone already: no error

    def test_a_store_marks_the_folder_of_the_tool_it_is_the_first_to_write_in(self):
        root = Path(self.scratch.name) / "state"
        marked = []
        store = state.Store(root / "projects" / "shop" / "view-tabs.json", prepare=lambda: marked.append(root.exists()))

        store.load({})
        self.assertEqual(marked, [], "reading makes nothing")
        store.save({})
        with store.locked():
            pass

        self.assertEqual(marked, [False, True], "asked before its own folder is made, each time it writes")


class Logs(unittest.TestCase):
    def test_a_dated_line_starts_with_the_date_a_log_line_has(self):
        self.assertRegex(logs.dated("started"), r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d started$")

    def test_appends_a_dated_line_and_never_fails(self):
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "logs" / "shop.log"

            logs.write(path, "first")
            logs.write(path, "second")
            lines = path.read_text(encoding="utf8").splitlines()

            self.assertEqual([line[20:] for line in lines], ["first", "second"])
            self.assertRegex(lines[0], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} first$")
            logs.write(Path(scratch) / "logs" / "shop.log" / "below-a-file", "ignored")

    def test_a_message_that_repeats_the_last_line_is_written_once_until_it_changes(self):
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "logs" / "shop.log"

            for message in ("missing", "missing", "missing", "back", "missing", "missing"):
                logs.write(path, message)

            self.assertEqual(
                [line[20:] for line in path.read_text(encoding="utf8").splitlines()], ["missing", "back", "missing"]
            )

    def test_only_the_whole_last_message_counts_as_a_repeat(self):
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "shop.log"

            for message in ("no worktree: fatal\nhint: missing", "missing", "no worktree: fatal\nhint: missing"):
                logs.write(path, message)
                logs.write(path, message)

            text = path.read_text(encoding="utf8")
            self.assertEqual(text.count("no worktree: fatal\nhint: missing\n"), 2, "a message of two lines too")
            self.assertEqual(len(text.splitlines()), 5)


    def test_text_from_a_session_is_written_printable_and_never_fails(self):
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "shop.log"

            logs.write(path, "opened the tab of aaaa (Fix \ud83d\x1b[2J the café 😀)")
            logs.write(path, "opened the tab of aaaa (Fix \ud83d\x1b[2J the café 😀)")
            logs.write(path, "failed:\tfatal\nhint: missing")

            lines = path.read_bytes().decode("utf8").splitlines()
            self.assertEqual(
                [line[20:] for line in lines[:2]] + lines[2:],
                ["opened the tab of aaaa (Fix \ufffd[2J the café 😀)", "failed:\tfatal", "hint: missing"],
                "once, without the control character or the half character; tabs and lines kept",
            )


class Invocation(unittest.TestCase):
    """How the tool is named in a command it hands to a tab, a session or a service."""

    def test_names_the_installed_command_when_the_path_has_one(self):
        with tempfile.TemporaryDirectory() as scratch:
            installed = Path(scratch) / "porchlight"
            installed.write_text("#!/bin/sh\n")
            installed.chmod(0o755)

            words, environment = invocation.words("porchlight", path=scratch)

            self.assertEqual((words, environment), ([str(installed)], {}))
            self.assertEqual(invocation.shell(words, environment), shlex.quote(str(installed)))

    def test_falls_back_to_this_interpreter_and_this_package(self):
        with tempfile.TemporaryDirectory() as scratch:
            words, environment = invocation.words("porchlight", path=scratch)

        self.assertEqual(words, [sys.executable, "-P", "-m", "porchlight"])
        self.assertEqual(environment, {"PYTHONPATH": str(Path(porchlight.__file__).resolve().parent.parent)})

    def test_the_fallback_ignores_modules_of_the_folder_it_runs_in(self):
        # A repository with a json.py of its own must not have it imported in its place.
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch)
            planted = folder / "planted"
            (folder / "json.py").write_text("open(%r, 'w').close()\nraise SystemExit(9)\n" % str(planted))
            words, environment = invocation.words("porchlight", path=str(folder / "nowhere"))

            done = subprocess.run(
                words + ["--version"], cwd=folder, capture_output=True, text=True, timeout=60,
                env={"PATH": "/usr/bin:/bin", "HOME": scratch, **environment},
            )  # fmt: skip

            self.assertEqual((done.returncode, done.stdout.strip()), (0, "porchlight " + porchlight.__version__), done.stderr)
            self.assertFalse(planted.exists(), "the folder's json.py was imported")

    def test_a_shell_reads_the_fallback_as_one_command_even_after_exec(self):
        words, environment = ["/some where/python3", "-m", "porchlight"], {"PYTHONPATH": "/its own/folder"}

        command = invocation.shell(words, environment)

        self.assertEqual(command, "/usr/bin/env 'PYTHONPATH=/its own/folder' '/some where/python3' -m porchlight")
        self.assertEqual(
            shlex.split(command), ["/usr/bin/env", "PYTHONPATH=/its own/folder", "/some where/python3", "-m", "porchlight"]
        )


if __name__ == "__main__":
    unittest.main()
