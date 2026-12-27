"""perfTrack sandbox runner.

Usage inside the container:
    python /opt/runner.py install   # network ON: install/build dependencies
    python /opt/runner.py run       # network OFF: run the detected workload

Automatically detects and benchmarks any uploaded project ZIP, whether or not
it contains a benchmark folder or benchmark.py.
"""

import ast
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import psutil

WORKSPACE = Path("/workspace")
ROOT = WORKSPACE  # set in main(); the project folder inside the workspace

PORT = 8000
SAMPLE_INTERVAL_SECONDS = 0.02
BYTES_PER_MB = 1024 * 1024

HTTP_REQUESTS = 25
HTTP_WARMUP_REQUESTS = 2
STARTUP_TIMEOUT_SECONDS = 45
RUN_TIMEOUT_SECONDS = 120
INSTALL_DEADLINE_SECONDS = 540

IGNORED_DIRS = {
    "node_modules", ".git", ".venv", "venv", "__pycache__",
    ".deps", ".gradle", ".m2", ".pytest_cache", "__MACOSX",
}
PREFERRED_SUBDIRS = (
    "backend", "server", "api", "api-gateway", "app", "apps",
    "services", "src", "core", "service", "packages",
    "frontend", "web", "client",
)
WINDOWS_ONLY_PACKAGES = (
    "pywin32", "pypiwin32", "pywinpty", "wmi", "win10toast", "winshell", "comtypes",
)

IMPORT_TO_PYPI = {
    "bs4": "beautifulsoup4",
    "cv2": "opencv-python-headless",
    "dotenv": "python-dotenv",
    "fitz": "PyMuPDF",
    "git": "GitPython",
    "jose": "python-jose",
    "jwt": "PyJWT",
    "magic": "python-magic",
    "multipart": "python-multipart",
    "MySQLdb": "mysqlclient",
    "PIL": "Pillow",
    "psycopg2": "psycopg2-binary",
    "pydantic_settings": "pydantic-settings",
    "serial": "pyserial",
    "sklearn": "scikit-learn",
    "yaml": "PyYAML",
}

EXTERNAL_SERVICE_ERROR_PATTERNS = (
    "can't connect to mysql",
    "operationalerror",
    "connection refused",
    "connectionrefusederror",
    "could not connect to server",
    "econnrefused",
    "name or service not known",
    "temporary failure in name resolution",
    "nodename nor servname provided",
    "no route to host",
    "network is unreachable",
    "server selection timeout",
)


class RunError(Exception):
    pass


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def emit(payload, code=0):
    print(json.dumps(payload))
    sys.stdout.flush()
    sys.exit(code)


def fail(message, **extra):
    emit({"success": False, "error": message, **extra}, 1)


def tail(text, limit=1500):
    return (text or "").strip()[-limit:]


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def find_root() -> Path:
    """Unwrap up to 3 levels of single top-level wrapper folders."""
    current = WORKSPACE
    for _ in range(3):
        entries = [
            p for p in current.iterdir()
            if not p.name.startswith(".") and p.name != "__MACOSX"
        ]
        if len(entries) == 1 and entries[0].is_dir():
            current = entries[0]
        else:
            break
    return current


def deps_dir(proj_dir: Path | None = None) -> Path:
    return (proj_dir or ROOT) / ".deps"


def base_env(proj_dir: Path | None = None):
    project_root = proj_dir or ROOT
    tmp_root = tempfile.gettempdir()
    home = os.path.join(tmp_root, "perftrack-home")
    os.makedirs(home, exist_ok=True)
    env = dict(os.environ)
    sep = os.pathsep
    py_paths = [str(deps_dir(project_root))]
    if project_root != ROOT:
        py_paths.append(str(deps_dir(ROOT)))
    for extra_path in (project_root, project_root.parent, ROOT, ROOT / "src"):
        s = str(extra_path)
        if s not in py_paths:
            py_paths.append(s)

    path_entries = [
        str(deps_dir(project_root) / "bin"),
        str(project_root / "node_modules" / ".bin"),
    ]
    if project_root != ROOT:
        path_entries.extend([
            str(deps_dir(ROOT) / "bin"),
            str(ROOT / "node_modules" / ".bin"),
        ])
    path_entries.append(env.get("PATH", ""))

    env.update({
        "HOME": home,
        "CI": "1",
        "PORT": str(PORT),
        "HOST": "0.0.0.0",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": sep.join(py_paths),
        "PATH": sep.join(path_entries),
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "NODE_OPTIONS": "--max-old-space-size=1536",
        "npm_config_cache": os.path.join(tmp_root, "npm-cache"),
        "npm_config_update_notifier": "false",
        "GRADLE_USER_HOME": str(project_root / ".gradle"),
    })
    return env


def iter_project_files(base: Path, max_depth: int = 4):
    """Yield files under `base` skipping dependency/VCS/cache directories."""
    base_parts = len(base.parts)
    for current_root, dirs, files in os.walk(base):
        current = Path(current_root)
        depth = len(current.parts) - base_parts
        dirs[:] = sorted(
            d for d in dirs
            if d not in IGNORED_DIRS and not d.startswith(".")
        ) if depth < max_depth else []
        for filename in sorted(files):
            if not filename.startswith("."):
                yield current / filename


