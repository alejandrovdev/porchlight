# How porchlight works

Part of [porchlight](../README.md). What runs on your Mac, how a session lives, and where its work goes.

porchlight runs as a service, `porchlight run`, under a login agent: launchd starts it when
you log in and starts it again if it ends. It reads the configuration file, keeps the
sessions of each project running, and follows what happens in them by reading the
transcripts Claude Code writes. Each project with the `server` feature has a login agent of
its own, which runs that project's Remote Control server
(`porchlight server <project> --permission-mode <mode>`) in its repository. porchlight never talks to Claude's servers itself: every session is an
ordinary `claude` process, connected through Remote Control.

```mermaid
flowchart LR
    app["Claude mobile app"]
    rc(["Claude Remote Control"])

    subgraph mac["Your Mac"]
        direction TB
        launchd["launchd<br/>login agents"]
        config[("config.toml")]
        service["porchlight run<br/>the service"]
        tab["Terminal tab"]

        subgraph project["Each project: a folder, usually a git repository"]
            direction TB
            server["Remote Control server<br/>sessions the app creates"]
            ready["Ready session<br/>hidden in tmux"]
            inuse["Session in use"]
            logs[("Session transcripts")]
        end
    end

    app <--> rc
    rc <-- "every session" --> project

    launchd -- "starts at login,<br/>restarts if it ends" --> service
    launchd -- "one agent per project<br/>with the server feature" --> server
    config -- "read on every pass" --> service
    service -- "prepares in its own worktree" --> ready
    ready -- "your first message" --> inuse
    inuse -- "writes" --> logs
    service -- "reads" --> logs
    service -- "opens on first use<br/>ends on archive" --> tab
    tab -- "shows" --> inuse
```

The service works in passes. A pass goes over every project: it keeps one ready session
waiting, opens the tab of a session that is now in use, ends a session the app archived,
tidies what ended, opens the read-only tabs of the server's sessions, updates the
`/resume` copies and removes the worktrees the server's ended sessions left, each only for
the projects that have that feature. A pass comes as soon as
the configuration file or a session's transcript changes, and every 20 seconds otherwise
(the process list cannot be watched). A burst of changes makes one pass.

- One project that fails, or whose folder is missing, is written to its log; the others
  still run.
- A configuration file that stops parsing is reported once in the service's log, and the
  last one that parsed keeps being served until the file is fixed.
- Only one service runs at a time. Sessions and tabs keep running when the service restarts.

## The environment of a session

launchd starts the service and the servers with next to no environment, so porchlight gives
every session the one your login shell builds, as a terminal tab would:

- A ready session runs in a login shell (`zsh -l -i`) inside porchlight's tmux server.
- A project's Remote Control server asks a login shell for its environment when it starts
  and runs with it, so every session it starts gets it too. The shell has 15 seconds;
  when it fails, prints nothing usable or takes longer, the server starts with the
  service's environment instead. The server's log says which one it started with.

Both shells start from the same clean environment: your home folder, user name, language and
SSH agent, and a `PATH` with Homebrew's and the system's folders. Whatever your `.zprofile`
and `.zshrc` add (a Node version manager, `~/.local/bin`, variables you export) comes on
top. `PATH` keeps the order your shell gave it and still holds Homebrew's and the system's
folders. A server keeps the environment it started with: a change to `.zshrc` reaches its
sessions once it restarts.

## The life of a session

```mermaid
sequenceDiagram
    actor You as You on the phone
    participant Ready as Ready session
    participant P as porchlight
    participant Tab as Terminal tab

    Note over Ready: hidden in tmux, connected to the app
    You->>Ready: first message
    Ready-->>P: the transcript shows a prompt
    P->>Tab: open a tab on the session
    P->>P: prepare the next ready session
    You->>Ready: keep working from the phone or the Mac
    You->>Ready: archive in the app
    Ready-->>P: the transcript shows the archive
    P->>Ready: stop
    Note over Tab: closes with the session
    P->>P: remove the worktree if nothing in it would be lost
    You->>Ready: ask the next ready session to reopen it by name
    Ready->>P: porchlight reopen, with the name
    P->>Tab: resume it in a new tab, back online in the app
```

