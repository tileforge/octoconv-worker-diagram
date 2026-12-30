"""Run one isolated diagram parser per attempt. No protocol values cross this boundary."""

import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MAX_INPUT = 256 << 10
MAX_RESULT = 16 << 20
MODULE = Path(__file__).with_name("parse.py")


class ConversionError(Exception):
    def __init__(self, reason="convert"):
        self.reason = reason
        super().__init__(reason)


def read_result(path, limit):
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
    ) as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ConversionError()
        data = stream.read(limit + 1)
        if not data or len(data) > limit:
            raise ConversionError()
        return data


def memory_pressure(root=Path("/sys/fs/cgroup")):
    """Keep headroom for the session client in a limited private cgroup v2."""
    try:
        if (root / "cgroup.type").read_text().strip() != "domain":
            return False
        limit = int((root / "memory.max").read_text().strip())
        stats = dict(
            line.split() for line in (root / "memory.stat").read_text().splitlines()
        )
        # File cache is reclaimable. Shared memory includes the scratch tmpfs.
        used = int(stats["anon"]) + int(stats["shmem"])
        return used >= limit - min(512 << 20, limit // 8)
    except (OSError, ValueError, KeyError):
        return False


def run_child(directory, limit, deadline, cancelled):
    env = {
        "HOME": str(directory),
        "TMPDIR": str(directory),
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "RAYON_NUM_THREADS": "1",
        "PLANTUML_SECURITY_PROFILE": "SANDBOX",
        "PLANTUML_LIMIT_SIZE": "4096",
        "XDG_CACHE_HOME": str(directory),
    }
    with subprocess.Popen(
        [sys.executable, "-I", "-B", str(MODULE), str(limit)],
        cwd=directory,
        env=env,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as proc:
        try:
            while True:
                if memory_pressure():
                    raise ConversionError("memory limit")
                if cancelled() or time.time() >= deadline:
                    raise ConversionError("timeout")
                try:
                    status = proc.wait(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            # Stop the entire per-attempt process group on cancellation.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if status == 72:
            raise ConversionError("engine sandbox could not be established")
        if status == 73:
            raise ConversionError("diagram exceeds rendering limits")
        if status == 74:
            raise ConversionError("unsupported diagram content")
        if status != 0:
            raise ConversionError("diagram render failed")


def valid_options(source, target, opts):
    if not isinstance(opts, dict) or set(opts) - {"background", "scale"}:
        return False
    if opts.get("background", "white") not in ("white", "transparent"):
        return False
    return not (
        "scale" in opts
        and (
            target != "png"
            or type(opts["scale"]) is not int
            or opts["scale"] not in (1, 2, 3)
        )
    )


def render_diagram(data, source, target, opts, limit, deadline, cancelled):
    if (
        source not in ("mmd", "puml", "dot")
        or target not in ("svg", "png")
        or not 0 < len(data) <= MAX_INPUT
        or not valid_options(source, target, opts)
        or limit <= 0
    ):
        raise ConversionError("invalid diagram request")
    if cancelled() or deadline <= time.time():
        raise ConversionError("timeout")
    limit = min(MAX_RESULT, limit)
    with tempfile.TemporaryDirectory(prefix="diagram-") as workspace:
        root = Path(workspace)
        (root / "source").write_bytes(data)
        (root / "options").write_text(json.dumps([source, target, opts]))
        run_child(root, limit, min(deadline, time.time() + 60), cancelled)
        return read_result(root / "result", limit)