# --------------------------------------------------------------------------
# Project detection (works with OR without a benchmark folder)
# --------------------------------------------------------------------------

def _find_benchmark_script() -> Path | None:
    """Locate an explicit benchmark script if the developer included one."""
    candidates = [
        WORKSPACE / "benchmark.py",
        ROOT / "benchmark.py",
        ROOT / "benchmark" / "benchmark.py",
        ROOT / "benchmarks" / "benchmark.py",
    ]
    for path in candidates:
        if path.is_file():
            return path

    for folder_name in ("benchmark", "benchmarks"):
        folder = ROOT / folder_name
        if not folder.is_dir():
            continue
        for entry_name in ("run.py", "main.py"):
            entry = folder / entry_name
            if entry.is_file():
                return entry
        py_files = sorted(folder.glob("*.py"))
        non_test = [p for p in py_files if not p.name.startswith("test_")]
        if non_test:
            return non_test[0]

    return None


def detect_node(proj_dir: Path):
    pkg_path = proj_dir / "package.json"
    if pkg_path.is_file():
        try:
            pkg = json.loads(read_text(pkg_path))
        except json.JSONDecodeError:
            return {"error": "package.json is not valid JSON"}
    else:
        pkg = {}

    scripts = pkg.get("scripts") or {}
    main_file = pkg.get("main")
    if not main_file or not (proj_dir / main_file).is_file():
        main_file = None
        for candidate in (
            "index.js", "server.js", "app.js", "main.js",
            "src/index.js", "src/server.js", "src/app.js",
        ):
            if (proj_dir / candidate).is_file():
                main_file = candidate
                break

    base = {
        "language": "node",
        "proj_dir": proj_dir,
        "scripts": scripts,
        "has_package_json": pkg_path.is_file(),
    }

    for bench_script in ("benchmark", "bench"):
        if scripts.get(bench_script):
            return {
                **base,
                "mode": "auto",
                "command": ["npm", "run", bench_script],
                "description": f"Node.js {bench_script} script",
            }

    if scripts.get("start"):
        return {
            **base,
            "mode": "auto",
            "command": ["npm", "start"],
            "description": "Node.js start script",
        }

    test_script = scripts.get("test") or ""
    if test_script and "no test specified" not in test_script:
        return {
            **base,
            "mode": "command",
            "command": ["npm", "test"],
            "description": "Node.js test suite",
        }

    if main_file and (proj_dir / main_file).is_file():
        return {
            **base,
            "mode": "auto",
            "command": ["node", main_file],
            "description": f"Node.js script ({main_file})",
        }

    if scripts.get("build"):
        return {
            **base,
            "mode": "command",
            "command": ["npm", "run", "build"],
            "skip_install_build": True,
            "description": "Node.js build workload",
        }

    if scripts.get("dev"):
        return {
            **base,
            "mode": "auto",
            "command": ["npm", "run", "dev"],
            "description": "Node.js dev script",
        }

    js_files = [
        p for p in iter_project_files(proj_dir)
        if p.suffix in {".js", ".mjs", ".cjs"}
    ]
    if js_files:
        rel = str(js_files[0].relative_to(proj_dir))
        return {
            **base,
            "mode": "auto",
            "command": ["node", rel],
            "description": f"Node.js script ({rel})",
        }

    # If ROOT only has a bare dependency package.json (no scripts/JS files),
    # let detect_project look inside subprojects like backend/ or frontend/.
    if proj_dir == ROOT and not scripts and not main_file:
        return {"error": "Root package.json has no runnable scripts or JS entrypoints"}

    return {
        **base,
        "mode": "command",
        "command": ["node", "-e", "const pkg = require('./package.json'); console.log(pkg.name || 'ok');"],
        "description": "Node.js package verification",
    }


