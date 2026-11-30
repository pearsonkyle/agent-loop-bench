"""Per-attempt isolation: what a model does in one attempt must not reach the next one.

Agent harnesses hand the model a shell. Without a boundary the model writes wherever the benchmark
user can (``cd / && ...``), and whatever it leaves behind -- files, background processes -- is there
for every later attempt. One attempt left a script at ``/tests/check.py`` that ran itself twice;
a later attempt ran it from ``/`` and the machine ran out of memory.

A :class:`Sandbox` gives one workspace:

* its own mount namespace: the filesystem is read-only except the paths passed as ``rw`` and a
  private, empty ``/tmp``;
* credential stores in the home directory, and the paths in ``LOOPBENCH_HIDE``, replaced by empty ones;
* its own PID namespace: closing the sandbox kills every process started in it, whatever session,
  group or working directory it moved to;
* where the kernel exposes writable cgroups, a cap on processes and memory, so a fork bomb fails
  with "Resource temporarily unavailable" instead of taking the model server down.

It needs Linux, ``unshare``/``nsenter`` and root (or the capabilities). Where that is missing the
sandbox is a no-op and ``enabled`` is False, which the runner records per attempt.
"""
from __future__ import annotations

import contextlib
import functools
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

__all__ = ["CACHE_DIRS", "Sandbox", "available", "hidden_paths", "wrap_command"]

# Shared build caches that stay writable: content-addressed, and a cold Go cache costs a minute a build.
CACHE_DIRS = [Path.home() / ".cache" / "go-build"]

# $1 = state dir (never under /tmp), rest = "rw:<dir>" / "ro:<dir>" paths that stay visible and
# "hide:<path>" paths that are replaced by something empty.
_HOLDER = r"""
set -e
state="$1"; shift
mount --make-rprivate /
i=0
for spec in "$@"; do
  [ "${spec%%:*}" = hide ] && continue
  mkdir -p "$state/keep/$i"; mount --bind "${spec#*:}" "$state/keep/$i"; i=$((i+1))
done
mount --bind "$state/tmp" /tmp
i=0
for spec in "$@"; do
  [ "${spec%%:*}" = hide ] && continue
  p="${spec#*:}"; mkdir -p "$p"; mount --bind "$state/keep/$i" "$p"
  if [ "${spec%%:*}" = ro ]; then mount -o remount,bind,ro "$p"; fi
  i=$((i+1))
done
for spec in "$@"; do
  p="${spec#*:}"
  if [ "${spec%%:*}" = hide ]; then
    if [ -d "$p" ]; then mount -t tmpfs -o ro,size=4k,mode=555 tmpfs "$p"; else mount --bind /dev/null "$p"; fi
  fi
done
mount -o remount,bind,ro /
echo ready
exec sleep infinity
"""

# $1 = cgroup dirs (space separated), $2 = namespace init pid, $3 = working directory, rest = command.
_ENTER = ('for g in $1; do echo $$ > "$g/cgroup.procs" 2>/dev/null || true; done; '
          'exec nsenter -t "$2" -m -p --wd="$3" -- "${@:4}"')

# What a model must not be able to read: transcripts are saved, and often published.
_PRIVATE = (".ssh", ".aws", ".gnupg", ".config", ".claude", ".claude.json", ".ccr", ".boto", ".netrc", ".docker",
            ".kube", ".npmrc", ".pypirc", ".git-credentials", ".gitconfig", ".azure", ".bash_history")


def hidden_paths() -> list[Path]:
    """Credential stores in the home directory, plus whatever ``LOOPBENCH_HIDE`` lists (``:`` separated)."""
    extra = [Path(p) for p in os.environ.get("LOOPBENCH_HIDE", "").split(":") if p]
    return [p for p in [*(Path.home() / n for n in _PRIVATE), *extra] if p.exists()]


_STATE_BASE = "/var/tmp"  # the sandbox replaces /tmp, so its own files cannot live there
_lock = threading.Lock()
_active: list[Sandbox] = []


