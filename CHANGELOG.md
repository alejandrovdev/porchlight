# Changelog

Each release of porchlight, newest first. Versions follow `MAJOR.MINOR.PATCH`; while the
major version is 0, a minor release may change commands or the configuration file.

## [Unreleased]

## [1.1.4] - 2026-12-03

### Fixed

- `deinit` did not end a project's free ready session when the project's folder no longer
  existed: it said nothing about it, the session kept running, and the project's state was
  kept. It now ends every free session of the project whether its folder is there or not,
  says that nothing in the folder was tidied, and removes the state once nothing of the
  project runs; a session someone wrote in keeps running. `uninstall` does the same for a
  project whose folder is gone. A free session that does not end is said, and the command
  exits 1.
- A free session someone wrote in since the service's last pass was said to have ended
  when `deinit` or `uninstall` left it running. It no longer is.

### Changed

- The README and How porchlight works explain what runs on your Mac, the life of a session
  and what comes back after a restart with three diagrams.

## [1.1.3] - 2026-12-02

### Fixed

- In Warp, the tab of a session started from the phone showed a terminal's icon instead of
  Claude Code's: the session started hidden, in tmux, so Warp's plugin for Claude Code never
  told Warp about it. The tab now tells Warp itself, with the plugin's version when Claude
  Code has the plugin, before it attaches.

## [1.1.2] - 2026-12-01

### Fixed

- A session in use could be closed, and the ready session dropped, while the Mac shut
  down: the service outlives its sessions by a few seconds, saw them end and counted them
  as ended, so they were not resumed once the Mac started again, and a new ready session
  appeared in the app. A session that ends without the app archiving it now waits a minute
  before it counts as ended. Archiving it in the app still ends it at once; closing its tab
  on the Mac is counted about a minute later, and a tab closed less than a minute before
  the Mac shuts down comes back after the restart.

## [1.1.1] - 2026-12-01

### Fixed

- The sessions a project's Remote Control server started did not get the `PATH` your
  `.zshrc` builds, as ready sessions do: a tool installed with a Node version manager or in
  `~/.local/bin` was not found (`node not found`, `command not found: node`). The server now
  starts with the environment of your login shell, asked when it starts, and so does every
  session it starts; when the shell fails or takes longer than 15 seconds, it starts with
  the service's environment as before. Its log says which.

## [1.1.0] - 2026-12-01

### Added