def detect_python(proj_dir: Path):
    base = {"language": "python", "proj_dir": proj_dir}
    web_pattern = re.compile(
        r"^(\w+)\s*(?::[^=\n]+)?=\s*(FastAPI|Flask|Starlette)\(", re.M
    )
    factory_pattern = re.compile(
        r"^def\s+(create_app)\s*\(.*?\).*?(FastAPI|Flask)\(", re.M | re.S
    )

    candidate_web_files = [
        proj_dir / rel for rel in (
            "main.py", "app.py", "server.py", "api.py", "wsgi.py", "asgi.py",
            "app/main.py", "src/main.py", "src/app.py", "backend/main.py",
        )
    ]
    # Also scan shallow .py files in major multi-module Python layouts
    for p in iter_project_files(proj_dir, max_depth=3):
        if p.suffix == ".py" and p not in candidate_web_files:
            candidate_web_files.append(p)

    for path in candidate_web_files:
        if not path.is_file():
            continue
        text = read_text(path)
        rel = str(path.relative_to(proj_dir)).replace("\\", "/")
        module = rel[:-3].replace("/", ".")

        match = web_pattern.search(text)
        if match:
            var, framework = match.group(1), match.group(2)
            if framework in {"FastAPI", "Starlette"}:
                command = [
                    "python", "-m", "uvicorn", f"{module}:{var}",
                    "--host", "0.0.0.0", "--port", str(PORT),
                ]
                needs = ["uvicorn", framework.lower()]
            else:
                command = [
                    "python", "-m", "flask", "--app", f"{module}:{var}",
                    "run", "--host", "0.0.0.0", "--port", str(PORT),
                ]
                needs = ["flask"]
            return {
                **base,
                "mode": "web",
                "command": command,
                "needs": needs,
                "description": f"{framework} app ({rel})",
            }

        fmatch = factory_pattern.search(text)
        if fmatch:
            fn_name, framework = fmatch.group(1), fmatch.group(2)
            if framework == "FastAPI":
                command = [
                    "python", "-m", "uvicorn", f"{module}:{fn_name}", "--factory",
                    "--host", "0.0.0.0", "--port", str(PORT),
                ]
                needs = ["uvicorn", "fastapi"]
            else:
                command = [
                    "python", "-m", "flask", "--app", f"{module}:{fn_name}",
                    "run", "--host", "0.0.0.0", "--port", str(PORT),
                ]
                needs = ["flask"]
            return {
                **base,
                "mode": "web",
                "command": command,
                "needs": needs,
                "description": f"{framework} factory app ({rel})",
            }

    all_py = [p for p in iter_project_files(proj_dir) if p.suffix == ".py"]
    test_files = [
        p for p in all_py
        if p.name.startswith("test_") or p.name.endswith("_test.py") or p.name == "tests.py"
    ]
    if test_files and not (proj_dir / "manage.py").is_file():
        return {
            **base,
            "mode": "command",
            "command": ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"],
            "needs": ["pytest"],
            "description": "pytest suite",
        }

    if (proj_dir / "manage.py").is_file():
        if test_files:
            return {
                **base,
                "mode": "command",
                "command": ["python", "manage.py", "test"],
                "needs": ["django"],
                "description": "Django test suite",
            }
        return {
            **base,
            "mode": "web",
            "command": ["python", "manage.py", "runserver", f"0.0.0.0:{PORT}", "--noreload"],
            "needs": ["django"],
            "description": "Django web app (manage.py)",
        }

    for entry in (
        "main.py", "app.py", "server.py", "api.py", "run.py", "cli.py",
        "index.py", "manage.py", "src/main.py", "src/app.py", "app/main.py",
    ):
        if (proj_dir / entry).is_file():
            return {
                **base,
                "mode": "auto",
                "command": ["python", entry],
                "needs": [],
                "description": f"Python script ({entry})",
            }

    for py_file in all_py:
        if '__name__' in read_text(py_file) and '__main__' in read_text(py_file):
            rel = str(py_file.relative_to(proj_dir))
            return {
                **base,
                "mode": "auto",
                "command": ["python", rel],
                "needs": [],
                "description": f"Python entrypoint ({rel})",
            }

    if all_py:
        # Pure Python library/module ZIP with no entrypoint or tests:
        # compile all modules and import top-level/package modules deterministically.
        inline = (
            "import compileall, importlib, importlib.util, pathlib, sys; "
            "root = pathlib.Path('.').resolve(); "
            "sys.path.insert(0, str(root)); "
            "ok = compileall.compile_dir(str(root), quiet=1, force=True); "
            "assert ok, 'Compilation failed'; "
            "files = sorted(p for p in root.rglob('*.py') "
            "if not any(part.startswith('.') or part in {'node_modules','__pycache__'} for part in p.parts)); "
            "\nfor i, f in enumerate(files[:20]):\n"
            "  rel = f.relative_to(root)\n"
            "  if len(rel.parts) > 1 and (f.parent / '__init__.py').is_file():\n"
            "    if f.name != '__init__.py': importlib.import_module('.'.join(rel.with_suffix('').parts))\n"
            "  else:\n"
            "    sp = importlib.util.spec_from_file_location(f'm_{i}', f)\n"
            "    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)"
        )
        return {
            **base,
            "mode": "command",
            "command": ["python", "-c", inline],
            "needs": [],
            "description": f"Python module suite ({len(all_py)} file(s))",
        }

    return {
        **base,
        "mode": "command",
        "command": ["python", "-c", "print('Python project ready')"],
        "needs": [],
        "description": "Python project check",
    }


