"""Git worktrees: where a repository keeps them, whether a folder gets them at all, and
adding, locking and removing one."""

import os
import subprocess
from pathlib import Path

FOLDER = (".claude", "worktrees")  # where Claude Code keeps a repository's worktrees
SERVER_PREFIX = "bridge-"  # the Remote Control server names a session's worktree bridge-<session>
BRANCH_PREFIX = "worktree-"  # Claude Code names a worktree's branch worktree-<its folder's name>


class Git:
    """Runs git in a folder. `tool` is where git is; `run` stands in for subprocess.run."""

    def __init__(self, tool, run=subprocess.run):
        self.tool = tool
        self.run = run

    def __call__(self, directory, *arguments):
        return self.run(
            [self.tool, "-C", str(directory)] + list(arguments), capture_output=True, text=True, timeout=180
        )


def folder(repository):
    return Path(repository).joinpath(*FOLDER)


def of_server_session(repository, session):
    return folder(repository) / (SERVER_PREFIX + session)


def in_worktrees_folder(repository, path):
    """Whether a path is a folder right inside the repository's worktrees folder, links
    resolved: the only place a worktree is ever removed from. Never the repository's own
    folder, nor any folder above, beside or deeper."""
    real = Path(os.path.realpath(path))
    return real != Path(os.path.realpath(repository)) and real.parent == Path(os.path.realpath(folder(repository)))


def uses_worktrees(git, directory):
    """Whether sessions started in a folder get worktrees of their own: only when the folder
    is in a git repository with at least one commit (any reference, HEAD's included). A
    folder in no repository, or in one where nothing was committed yet (`git init` alone),
    gets none: its sessions run in the folder itself.

    `git` runs git; None when git is not installed. A folder with no `.git` in it or in a
    folder above is then in no repository, and git is not needed; one with a `.git` is
    taken to get worktrees, as before: git is needed to work in it, and to tell.

    A folder with a `.git` where git finds no reference runs in the folder only when git
    answers that it is in a repository: a git that fails (Apple's git without its command
    line tools exits 1 to everything) leaves it taken for a repository with worktrees, so
    its sessions never run in a checkout someone works in."""
    if git is None:
        return has_git_entry(directory)
    if git(directory, "show-ref", "--head", "--quiet").returncode == 0:
        return True
    if not has_git_entry(directory):
        return False
    return not is_repository(git, directory)


def has_git_entry(directory):
    """Whether a folder, or a folder above it, has a `.git` in it."""
    start = Path(os.path.abspath(directory))
    return any((place / ".git").exists() for place in (start, *start.parents))


def is_repository(git, directory):
    """Whether a folder is a checkout of a git repository."""
    answer = git(directory, "rev-parse", "--is-inside-work-tree")
    return answer.returncode == 0 and answer.stdout.strip() == "true"


def top_level(git, directory):
    """The top folder of the repository a folder is in, as git names it; None when the
    folder is in none."""
    answer = git(directory, "rev-parse", "--show-toplevel")
    found = answer.stdout.strip() if answer.returncode == 0 else ""
    return Path(found) if found else None


def default_base(git, repository):
    """The default branch of the repository's origin, as git recorded it; None when it did not."""
    answer = git(repository, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    name = answer.stdout.strip()
    return name if answer.returncode == 0 and name else None


def has_remote(git, repository, name):
    return git(repository, "remote", "get-url", name).returncode == 0


def branch_exists(git, repository, branch):
    return git(repository, "rev-parse", "--verify", "--quiet", "refs/heads/" + branch).returncode == 0


def add(git, repository, path, reason, commit, *options):
    """Add a locked worktree on a commit or a branch; `options` such as "-b", name or "--detach"."""
    return git(repository, "worktree", "add", "--lock", "--reason", reason, *options, str(path), commit)


def lock(git, repository, path, reason):
    return git(repository, "worktree", "lock", "--reason", reason, str(path))


def unlock(git, repository, path):
    return git(repository, "worktree", "unlock", str(path))


def remove(git, repository, path):
    return git(repository, "worktree", "remove", str(path))


def delete_branch(git, repository, branch):
    return git(repository, "branch", "-D", branch)


def delete_merged_branch(git, repository, branch):
    """Delete a branch only as far as git finds it merged: `-d`, never `-D`."""
    return git(repository, "branch", "-d", branch)


def branch_of(name):
    """The branch Claude Code makes for a worktree of this folder name."""
    return BRANCH_PREFIX + name


def checked_out(git, repository):
    """The branches the repository's worktrees have checked out, the main checkout too:
    {branch: folder}. None when git cannot tell."""
    answer = git(repository, "worktree", "list", "--porcelain")
    if answer.returncode != 0:
        return None
    found = {}
    folder = None
    for line in answer.stdout.splitlines():
        if line.startswith("worktree "):
            folder = line[len("worktree ") :]
        elif folder is not None and line.startswith("branch refs/heads/"):
            found[line[len("branch refs/heads/") :]] = folder
    return found


def current_branch(git, path):
    return git(path, "branch", "--show-current").stdout.strip()


def is_clean(git, path):
    status = git(path, "status", "--porcelain")
    return status.returncode == 0 and not status.stdout.strip()


def is_merged(git, path, base):
    """Whether everything committed in a worktree is already on a branch."""
    return git(path, "merge-base", "--is-ancestor", "HEAD", base).returncode == 0


def is_on(git, repository, branch, base):
    """Whether every commit of a branch is on the base: True, False, or None when git cannot tell."""
    answer = git(repository, "merge-base", "--is-ancestor", branch, base).returncode
    return {0: True, 1: False}.get(answer)
