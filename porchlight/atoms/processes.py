"""The processes of the Mac: the list, its lines, one process's command, ending one, what a
command prints, and when the Mac started."""

import os
import re
import signal
import subprocess

PS = "/bin/ps"
# What tells when the Mac started: sysctl prints "{ sec = 1796144224, usec = 935584 } Tue Dec ...".
BOOT_TIME = ["/usr/sbin/sysctl", "-n", "kern.boottime"]


def listing(run=subprocess.run):
    """Every process as "<pid> <command>", one per line."""
    return run([PS, "-axo", "pid=,command="], capture_output=True, text=True, timeout=15).stdout


def rows(ps_text):
    """The processes of a list: (pid, program, arguments)."""
    for line in ps_text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].isdigit():
            yield int(parts[0]), parts[1], parts[2:]


def boot_time(said):
    """When the Mac started, in seconds since the epoch, from what `BOOT_TIME` prints; 0.0
    when it cannot be told."""
    found = re.search(r"\bsec = (\d+)", said or "")
    return float(found.group(1)) if found else 0.0


def command_of(pid, run=subprocess.run):
    """The command of one process, empty once it ended; None when ps cannot tell."""
    try:
        return run([PS, "-o", "command=", "-p", str(pid)], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def output(words, run=subprocess.run, any_exit=False):
    """What a command prints; None when it cannot be run, or when it fails unless `any_exit`
    (for a command whose exit code is part of its answer)."""
    try:
        answer = run(list(words), capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return answer.stdout if answer.returncode == 0 or any_exit else None


def terminate(pid):
    os.kill(pid, signal.SIGTERM)