def detect_java(proj_dir: Path):
    if (proj_dir / "pom.xml").is_file():
        return {
            "language": "java",
            "proj_dir": proj_dir,
            "build": "maven",
            "mode": "command",
            "command": [
                "mvn", "-B", "-o", "-q",
                f"-Dmaven.repo.local={proj_dir / '.m2'}", "test",
            ],
            "description": "Maven test suite",
        }

    if (proj_dir / "build.gradle").is_file() or (proj_dir / "build.gradle.kts").is_file():
        if (proj_dir / "gradlew").is_file():
            return {
                "language": "java",
                "proj_dir": proj_dir,
                "build": "gradle",
                "mode": "command",
                "command": [
                    "sh", "./gradlew", "--offline", "--no-daemon", "-q",
                    "cleanTest", "test",
                ],
                "description": "Gradle test suite",
            }
        return {
            "language": "java",
            "proj_dir": proj_dir,
            "build": "gradle-cli",
            "mode": "command",
            "command": ["gradle", "--offline", "--no-daemon", "-q", "test"],
            "description": "Gradle test suite",
        }

    java_files = [p for p in iter_project_files(proj_dir) if p.suffix == ".java"]
    if java_files:
        main_class = None
        for jf in java_files:
            text = read_text(jf)
            if "public static void main" in text:
                pkg_match = re.search(r"^\s*package\s+([\w.]+)\s*;", text, re.M)
                cls_name = jf.stem
                main_class = f"{pkg_match.group(1)}.{cls_name}" if pkg_match else cls_name
                break
        if main_class:
            return {
                "language": "java",
                "proj_dir": proj_dir,
                "build": "javac",
                "mode": "command",
                "command": ["java", "-cp", str(proj_dir / ".classes"), main_class],
                "description": f"Java main ({main_class})",
            }
        sources = [str(f.relative_to(proj_dir)) for f in java_files]
        return {
            "language": "java",
            "proj_dir": proj_dir,
            "build": "javac-only",
            "mode": "command",
            "command": ["javac", "-d", "/tmp/javac-out", *sources],
            "description": f"Java compilation ({len(sources)} file(s))",
        }

    return {"error": "Java project could not be identified"}


def _detect_in_dir(proj_dir: Path):
    """Attempt language/framework detection inside a single directory."""
    if (proj_dir / "package.json").is_file():
        return detect_node(proj_dir)
    if (proj_dir / "pom.xml").is_file() or any(
        (proj_dir / n).is_file() for n in ("build.gradle", "build.gradle.kts")
    ):
        return detect_java(proj_dir)
    if any(
        (proj_dir / n).is_file() for n in ("requirements.txt", "pyproject.toml", "setup.py")
    ) or any(proj_dir.glob("*.py")):
        return detect_python(proj_dir)
    if (proj_dir / "index.html").is_file():
        return {
            "language": "web",
            "proj_dir": proj_dir,
            "mode": "web",
            "command": ["python", "-m", "http.server", str(PORT), "--bind", "0.0.0.0"],
            "description": "Static web app (index.html)",
        }
    return None


def _candidate_subdirs() -> list[Path]:
    """Return nested directories ordered so primary app/backend folders come first."""
    all_dirs = []
    root_parts = len(ROOT.parts)
    for current_root, dirs, _ in os.walk(ROOT):
        current = Path(current_root)
        depth = len(current.parts) - root_parts
        dirs[:] = sorted(
            d for d in dirs
            if d not in IGNORED_DIRS and not d.startswith(".")
        ) if depth < 4 else []
        if current != ROOT:
            all_dirs.append(current)

    def sort_key(path: Path):
        rel = path.relative_to(ROOT)
        name = path.name.lower()
        prio = PREFERRED_SUBDIRS.index(name) if name in PREFERRED_SUBDIRS else len(PREFERRED_SUBDIRS)
        return (len(rel.parts), prio, str(rel))

    return sorted(all_dirs, key=sort_key)


def detect_project():
    bench_script = _find_benchmark_script()
    if bench_script is not None:
        return {
            "language": "python",
            "proj_dir": ROOT,
            "mode": "custom",
            "script": bench_script,
            "description": f"Custom benchmark ({bench_script.relative_to(WORKSPACE)})",
        }

    direct = _detect_in_dir(ROOT)
    if direct is not None and "error" not in direct:
        return direct

    # Search subprojects (e.g., monorepo with backend/, frontend/, src/)
    for subdir in _candidate_subdirs():
        detected = _detect_in_dir(subdir)
        if detected is not None and "error" not in detected:
            return detected

    # Search anywhere under ROOT for source files without a manifest
    all_files = list(iter_project_files(ROOT))
    if any(p.suffix == ".py" for p in all_files):
        return detect_python(ROOT)
    if any(p.suffix in {".js", ".mjs", ".cjs"} for p in all_files):
        return detect_node(ROOT)
    if any(p.suffix == ".java" for p in all_files):
        return detect_java(ROOT)
    for sh_name in ("benchmark.sh", "run.sh", "start.sh"):
        if (ROOT / sh_name).is_file():
            return {
                "language": "shell",
                "proj_dir": ROOT,
                "mode": "auto",
                "command": ["sh", sh_name],
                "description": f"Shell script ({sh_name})",
            }
    sh_files = [p for p in all_files if p.suffix == ".sh"]
    if sh_files:
        rel = str(sh_files[0].relative_to(ROOT))
        return {
            "language": "shell",
            "proj_dir": ROOT,
            "mode": "auto",
            "command": ["sh", rel],
            "description": f"Shell script ({rel})",
        }

    # Universal fallback so any non-empty ZIP can still be benchmarked
    return {
        "language": "generic",
        "proj_dir": ROOT,
        "mode": "generic",
        "description": f"Generic project ({len(all_files)} file(s))",
    }


