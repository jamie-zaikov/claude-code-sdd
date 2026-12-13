"""sdd_host.py — host facts for test runs: cores, available memory, a one-run-per-host lock.

Used by `sdd-test-run.py`. Standard library only; works on macOS, Linux (and WSL) and Windows.

- `logical_cores()`      the cores this process may use (CPU affinity on Linux).
- `available_memory_mb()` memory a new process can take without paging, in MiB, or None when the
                          platform gives no figure. Linux: `MemAvailable`, capped by a cgroup v2
                          limit. macOS: the kernel's free percentage of `hw.memsize` (else free +
                          inactive + speculative pages from `vm_stat`). Windows:
                          `GlobalMemoryStatusEx.ullAvailPhys`.
- `plan_workers(...)`    the worker count that fits the host: never above the cores, never above
                          what the free memory holds after the reserve, never below 1.
- `HostLock`             one test run per host at a time. Two runs on one host (a wave, an overlap
                          executor, a second session) each take the full worker count and together
                          exhaust memory; the lock serializes them. It is an operating-system lock
                          on an open file (`fcntl.flock`, `msvcrt.locking`): the system releases it
                          when the holder dies, so a crash never leaves a stale lock and two
                          waiters can never both take it.

Limits: WSL and Windows on one machine use two temp folders, so two lock files; set `SDD_TEST_LOCK`
to one path on both sides to share it. On Windows a killed runner does not stop its test process
tree (POSIX passes the lock to the child and gives it its own session). Targeted runs outside
`sdd-test-run.py` (an executor's single-module run) take no lock.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MIB = 1024 * 1024


def logical_cores() -> int:
    forced = os.environ.get("SDD_CORES")  # a fixed figure for tests and for a manual cap
    if forced:
        return max(1, int(forced))
    if hasattr(os, "sched_getaffinity"):
        try:
            return max(1, len(os.sched_getaffinity(0)))
        except OSError:
            pass
    return max(1, os.cpu_count() or 1)


def _linux_available() -> int | None:
    try:
        text = Path("/proc/meminfo").read_text()
    except OSError:
        return None
    found = re.search(r"^MemAvailable:\s+(\d+) kB", text, re.M)
    if not found:
        return None
    avail = int(found.group(1)) // 1024
    try:  # a container or a WSL/cgroup limit can be lower than the host figure
        limit = Path("/sys/fs/cgroup/memory.max").read_text().strip()
        current = Path("/sys/fs/cgroup/memory.current").read_text().strip()
        if limit != "max":
            avail = min(avail, max(0, (int(limit) - int(current)) // MIB))
    except (OSError, ValueError):
        pass
    return avail


def _darwin_available() -> int | None:
    # The kernel's free percentage (what `memory_pressure` and Activity Monitor show) counts
    # compressible and file-backed memory that the page counts below leave out.
    try:
        out = subprocess.run(["sysctl", "-n", "hw.memsize", "kern.memorystatus_level"],
                             capture_output=True, text=True, check=True).stdout.split()
        total, level = int(out[0]), int(out[1])
        if 0 < level <= 100:
            return total * level // 100 // MIB
    except (OSError, subprocess.CalledProcessError, ValueError, IndexError):
        pass
    try:
        out = subprocess.run(["vm_stat"], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    size = re.search(r"page size of (\d+) bytes", out)
    page = int(size.group(1)) if size else 4096
    pages = 0
    for key in ("Pages free", "Pages inactive", "Pages speculative"):
        found = re.search(rf"^{key}:\s+(\d+)", out, re.M)
        pages += int(found.group(1)) if found else 0
    return pages * page // MIB


def _windows_available() -> int | None:
    import ctypes

    class MemoryStatusEx(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    status = MemoryStatusEx()
    status.dwLength = ctypes.sizeof(MemoryStatusEx)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
        return None
    # The commit limit (RAM + page file) can run out before physical memory does: a host with a
    # small page file fails an allocation ("paging file is too small") with free RAM left.
    return int(min(status.ullAvailPhys, status.ullAvailPageFile)) // MIB


def available_memory_mb() -> int | None:
    forced = os.environ.get("SDD_AVAILABLE_MB")  # a fixed figure for tests and for a manual cap
    if forced:
        return int(forced)
    if sys.platform.startswith("linux"):
        return _linux_available()
    if sys.platform == "darwin":
        return _darwin_available()
    if sys.platform == "win32":
        return _windows_available()
    return None


def plan_workers(cores: int, available_mb: int | None, per_worker_mb: int, reserve_mb: int,
                 max_workers: int | None = None) -> int:
    """Workers that fit the host. An unknown memory figure plans by cores alone."""
    workers = cores
    if available_mb is not None:
        workers = min(workers, (available_mb - reserve_mb) // max(1, per_worker_mb))
    if max_workers:
        workers = min(workers, max_workers)
    return max(1, workers)


class LockTimeout(Exception):
    pass


def _try_lock(fd: int) -> bool:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


class HostLock:
    """An exclusive OS lock on one file; `path` defaults to one file per user in the temp folder.

    `fd` stays open while the lock is held; pass it to a child process (`pass_fds`) so the lock
    lives as long as the child does, even when this process is killed first (POSIX).
    """

    def __init__(self, path: Path | None = None, wait_seconds: float = 540, poll: float = 2.0):
        self.path = Path(os.environ.get("SDD_TEST_LOCK") or
                         path or Path(tempfile.gettempdir()) / "sdd-test-run.lock")
        self.wait_seconds = wait_seconds
        self.poll = poll
        self.waited = 0.0
        self.fd = -1

    def holder(self) -> str:
        try:
            return self.path.read_text(encoding="utf-8", errors="replace")[1:].strip() or "unknown"
        except OSError:
            return "unknown"

    def __enter__(self) -> "HostLock":
        start = time.monotonic()
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        while not _try_lock(self.fd):
            if time.monotonic() - start >= self.wait_seconds:
                os.close(self.fd)
                self.fd = -1
                raise LockTimeout(f"another test run holds {self.path} ({self.holder()})")
            time.sleep(self.poll)
        self.waited = time.monotonic() - start
        # Byte 0 is the locked byte on Windows; the holder note follows it (for messages only).
        try:
            os.ftruncate(self.fd, 1)
            os.lseek(self.fd, 1, os.SEEK_SET)
            os.write(self.fd, json.dumps({"pid": os.getpid(), "since": time.time()}).encode())
        except OSError:
            pass  # the note is for messages only; the lock itself is held
        return self

    def __exit__(self, *exc) -> None:
        if self.fd >= 0:
            os.close(self.fd)  # closing the descriptor releases the lock
            self.fd = -1
