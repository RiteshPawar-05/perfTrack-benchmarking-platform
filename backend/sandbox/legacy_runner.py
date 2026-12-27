"""Container-side runner for explicit benchmark.py / benchmark scripts."""

import importlib.util
import json
import os
import runpy
import sys
import threading
import time
from pathlib import Path

import psutil

WORKSPACE = Path("/workspace")
SAMPLE_INTERVAL_SECONDS = 0.01
BYTES_PER_MB = 1024 * 1024


class ProcessSampler(threading.Thread):
    """Samples CPU time and RSS for the current process and any children."""

    def __init__(self, root: psutil.Process):
        super().__init__(daemon=True)
        self.root = root
        self.halt = threading.Event()
        self.peak_rss = 0
        self.cpu_seconds = 0.0
        self._last = {}

    def run(self):
        while not self.halt.is_set():
            try:
                procs = [self.root] + self.root.children(recursive=True)
            except psutil.Error:
                procs = [self.root]

            rss = 0
            for proc in procs:
                try:
                    times = proc.cpu_times()
                    cpu = times.user + times.system
                    rss += proc.memory_info().rss
                except psutil.Error:
                    continue
                prev = self._last.get(proc.pid, 0.0)
                if cpu > prev:
                    self.cpu_seconds += cpu - prev
                self._last[proc.pid] = cpu

            self.peak_rss = max(self.peak_rss, rss)
            time.sleep(SAMPLE_INTERVAL_SECONDS)

    def finish(self):
        self.halt.set()
        self.join(timeout=2)


def _find_benchmark_script() -> Path | None:
    if len(sys.argv) > 1:
        candidate = Path(sys.argv[1])
        if candidate.is_file():
            return candidate

    for path in (
        WORKSPACE / "benchmark.py",
        WORKSPACE / "benchmark" / "benchmark.py",
        WORKSPACE / "benchmarks" / "benchmark.py",
    ):
        if path.is_file():
            return path

    # Also support a single wrapped directory containing benchmark.py
    for child in WORKSPACE.iterdir():
        if child.is_dir() and not child.name.startswith(".") and child.name != "__MACOSX":
            for rel in ("benchmark.py", "benchmark/benchmark.py", "benchmarks/benchmark.py"):
                p = child / rel
                if p.is_file():
                    return p

    return None


def main():
    script = _find_benchmark_script()
    if not script:
        print(json.dumps({"success": False, "error": "benchmark.py not found in workspace"}))
        sys.exit(1)

    # Ensure project root, script folder, and .deps are importable
    search_dirs = [str(script.parent), str(WORKSPACE)]
    for base in (WORKSPACE, script.parent, script.parent.parent):
        deps = base / ".deps"
        if deps.is_dir():
            search_dirs.append(str(deps))
    for entry in reversed(search_dirs):
        if entry not in sys.path:
            sys.path.insert(0, entry)

    ps = psutil.Process(os.getpid())
    sampler = ProcessSampler(ps)
    sampler.start()

    try:
        spec = importlib.util.spec_from_file_location("perftrack_user_benchmark", script)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Could not load benchmark script: {script.name}")

        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        run_fn = getattr(module, "run", None)

        started = time.perf_counter()
        if callable(run_fn):
            run_fn()
        else:
            runpy.run_path(str(script), run_name="__main__")
        elapsed = time.perf_counter() - started

    except Exception as error:
        sampler.finish()
        print(json.dumps({"success": False, "error": str(error)}))
        sys.exit(1)

    sampler.finish()
    wall = max(elapsed, 1e-6)
    peak_rss = max(sampler.peak_rss, ps.memory_info().rss)
    cpu_percent = round((sampler.cpu_seconds / wall) * 100, 2) if sampler.cpu_seconds > 0 else 0.0

    print(json.dumps({
        "success": True,
        "execution_time_seconds": elapsed,
        "cpu_percent": cpu_percent,
        "memory_mb": round(peak_rss / BYTES_PER_MB, 2),
        "details": {
            "detected": f"Custom benchmark ({script.name})",
            "language": "python",
            "mode": "custom",
        },
    }))


if __name__ == "__main__":
    main()