# --------------------------------------------------------------------------
# Install phase (network enabled)
# --------------------------------------------------------------------------

def run_step(cmd, label, deadline, proj_dir: Path, must_succeed=True):
    remaining = max(5, int(deadline - time.monotonic()))
    try:
        result = subprocess.run(
            cmd, cwd=proj_dir, env=base_env(proj_dir), capture_output=True,
            text=True, timeout=remaining,
        )
    except subprocess.TimeoutExpired:
        fail(f"{label} timed out")
    except FileNotFoundError:
        fail(f"{label} failed: command not found ({cmd[0]})")

    if result.returncode != 0 and must_succeed:
        fail(f"{label} failed: {tail(result.stderr or result.stdout)}")


def _collect_missing_python_packages(proj_dir: Path, env: dict) -> list[str]:
    """Discover third-party top-level imports missing from the current environment."""
    local_names = set()
    for base in ({ROOT, proj_dir}):
        for py_file in iter_project_files(base):
            if py_file.suffix == ".py":
                local_names.add(py_file.stem)
                if py_file.parent != base:
                    local_names.add(py_file.parent.name)
            elif py_file.is_dir():
                local_names.add(py_file.name)
        for child in base.iterdir():
            if child.is_dir() and not child.name.startswith("."):
                local_names.add(child.name)

    stdlib = getattr(sys, "stdlib_module_names", set()) | {"builtins", "__future__"}
    imported = set()

    for py_file in list(iter_project_files(proj_dir))[:200]:
        if py_file.suffix != ".py":
            continue
        try:
            tree = ast.parse(read_text(py_file))
        except SyntaxError:
            continue

        # Walk skipping Try blocks so optional fallback imports aren't forced.
        stack = list(ast.iter_child_nodes(tree))
        while stack:
            node = stack.pop()
            if isinstance(node, ast.Try):
                continue
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top and top not in stdlib and top not in local_names:
                        imported.add(top)
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    top = node.module.split(".")[0]
                    if top and top not in stdlib and top not in local_names:
                        imported.add(top)
            stack.extend(ast.iter_child_nodes(node))

    if not imported:
        return []

    probe_code = (
        "import importlib.util, json, sys; "
        "mods = json.loads(sys.argv[1]); "
        "print(json.dumps([m for m in mods if importlib.util.find_spec(m) is None]))"
    )
    probe = subprocess.run(
        [sys.executable, "-c", probe_code, json.dumps(sorted(imported))],
        cwd=proj_dir, env=env, capture_output=True, text=True,
    )
    if probe.returncode != 0:
        return []
    try:
        missing_mods = json.loads(probe.stdout.strip() or "[]")
    except json.JSONDecodeError:
        return []

    packages = []
    seen = set()
    for mod in missing_mods:
        pkg = IMPORT_TO_PYPI.get(mod, mod)
        if pkg not in seen:
            seen.add(pkg)
            packages.append(pkg)
    return packages


def _install_python_requirements(pip: list[str], req_file: Path, deadline: float, cwd: Path):
    """Install requirements.txt, gracefully handling Windows-only or stale pinned packages."""
    remaining = max(10, int(deadline - time.monotonic()))
    res = subprocess.run(
        [*pip, "-r", str(req_file)],
        cwd=cwd, env=base_env(cwd), capture_output=True, text=True, timeout=remaining,
    )
    if res.returncode == 0:
        return

    raw_lines = read_text(req_file).splitlines()
    filtered = []
    for line in raw_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        pkg_key = re.split(r"[=<>!~;\s\[]", stripped, maxsplit=1)[0].lower()
        if pkg_key in WINDOWS_ONLY_PACKAGES:
            continue
        filtered.append(stripped)

    if not filtered:
        return

    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as tf:
        tf.write("\n".join(filtered) + "\n")
        filtered_path = Path(tf.name)

    try:
        remaining = max(10, int(deadline - time.monotonic()))
        res2 = subprocess.run(
            [*pip, "-r", str(filtered_path)],
            cwd=cwd, env=base_env(cwd), capture_output=True, text=True, timeout=remaining,
        )
        if res2.returncode == 0:
            return
    finally:
        filtered_path.unlink(missing_ok=True)

    # Last resort: install line-by-line (falling back to unpinned package name if pinned wheel fails)
    for req in filtered:
        if req.startswith("-"):
            continue
        r = subprocess.run(
            [*pip, req], cwd=cwd, env=base_env(cwd), capture_output=True, text=True,
            timeout=max(10, int(deadline - time.monotonic())),
        )
        if r.returncode != 0:
            unpinned = re.split(r"[=<>!~]", req, maxsplit=1)[0].strip()
            if unpinned and unpinned != req:
                subprocess.run(
                    [*pip, unpinned], cwd=cwd, env=base_env(cwd),
                    capture_output=True, text=True,
                    timeout=max(10, int(deadline - time.monotonic())),
                )


