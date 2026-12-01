"""The environment of the user's login shell, as a terminal tab gets it.

A background service starts with next to no environment: what the user's `.zshrc` sets,
such as the folders of a Node version manager or `~/.local/bin` in PATH, is not there. A
hidden session gets it from the login shell it runs in (see `tmux`); a program that starts
without a shell asks one for it here, from the same clean environment.

The shell prints a marker, then every variable ended by a NUL (`env -0`), so whatever the
shell's startup files print before it is left out, and a value may hold any character but
NUL. The variables that belong to the shell that answered (its folder, its depth, its last
command) are left out too.
"""

import os
import subprocess

from .tmux import SHELL, clean_environment

MARKER = "porchlight-login-environment"
PROGRAM = "printf '%%s\\0' %s; exec /usr/bin/env -0" % MARKER  # nothing runs after env, not even .zlogout
TIMEOUT = 15  # seconds the shell has to answer
SHELL_LOCAL = ("PWD", "OLDPWD", "SHLVL", "_")


def parsed(output):
    """The variables printed after the marker, {name: value}; None when there is no marker
    or no variable after it. What follows the last NUL is no whole variable."""
    start = output.find(MARKER.encode() + b"\0")
    if start < 0:
        return None
    found = {}
    for entry in output[start + len(MARKER) + 1 :].split(b"\0")[:-1]:
        name, equals, value = entry.partition(b"=")
        if equals and name and os.fsdecode(name) not in SHELL_LOCAL:
            found[os.fsdecode(name)] = os.fsdecode(value)
    return found or None


def login_environment(environ, path, run=subprocess.run, log=None):
    """The environment the user's login shell (`zsh -l -i`) builds, started from
    `clean_environment(environ, path)`, as a hidden session's shell starts; None when the
    shell cannot run, fails, takes longer than TIMEOUT seconds or prints no environment,
    and then `log` is told why. Nothing is read from the terminal: there is none."""
    try:
        answer = run(
            [SHELL, "-lic", PROGRAM],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=TIMEOUT,
            env=clean_environment(environ, path),
        )
    except subprocess.TimeoutExpired:
        why = "it took longer than %d seconds" % TIMEOUT
    except (OSError, subprocess.SubprocessError) as error:
        why = "it could not start: %s" % error
    else:
        found = parsed(answer.stdout or b"") if answer.returncode == 0 else None
        if found is not None:
            return found
        why = "it exited with status %d" % answer.returncode if answer.returncode != 0 else "it printed no environment"
    if log is not None:
        log(why)
    return None