- How to upgrade porchlight with Homebrew without stopping the sessions, in
  [Setting up porchlight](docs/setup.md#upgrade).
- After the Mac restarts, the sessions that were in use come back online in the app as the
  same sessions, and their tabs open again.
- A project's folder no longer has to be a git repository with a commit. A folder that is
  not a repository, or a repository made with `git init` where nothing was committed yet,
  is linked as it is: its sessions run in the folder itself, without worktrees or branches,
  and share it; its server starts sessions there too (`--spawn same-dir`), and nothing is
  tidied. A folder outside any repository needs no git; one with a `.git` needs git to
  tell, and is kept as a repository with worktrees while git fails. `doctor` says
  `no worktrees` and why. Before,
  `init` refused a folder outside a git repository, and a repository without a commit made
  no session (`no worktree for ...`).

### Fixed

- Installed with Homebrew, porchlight did not recognize the read-only view of a server's
  session it had just opened, took the tab for failed and opened it again, up to six tabs
  for one session. It now recognizes the view the Homebrew command runs.
- A restart of the Mac no longer leaves the ready session offline in the app with a new one
  beside it: the ready session comes back as the same session.
- The troubleshooting guide says what Claude Code does now: closing a session's tab
  archives it in the app; only a shutdown leaves it offline.

### Changed

- The README keeps the overview and the quick start. The reference moved to `docs/`:
  setting up, features, configuration, commands, and security and privacy; the code's
  layout and the rehearsal moved to the contributing guide.

## [1.0.0] - 2026-11-25

The first stable release: from here on, what the README's
[Compatibility](README.md#compatibility) section lists changes only in a major release.

### Added

- `status`, `doctor` and the project's log say when a ready session waits for you to trust
  its folder (Claude Code's workspace trust question), with the command that attaches to it.
- `doctor` reports Claude Code's version: a problem below 2.1.92, a recommendation below
  2.1.327.
- The compatibility promise in the README, a contributing guide, a security policy with
  private reporting, and a bug report template.
- A check that installs porchlight from the tap on a clean Mac.

### Changed

- A finished worktree is kept when a file `.worktreeinclude` lists was changed in it.
- `uninstall --purge` also removes the logs of projects no longer linked, and says what it
  keeps; `deinit` says that the waiting session's worktree is removed.
- A `base` that starts with `-` is refused.

### Security

- Text that comes from a session (titles, first prompts, app session ids, the model's
  output in the live view) is printed and logged without control characters, so it cannot
  move the cursor, change the terminal's title or clipboard, or hide lines.
- Half of an emoji in a title or prompt can no longer stop the state from being saved,
  which made porchlight start a new session at every pass.
- tmux receives a session's folder literally, so a folder with `#` in its name starts the
  session in the right place; the printed attach and `resume-list` commands are quoted.
- A copy of porchlight run from a clone uses `python -P`, so a project's own modules are not
  imported in its place.
- Warp tab files stay valid whatever a session's title holds.

## [0.1.5] - 2026-11-25

### Added

- Ready sessions copy into their worktree the ignored files the repository's
  `.worktreeinclude` lists, as Claude Code does for its own worktrees.
- Once the server's ended session's worktree is removed, its branch is deleted with
  `git branch -d` when all its commits are on the base branch.
- `doctor` advises `git remote set-head origin --auto` when a repository's origin has no
  recorded default branch.
- The MIT License; the repository and its Homebrew tap are public.
- Continuous integration on macOS with Python 3.11 and 3.15, this changelog, and `docs/`
  for how porchlight works and for troubleshooting.

## [0.1.4] - 2026-11-25

### Added

- `setup`, `init` and `deinit` draw each step as a whole screen in a terminal with 256
  colors and UTF-8: a status bar with a progress bar, the name in large pixels, the steps,
  options in a panel with a bar under the cursor, and a panel about the option the cursor
  is on. From 112 by 32 an animated porch lantern and the answers so far join them.
- `setup` offers to install missing prerequisites (Claude Code, git, tmux, Warp) with
  Homebrew, after a warning; they are installed only after the summary is confirmed.
  `--install-missing` answers that screen.
- Terminal.app as a second terminal for tabs, and `None` for a Mac where no tab opens.
- `doctor` checks Claude Code's sign-in and the login agents.
- `retry` clears a free session's back-off; `status` shows it.
- The server's ended sessions have their worktrees removed.

### Fixed

- `status` shows ready sessions only for projects that have them, and how to attach to a
  session whose tab was given up on.
- A relative project path is refused.
- After `uninstall`, `--purge` no longer advises archiving sessions in the app.
- Locked worktrees of the server's sessions are left alone, with the reason logged once.

## [0.1.3] - 2026-11-25

### Added

- `setup` asks whether keep-awake holds on battery too (`--keep-awake always|plugged-in`).

## [0.1.2] - 2026-11-25

### Fixed

- A server runs in the configuration's permission mode at every start, and
  `apply --servers` restarts a server whose mode changed.

## [0.1.1] - 2026-11-25

### Added

- `init` says when a new name renames a linked project.

### Fixed

- Keep-awake also keeps the Mac from idle sleep on battery.

## [0.1.0] - 2026-11-24

First release: a session always ready for the Claude mobile app, terminal tabs that open
and close with the phone's sessions, closed sessions reopened by name, the Remote Control
server's sessions followed and listed in `/resume`, keep-awake, and `setup`, `init`,
`deinit`, `apply`, `status`, `doctor`, `reopen`, `view`, `start`, `stop` and `uninstall`.

[Unreleased]: https://github.com/alejandrovdev/porchlight/compare/v1.1.4...HEAD
[1.1.4]: https://github.com/alejandrovdev/porchlight/compare/v1.1.3...v1.1.4
[1.1.3]: https://github.com/alejandrovdev/porchlight/compare/v1.1.2...v1.1.3
[1.1.2]: https://github.com/alejandrovdev/porchlight/compare/v1.1.1...v1.1.2
[1.1.1]: https://github.com/alejandrovdev/porchlight/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/alejandrovdev/porchlight/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/alejandrovdev/porchlight/compare/v0.1.5...v1.0.0
[0.1.5]: https://github.com/alejandrovdev/porchlight/compare/v0.1.4...v0.1.5
[0.1.4]: https://github.com/alejandrovdev/porchlight/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/alejandrovdev/porchlight/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/alejandrovdev/porchlight/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/alejandrovdev/porchlight/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/alejandrovdev/porchlight/releases/tag/v0.1.0