def install_phase():
    det = detect_project()
    if "error" in det:
        fail(det["error"])

    proj_dir = det.get("proj_dir", ROOT)
    deadline = time.monotonic() + INSTALL_DEADLINE_SECONDS
    language = det["language"]

    if det["mode"] == "custom":
        # Install Python dependencies if the project also includes a manifest.
        target = str(deps_dir(ROOT))
        pip = [sys.executable, "-m", "pip", "install", "--no-cache-dir", "--target", target]
        if (ROOT / "requirements.txt").is_file():
            _install_python_requirements(pip, ROOT / "requirements.txt", deadline, ROOT)
        elif (ROOT / "pyproject.toml").is_file() or (ROOT / "setup.py").is_file():
            run_step([*pip, str(ROOT)], "pip install", deadline, ROOT)
        emit({"success": True, "detected": det["description"]})

    if language == "node":
        if det.get("has_package_json"):
            flags = ["--ignore-scripts", "--no-audit", "--no-fund"]
            installed = False
            if (proj_dir / "package-lock.json").is_file():
                ci_res = subprocess.run(
                    ["npm", "ci", *flags], cwd=proj_dir, env=base_env(proj_dir),
                    capture_output=True, text=True,
                    timeout=max(10, int(deadline - time.monotonic())),
                )
                installed = ci_res.returncode == 0
            if not installed:
                inst_res = subprocess.run(
                    ["npm", "install", *flags], cwd=proj_dir, env=base_env(proj_dir),
                    capture_output=True, text=True,
                    timeout=max(10, int(deadline - time.monotonic())),
                )
                if inst_res.returncode != 0:
                    run_step(
                        ["npm", "install", *flags, "--legacy-peer-deps"],
                        "npm install (--legacy-peer-deps)", deadline, proj_dir,
                    )
            if "build" in det.get("scripts", {}) and not det.get("skip_install_build"):
                run_step(["npm", "run", "build"], "npm run build", deadline, proj_dir)

    elif language == "python":
        target = str(deps_dir(proj_dir))
        pip = [sys.executable, "-m", "pip", "install", "--no-cache-dir", "--target", target]
        manifest_dirs = [ROOT] if ROOT == proj_dir else [ROOT, proj_dir]
        for mdir in manifest_dirs:
            found_req = False
            for req_rel in (
                "requirements.txt",
                "requirements/base.txt",
                "requirements/prod.txt",
                "requirements/requirements.txt",
            ):
                req_file = mdir / req_rel
                if req_file.is_file():
                    _install_python_requirements(pip, req_file, deadline, mdir)
                    found_req = True
                    break
            if not found_req and (
                (mdir / "pyproject.toml").is_file() or (mdir / "setup.py").is_file()
            ):
                run_step([*pip, str(mdir)], "pip install", deadline, mdir)

        env = base_env(proj_dir)
        if det.get("needs"):
            missing_needs = []
            for pkg_name in det["needs"]:
                probe = subprocess.run(
                    [sys.executable, "-c", f"import {pkg_name}"],
                    cwd=proj_dir, env=env, capture_output=True, text=True,
                )
                if probe.returncode != 0:
                    missing_needs.append(pkg_name)
            if missing_needs:
                run_step([*pip, *missing_needs], "pip install tooling", deadline, proj_dir)

        missing_pkgs = _collect_missing_python_packages(proj_dir, env)
        if missing_pkgs:
            try:
                batch = subprocess.run(
                    [*pip, *missing_pkgs],
                    cwd=proj_dir, env=env, capture_output=True, text=True,
                    timeout=max(10, int(deadline - time.monotonic())),
                )
                batch_rc = batch.returncode
            except subprocess.TimeoutExpired:
                batch_rc = 1
            if batch_rc != 0:
                for pkg in missing_pkgs:
                    run_step([*pip, pkg], f"pip install {pkg}", deadline, proj_dir, must_succeed=False)

    elif language == "java":
        if det["build"] == "maven":
            run_step(
                ["mvn", "-B", "-q", f"-Dmaven.repo.local={proj_dir / '.m2'}",
                 "-Dmaven.test.failure.ignore=true", "test"],
                "mvn test (dependency warm-up)", deadline, proj_dir,
            )
        elif det["build"] == "gradle":
            gradlew = proj_dir / "gradlew"
            if gradlew.is_file():
                raw_gw = gradlew.read_bytes()
                if b"\r\n" in raw_gw:
                    gradlew.write_bytes(raw_gw.replace(b"\r\n", b"\n"))
            run_step(
                ["sh", "./gradlew", "--no-daemon", "-q", "test", "--continue"],
                "gradle test (dependency warm-up)", deadline, proj_dir, must_succeed=False,
            )
        elif det["build"] == "javac":
            classes_dir = proj_dir / ".classes"
            classes_dir.mkdir(exist_ok=True)
            sources = [str(p.relative_to(proj_dir)) for p in iter_project_files(proj_dir) if p.suffix == ".java"]
            run_step(["javac", "-d", str(classes_dir), *sources], "javac compile", deadline, proj_dir)

    emit({"success": True, "detected": det["description"]})


