"""Starting a game, and ending it: the game and everything it started, nothing else."""
import os
import signal
import subprocess
import time
from pathlib import Path

from . import STOP_GRACE_S
from . import platform as _platform


class GameProcess:
    """A game started by this launcher. Its output goes to `log`."""

    def __init__(self, proc, log):
        self.proc = proc
        self.log = Path(log)
        self.job = _put_in_job(proc)  # Windows only; None elsewhere

    @property
    def pid(self):
        return self.proc.pid

    def running(self):
        return self.proc.poll() is None

    def exit_code(self):
        return self.proc.poll()

    def stop(self, grace=STOP_GRACE_S):
        """Ask the game to end, wait `grace` seconds, then make it. On Windows the whole job ends
        at once, whatever sessions its children made. Elsewhere the process group is signalled,
        and so is any child that left the group (a sidecar started in a session of its own);
        children are found by parentage, so one another launcher session started stays alive."""
        if self.job:
            _end_job(self.job)
            self.proc.wait()
            return
        if os.name == "nt":  # no job object could be made: end the tree by command
            subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True)
            self.proc.wait()
            return
        if self.proc.poll() is None:
            left = _descendants(self.proc.pid)
            _signal_group(self.proc.pid, signal.SIGTERM)
            _signal(left, signal.SIGTERM)
            try:
                self.proc.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                pass
            _signal_group(self.proc.pid, signal.SIGKILL)
            _signal(left, signal.SIGKILL)
            self.proc.wait()
        time.sleep(0.3)  # the ones that die with the game


def resolve(cmd, cwd):
    """`cmd` with its program found in the game's folder when it is named without a path
    (`run.sh`, `grid`): the OS would look for those on PATH, not in the folder."""
    name = _platform.exe(cmd[0]) if _platform.WINDOWS and not os.path.splitext(cmd[0])[1] else cmd[0]
    if not os.path.dirname(cmd[0]) and (Path(cwd) / name).is_file():
        return [os.path.join(str(cwd), name)] + list(cmd[1:])
    return list(cmd)


def launch(cmd, cwd, log_path, env=None):
    """Run `cmd` in `cwd` with its output going to `log_path`, started afresh each time."""
    cmd = resolve(cmd, cwd)
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "wb") as log:
        options = dict(cwd=str(cwd), stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        if env is not None:
            options["env"] = env
        if os.name == "nt":
            options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            options["start_new_session"] = True
        return GameProcess(subprocess.Popen(cmd, **options), log_path)


def _run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def process_tree():
    """{parent pid: [child pids]} of the whole machine, as far as `ps` tells."""
    tree = {}
    for line in _run(["ps", "-A", "-o", "pid=,ppid="]).splitlines():
        pid, ppid = line.split()
        tree.setdefault(int(ppid), []).append(int(pid))
    return tree


def _descendants(pid):
    tree, found, frontier = process_tree(), set(), [pid]
    while frontier:
        for child in tree.get(frontier.pop(), ()):
            if child not in found:
                found.add(child)
                frontier.append(child)
    return sorted(found)


def _signal(pids, sig):
    for pid in pids:
        try:
            os.kill(pid, sig)
        except (ProcessLookupError, PermissionError):
            pass


def _signal_group(pid, sig):
    try:
        os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


# -- Windows: a job object that ends every process in it when the launcher stops the game --------
def _put_in_job(proc):
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [("process_time", ctypes.c_longlong), ("job_time", ctypes.c_longlong),
                    ("flags", wintypes.DWORD), ("min_ws", ctypes.c_size_t), ("max_ws", ctypes.c_size_t),
                    ("active", wintypes.DWORD), ("affinity", ctypes.c_size_t),
                    ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD)]

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in (
            "reads", "writes", "others", "read_bytes", "write_bytes", "other_bytes")]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("basic", BasicLimits), ("io", IoCounters), ("process_mem", ctypes.c_size_t),
                    ("job_mem", ctypes.c_size_t), ("peak_process", ctypes.c_size_t),
                    ("peak_job", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    limits = ExtendedLimits()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: no orphan outlives the launcher
    job = kernel.CreateJobObjectW(None, None)
    if job and kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
        kernel.AssignProcessToJobObject(job, wintypes.HANDLE(int(proc._handle)))
        _jobs.append(job)  # never closed while the launcher runs: closing would end the game
        return job
    return None


def _end_job(job):
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.TerminateJobObject(job, 1)


_jobs = []  # the jobs of the games running now; the OS closes them when the launcher exits