Each ready session works in its own git worktree, `.claude/worktrees/porchlight-<project>-<id>`
in the repository, on a branch of the same name that starts from the project's base branch.
Two tasks never share files. When a session ends, its worktree is removed (and its branch
deleted) only if it is clean, everything committed in it is on the base branch, and every
file `.worktreeinclude` lists in it is the repository's own, unchanged (a copy changed in
the worktree, or a listed file only the worktree has, keeps it); other ignored files, such
as build output, are removed with it. Otherwise it is left where it is for you to pick up,
and the project's log says why.
Closing a session's tab ends the session, and Claude Code archives it in the app; it then
counts as closed, and `reopen` brings it back.

A shutdown ends the sessions without a word to the app, which keeps them listed, offline.
When the Mac starts again, the service's first pass resumes, hidden, the ready session and
each session that was in use, as the same sessions: they come back online, a session in
use gets its tab again, and no other ready session is prepared. porchlight tells a shutdown
from a closed tab by the time the Mac started. A session that does not start again is
dropped (the ready one, which a new one replaces) or counts as closed (one in use).

While the Mac shuts down, the service can outlive its sessions by a few seconds. So a
session that ends without the app archiving it waits a minute before porchlight counts it
as ended: the ready one before it is replaced, one in use before it counts as closed and
its worktree is tidied. A session the app archives still ends at once. A session you close
on the Mac ends in the app at once, and porchlight counts it as closed a minute or so later;
`reopen` finds it from then on. So a session whose tab you closed less than a minute before
the Mac shut down comes back after the restart, like the others: close it again.

If the repository has a `.worktreeinclude` file at its top level, a new session's worktree
gets a copy of the files it lists before the session starts, as Claude Code does for the
worktrees it creates. The file uses `.gitignore` patterns, and only files git ignores are
copied, such as `.env` or local settings; tracked files are in the worktree already. A
pattern naming a folder copies the ignored files in it. Symbolic links, anything under
`.claude/worktrees/` and anything that would land outside the worktree are skipped, and a
file the worktree already has is left alone. The project's log says how many files were
copied, and names any it could not copy; the session starts either way.

The Remote Control server gives each of its sessions a worktree too,
`.claude/worktrees/bridge-cse_<id>`, and leaves it there when the session ends. For a
project with `server`, porchlight removes such a worktree by the same rule, once no
process runs its session and neither the worktree nor its transcript has changed for 10
minutes: only when it is clean (nothing changed, nothing untracked), its HEAD is on the
base branch and no file `.worktreeinclude` lists was changed in it. Otherwise it is unlocked and left, and the project's log says why. A locked
one is looked at only when Claude Code locked it (its lock reason starts with `claude `)
and no process that reason names still runs; any other lock is left as it is, still
locked, and the log says so. Once such a worktree is removed, porchlight also deletes the
branch the server made for it, `worktree-bridge-cse_<id>`, with `git branch -d` and never
`-D`: only when every commit of that branch is already on the base branch and no other
worktree has it checked out. Otherwise the branch stays, and the log says why, once; if
the main checkout is on another branch, git may refuse to delete it, and the log says so
too. porchlight never deletes any other branch of the server. porchlight checks each one
once after its session ended, and again only when something in it or in the repository's
branches changed, or when the process that held its lock ended; the log says why a
worktree is left only when that reason is new. It touches nothing else of the server: a
folder of another name, one git does not list as a worktree of the repository, and any
case git cannot answer are left as they are.

The base branch is the project's `base`, else the default branch git recorded for the
repository's `origin`, else, for a repository without `origin`, the branch its main
checkout is on. porchlight does not fetch: a new worktree starts from that branch as your
repository knows it.

A project's folder that is not a git repository, or is one where nothing was committed yet,
gets no worktrees: each ready session runs in the folder itself, on no branch of its own,
and the server starts its sessions there too (`--spawn same-dir`). The sessions then share
the folder, and nothing is tidied when one ends. Whatever the case, porchlight only ever
removes a folder right inside the repository's `.claude/worktrees`, never the project's own
folder. See [Features](features.md#a-folder-without-worktrees).

## Text that comes from a session

Titles, first prompts, app session ids and what the model writes in the live view come
from the session, and so, in the end, from whoever writes in the app or from what the
session read. porchlight prints and logs them with every control character replaced (by
U+FFFD), so they cannot move the cursor, change a terminal's title or clipboard, or hide
lines; tabs and line breaks stay in the live view and the logs. Text that cannot be stored
as it is, such as half of an emoji, is kept as an escape in the state file and dropped from
titles and prompts.