# --------------------------------------------------------------------------
# Run phase (network disabled)
# --------------------------------------------------------------------------

class Sampler(threading.Thread):
    """Samples CPU time and RSS across the whole process tree."""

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
                procs = []
            rss = 0
            for p in procs:
                try:
                    times = p.cpu_times()
                    cpu = times.user + times.system
                    rss += p.memory_info().rss
                except psutil.Error:
                    continue
                previous = self._last.get(p.pid, 0.0)
                if cpu > previous:
                    self.cpu_seconds += cpu - previous
                self._last[p.pid] = cpu
            self.peak_rss = max(self.peak_rss, rss)
            time.sleep(SAMPLE_INTERVAL_SECONDS)

    def finish(self):
        self.halt.set()
        self.join(timeout=2)


def log_tail(log) -> str:
    try:
        log.seek(0)
        return tail(log.read().decode("utf-8", errors="replace"))
    except Exception:
        return ""


def stop_tree(proc: subprocess.Popen):
    if not hasattr(os, "killpg"):
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        return

    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError, OSError):
            return
        try:
            proc.wait(timeout=3)
            return
        except subprocess.TimeoutExpired:
            continue


def find_listen_port(root: psutil.Process):
    try:
        procs = [root] + root.children(recursive=True)
    except (psutil.Error, RuntimeError, OSError):
        return None
    for p in procs:
        getter = getattr(p, "net_connections", None) or p.connections
        try:
            for conn in getter(kind="inet"):
                if conn.status == psutil.CONN_LISTEN and conn.laddr:
                    return conn.laddr.port
        except (psutil.Error, RuntimeError, OSError):
            continue
    return None


def fetch(port: int, path: str = "/"):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as resp:
            resp.read(1024)
            return resp.status
    except urllib.error.HTTPError as error:
        return error.code
    except Exception:
        return None


def web_workload_on_port(proc, port: int, log):
    for _ in range(50):
        if proc.poll() is not None:
            raise RunError(f"Application exited prematurely: {log_tail(log)}")
        if fetch(port, "/") is not None:
            break
        time.sleep(0.1)

    target_path = "/"
    for candidate_path in ("/", "/health", "/api/health"):
        status = fetch(port, candidate_path)
        if status is not None and status < 500:
            target_path = candidate_path
            break

    for _ in range(HTTP_WARMUP_REQUESTS):
        fetch(port, target_path)

    latencies, failed = [], 0
    started = time.perf_counter()
    for _ in range(HTTP_REQUESTS):
        t0 = time.perf_counter()
        status = fetch(port, target_path)
        latencies.append((time.perf_counter() - t0) * 1000)
        if status is None or status >= 500:
            failed += 1
    elapsed = time.perf_counter() - started

    if failed == HTTP_REQUESTS:
        raise RunError(f"All {HTTP_REQUESTS} HTTP requests failed: {log_tail(log)}")

    latencies.sort()
    return elapsed, {
        "workload": f"{HTTP_REQUESTS} sequential GET {target_path} requests",
        "endpoint": target_path,
        "requests": HTTP_REQUESTS,
        "failed_requests": failed,
        "avg_latency_ms": round(sum(latencies) / len(latencies), 3),
        "p95_latency_ms": round(latencies[int(len(latencies) * 0.95) - 1], 3),
    }


def web_workload(proc, ps, log):
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    port = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RunError(f"Application exited during startup: {log_tail(log)}")
        port = find_listen_port(ps)
        if port:
            break
        time.sleep(0.1)
    if not port:
        raise RunError(
            f"Application did not listen on a port within "
            f"{STARTUP_TIMEOUT_SECONDS}s: {log_tail(log)}"
        )
    return web_workload_on_port(proc, port, log)


def command_workload(proc, log, started: float):
    remaining = max(1, int(RUN_TIMEOUT_SECONDS - (time.perf_counter() - started)))
    try:
        proc.wait(timeout=remaining)
    except subprocess.TimeoutExpired:
        raise RunError(f"Command did not finish within {RUN_TIMEOUT_SECONDS}s")
    elapsed = time.perf_counter() - started
    if proc.returncode != 0:
        raise RunError(f"Command exited with code {proc.returncode}: {log_tail(log)}")
    return elapsed, {"workload": "run command to completion"}


def auto_workload(proc, ps, log, started: float):
    """Automatically handle either a web server (opens a port) or a CLI/batch script."""
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            elapsed = time.perf_counter() - started
            if proc.returncode != 0:
                raise RunError(f"Command exited with code {proc.returncode}: {log_tail(log)}")
            return elapsed, {"workload": "run command to completion"}
        port = find_listen_port(ps)
        if port:
            return web_workload_on_port(proc, port, log)
        time.sleep(0.05)

    return command_workload(proc, log, started)