@functools.lru_cache(maxsize=1)
def available() -> bool:
    """True when this process can create the namespaces (Linux, the tools, enough privilege)."""
    if os.environ.get("LOOPBENCH_NO_SANDBOX") or not (shutil.which("unshare") and shutil.which("nsenter")):
        return False
    try:
        probe = subprocess.run(["unshare", "--mount", "--pid", "--fork", "--kill-child", "--mount-proc",
                                "mount", "--make-rprivate", "/"], capture_output=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0 and Path(_STATE_BASE).is_dir()


def cpu_shares() -> int:
    """CPU weight of an attempt's commands (cgroup ``cpu.shares``; an ordinary process weighs 1024).

    A program the model leaves running -- a compiled binary in an endless loop -- otherwise takes a
    core from a model server on the same CPU for the rest of the attempt, and the slowdown turns
    into timeouts that look like a model failure. With a low weight the commands get the whole
    CPU while the server waits for them and almost none of it while the server is generating.
    Raise ``LOOPBENCH_TOOL_CPU_SHARES`` when several attempts share a CPU-only machine."""
    try:
        return max(2, min(1024, int(os.environ.get("LOOPBENCH_TOOL_CPU_SHARES", "16"))))
    except ValueError:
        return 16


def _own_cgroup(controller: str) -> Path | None:
    """The cgroup-v1 directory this process is in for ``controller``, when it can take children."""
    try:
        lines = Path("/proc/self/cgroup").read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        _, names, path = line.split(":", 2)
        if controller in names.split(","):
            d = Path("/sys/fs/cgroup") / controller / path.lstrip("/")
            return d if d.is_dir() and os.access(d, os.W_OK) else None
    return None


def _make_cgroup(controller: str, knob: str, value: int, name: str) -> Path | None:
    parent = _own_cgroup(controller)
    if parent is None:
        return None
    d = parent / name
    try:
        d.mkdir()
        (d / knob).write_text(str(value))
    except OSError:
        with contextlib.suppress(OSError):
            d.rmdir()
        return None
    return d


class Sandbox:
    """Context manager isolating the commands run for one workspace; see the module docstring.

    ``rw`` directories stay writable (the workspace always is), ``keep`` directories stay readable
    even when they live under ``/tmp``. Use :func:`wrap_command` (or :meth:`wrap`) on each command.
    """

    def __init__(self, ws: Path, rw: list[Path] | None = None, keep: list[Path] | None = None,
                 pid_limit: int = 1024, mem_limit_mb: int = 4096) -> None:
        self.ws = Path(ws).resolve()
        self._rw = list(dict.fromkeys(Path(p).resolve() for p in [*(rw or []), self.ws]))
        self._keep = [Path(p).resolve() for p in keep or []]
        self._pid_limit, self._mem_limit_mb = pid_limit, mem_limit_mb
        self.enabled = False
        self.strays = 0  # processes still alive when the sandbox closed
        self._holder: subprocess.Popen | None = None
        self._init_pid: int | None = None
        self._state: str | None = None
        self._cgroups: list[Path] = []

    # -- lifecycle ---------------------------------------------------------------------------------
    def __enter__(self) -> Sandbox:
        if not available():
            return self
        self._state = tempfile.mkdtemp(prefix="lb-sbx-", dir=_STATE_BASE)
        tmp = Path(self._state, "tmp")
        tmp.mkdir()
        tmp.chmod(0o1777)
        specs = [f"rw:{p}" for p in sorted(self._rw) if p.is_dir()]
        specs += [f"ro:{p}" for p in sorted(self._keep) if p.is_dir()]
        specs += [f"hide:{p}" for p in hidden_paths() if not any(self.covers(p) or p in r.parents for r in self._rw)]
        self._holder = subprocess.Popen(
            ["unshare", "--mount", "--pid", "--fork", "--kill-child", "--mount-proc",
             "bash", "-c", _HOLDER, "holder", self._state, *specs],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        ready = self._holder.stdout.readline() if self._holder.stdout else b""
        self._init_pid = self._child_of(self._holder.pid) if ready.strip() == b"ready" else None
        if self._init_pid is None:
            err = self._holder.stderr.read().decode("utf-8", "replace")[-500:] if self._holder.poll() is not None else ""
            self._teardown()
            raise RuntimeError(f"sandbox did not start: {err or 'no namespace process'}")
        name = f"lb-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        for controller, knob, value in (("pids", "pids.max", self._pid_limit),
                                        ("memory", "memory.limit_in_bytes", self._mem_limit_mb * 2**20),
                                        ("cpu", "cpu.shares", cpu_shares())):
            cg = _make_cgroup(controller, knob, value, name)
            if cg is not None:
                self._cgroups.append(cg)
        self.enabled = True
        with _lock:
            _active.append(self)
        return self

    def __exit__(self, *exc: object) -> None:
        with _lock:
            if self in _active:
                _active.remove(self)
        if self.enabled:
            self.strays = self._count_processes()
        self.enabled = False
        self._teardown()

    @staticmethod
    def _child_of(pid: int) -> int | None:
        for _ in range(50):
            with contextlib.suppress(OSError, ValueError):
                kids = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
                if kids:
                    return int(kids[0])
            time.sleep(0.05)
        return None

    def _count_processes(self) -> int:
        """Processes in the namespace besides its init: what the attempt left running."""
        try:
            out = subprocess.run(["nsenter", "-t", str(self._init_pid), "-m", "-p", "--", "ls", "/proc"],
                                 capture_output=True, text=True, timeout=20, check=False).stdout
        except (OSError, subprocess.TimeoutExpired):
            return -1
        return max(0, sum(1 for name in out.split() if name.isdigit()) - 2)  # minus init and ls itself

    def _teardown(self) -> None:
        if self._holder is not None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self._holder.pid, signal.SIGKILL)  # init dies with it, and the kernel kills the rest
            with contextlib.suppress(Exception):
                self._holder.communicate(timeout=30)
            self._holder = None
        for cg in self._cgroups:
            for _ in range(50):  # the directory can only go once its last process is reaped
                try:
                    cg.rmdir()
                    break
                except OSError:
                    time.sleep(0.1)
        self._cgroups = []
        if self._state:
            shutil.rmtree(self._state, ignore_errors=True)
            self._state = None

    # -- use ---------------------------------------------------------------------------------------
    def covers(self, path: Path) -> bool:
        p = Path(path).resolve()
        return any(p == root or root in p.parents for root in self._rw)

    def wrap(self, cmd: list[str], cwd: Path | str) -> list[str]:
        """``cmd`` rewritten to run inside the sandbox with working directory ``cwd``."""
        if not self.enabled:
            return list(cmd)
        return ["bash", "-c", _ENTER, "enter", " ".join(map(str, self._cgroups)), str(self._init_pid),
                str(Path(cwd).resolve()), *cmd]


def wrap_command(cmd: list[str], cwd: Path | str) -> list[str]:
    """Route ``cmd`` through the open sandbox that covers ``cwd``; unchanged when there is none."""
    with _lock:
        box = next((b for b in _active if b.covers(Path(cwd))), None)
    return box.wrap(cmd, cwd) if box is not None else list(cmd)