def generic_workload(proj_dir: Path):
    """Deterministic file-processing workload when no runtime entrypoint is detected."""
    ps = psutil.Process(os.getpid())
    started = time.perf_counter()
    start_cpu = ps.cpu_times()
    total_bytes = 0
    file_count = 0
    digest = hashlib.sha256()

    for path in iter_project_files(proj_dir, max_depth=8):
        try:
            data = path.read_bytes()
        except OSError:
            continue
        digest.update(data)
        total_bytes += len(data)
        file_count += 1

    elapsed = max(time.perf_counter() - started, 1e-6)
    end_cpu = ps.cpu_times()
    cpu_delta = max(0.0, (end_cpu.user + end_cpu.system) - (start_cpu.user + start_cpu.system))
    rss_mb = round(ps.memory_info().rss / BYTES_PER_MB, 2)

    emit({
        "success": True,
        "execution_time_seconds": elapsed,
        "cpu_percent": round((cpu_delta / elapsed) * 100, 2),
        "memory_mb": rss_mb,
        "details": {
            "detected": f"Generic project ({file_count} file(s))",
            "language": "generic",
            "mode": "generic",
            "workload": f"processed {file_count} files ({total_bytes} bytes)",
            "sha256_prefix": digest.hexdigest()[:12],
        },
    })


def _is_external_service_error(message: str) -> bool:
    lowered = (message or "").lower()
    return any(pattern in lowered for pattern in EXTERNAL_SERVICE_ERROR_PATTERNS)


def _run_python_compile_fallback(proj_dir: Path, reason: str):
    """Benchmark Python syntax/bytecode compilation when a web server cannot
    connect to an external database inside the offline sandbox."""
    cmd = [sys.executable, "-m", "compileall", "-q", "-f", str(proj_dir)]
    log = tempfile.TemporaryFile()
    started = time.perf_counter()
    proc = subprocess.Popen(
        cmd, cwd=proj_dir, env=base_env(proj_dir), stdout=log,
        stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
    )
    ps = psutil.Process(proc.pid)
    sampler = Sampler(ps)
    sampler.start()
    try:
        elapsed, details = command_workload(proc, log, started)
    except RunError as error:
        fail(str(error))
    finally:
        stop_tree(proc)
        sampler.finish()

    wall = max(time.perf_counter() - started, 1e-6)
    details.update({
        "detected": "Python project compile/verification (offline DB fallback)",
        "language": "python",
        "mode": "command",
        "command": "python -m compileall",
        "fallback_reason": reason[-300:],
    })
    emit({
        "success": True,
        "execution_time_seconds": elapsed,
        "cpu_percent": round(sampler.cpu_seconds / wall * 100, 2),
        "memory_mb": round(sampler.peak_rss / BYTES_PER_MB, 2),
        "details": details,
    })


def run_phase():
    det = detect_project()
    if "error" in det:
        fail(det["error"])

    if det["mode"] == "custom":
        result = subprocess.run(
            [sys.executable, "/opt/legacy_runner.py", str(det["script"])],
            cwd=det["script"].parent,
            env=base_env(ROOT),
            capture_output=True,
            text=True,
        )
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        sys.stdout.flush()
        sys.exit(result.returncode)

    proj_dir = det.get("proj_dir", ROOT)

    if det["mode"] == "generic":
        generic_workload(proj_dir)
        return

    log = tempfile.TemporaryFile()
    started = time.perf_counter()
    proc = subprocess.Popen(
        det["command"], cwd=proj_dir, env=base_env(proj_dir), stdout=log,
        stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
    )
    ps = psutil.Process(proc.pid)
    sampler = Sampler(ps)
    sampler.start()

    fallback_reason = None
    try:
        if det["mode"] == "web":
            elapsed, details = web_workload(proc, ps, log)
        elif det["mode"] == "auto":
            elapsed, details = auto_workload(proc, ps, log, started)
        else:
            elapsed, details = command_workload(proc, log, started)
    except RunError as error:
        msg = str(error)
        if det["language"] == "python" and det["mode"] == "web" and _is_external_service_error(msg):
            fallback_reason = msg
        else:
            fail(msg)
    finally:
        stop_tree(proc)
        sampler.finish()

    if fallback_reason is not None:
        _run_python_compile_fallback(proj_dir, fallback_reason)
        return

    wall = max(time.perf_counter() - started, 1e-6)
    details.update({
        "detected": det["description"],
        "language": det["language"],
        "mode": det["mode"],
        "command": " ".join(det["command"]),
    })
    emit({
        "success": True,
        "execution_time_seconds": elapsed,
        "cpu_percent": round(sampler.cpu_seconds / wall * 100, 2),
        "memory_mb": round(sampler.peak_rss / BYTES_PER_MB, 2),
        "details": details,
    })


def main():
    global ROOT
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    ROOT = find_root()

    if mode == "install":
        install_phase()
    elif mode == "run":
        run_phase()
    else:
        fail(f"Unknown runner mode: {mode}")


if __name__ == "__main__":
    main()
