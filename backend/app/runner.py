import json
import math
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path, PurePosixPath
from uuid import uuid4
from zipfile import ZipFile, BadZipFile


DOCKER_IMAGE = "perftrack-sandbox"
INSTALL_TIMEOUT = 600          # host-side limit for the dependency phase
BENCHMARK_TIMEOUT = 150        # host-side limit for the offline benchmark phase
DOCKER_CLEANUP_TIMEOUT = 10

# Scaled limits for major full-stack / multi-module projects.
MAX_UPLOAD_SIZE = 500 * 1024 * 1024      # 500 MB compressed
MAX_FILES = 100_000
MAX_EXTRACTED_SIZE = 1500 * 1024 * 1024  # 1.5 GB uncompressed
MAX_SINGLE_FILE_SIZE = 200 * 1024 * 1024 # 200 MB
MAX_COMPRESSION_RATIO = 250

SANDBOX_DIR = Path(__file__).resolve().parents[1] / "sandbox"
IGNORED_DIRS = {
    "node_modules", ".git", ".venv", "venv", "__pycache__",
    ".deps", ".gradle", ".m2", ".pytest_cache", "__MACOSX",
}
SKIP_EXTRACT_DIRS = {".git", "__pycache__", ".pytest_cache", ".venv", "venv", "__MACOSX"}


# --------------------------------------------------------------------------
# Archive handling & lightweight project inspection
# --------------------------------------------------------------------------

def validate_zip_archive(archive: ZipFile) -> list[str]:
    """Validate ZIP members for safety/size limits and return non-ignored file names."""
    members = archive.infolist()
    if len(members) > MAX_FILES:
        raise ValueError(f"ZIP contains too many files (limit: {MAX_FILES})")

    total_size = 0
    file_names = []

    for member in members:
        name = member.filename.replace("\\", "/")
        relative_path = PurePosixPath(name)

        if (
            not name
            or relative_path.is_absolute()
            or ".." in relative_path.parts
            or (relative_path.parts and ":" in relative_path.parts[0])
        ):
            raise ValueError("Unsafe ZIP file path")

        unix_mode = (member.external_attr >> 16) & 0xFFFF
        if stat.S_ISLNK(unix_mode):
            raise ValueError("Symbolic links are not allowed")

        if member.flag_bits & 0x1:
            raise ValueError("Encrypted ZIP files are not allowed")

        if member.is_dir():
            continue

        if member.file_size > MAX_SINGLE_FILE_SIZE:
            raise ValueError("ZIP contains a file that is too large")

        total_size += member.file_size
        if total_size > MAX_EXTRACTED_SIZE:
            raise ValueError("ZIP extracted size exceeds the limit")

        if member.file_size > 0:
            if member.compress_size == 0:
                raise ValueError("ZIP contains an invalid compressed file")

            ratio = member.file_size / member.compress_size
            if ratio > MAX_COMPRESSION_RATIO:
                raise ValueError("ZIP compression ratio is too high")

        if not (relative_path.parts and relative_path.parts[0] == "__MACOSX"):
            file_names.append(name)

    if not file_names:
        raise ValueError("ZIP archive contains no files")

    return file_names


def extract_archive(archive_path: str, destination: Path):
    """Safely extract a project ZIP into an isolated temporary workspace."""

    extracted_files = 0

    try:
        with ZipFile(archive_path) as archive:
            file_names = validate_zip_archive(archive)
            has_package_json = any(
                PurePosixPath(n).name == "package.json" for n in file_names
            )
            skip_dirs = set(SKIP_EXTRACT_DIRS)
            if has_package_json:
                # Re-install Linux-compatible node_modules inside the container.
                skip_dirs.add("node_modules")

            for member in archive.infolist():
                if member.is_dir():
                    continue

                name = member.filename.replace("\\", "/")
                relative_path = PurePosixPath(name)
                if any(part in skip_dirs for part in relative_path.parts[:-1]):
                    continue

                target = destination.joinpath(*relative_path.parts)
                target.parent.mkdir(parents=True, exist_ok=True)

                copied = 0
                with archive.open(member) as source, target.open("wb") as output:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break

                        copied += len(chunk)
                        if copied > MAX_SINGLE_FILE_SIZE:
                            raise ValueError("Extracted file exceeds the size limit")

                        output.write(chunk)

                if copied != member.file_size:
                    raise ValueError("ZIP entry size did not match its contents")

                extracted_files += 1

    except BadZipFile as error:
        raise ValueError("Invalid ZIP archive") from error

    if extracted_files == 0:
        raise ValueError("ZIP archive contains no extractable project files")


def _strip_single_wrapper(names: list[str]) -> list[str]:
    """Unwrap up to 3 levels of single top-level wrapper directories."""
    current = names
    for _ in range(3):
        tops = {PurePosixPath(n).parts[0] for n in current if PurePosixPath(n).parts}
        if len(tops) == 1 and all(len(PurePosixPath(n).parts) > 1 for n in current):
            prefix = next(iter(tops)) + "/"
            current = [n[len(prefix):] for n in current if n.startswith(prefix)]
        else:
            break
    return current


def detect_project_type_from_names(file_names: list[str]) -> str:
    """Classify a ZIP archive's file list into a project type.

    Returns one of: 'custom', 'node', 'java', 'python', 'web', 'generic'.
    Never rejects valid projects regardless of whether a benchmark folder exists.
    """
    cleaned = []
    for raw in file_names:
        norm = raw.replace("\\", "/").lstrip("./")
        if not norm or norm.endswith("/"):
            continue
        parts = PurePosixPath(norm).parts
        if not parts or parts[0] == "__MACOSX":
            continue
        if any(part in IGNORED_DIRS for part in parts[:-1]):
            continue
        cleaned.append(norm)

    if not cleaned:
        return "generic"

    unwrapped = _strip_single_wrapper(cleaned)
    root_level = {n for n in unwrapped if "/" not in n}
    lower_paths = set(unwrapped)

    # Optional explicit benchmark file or benchmark/benchmarks subfolder
    if (
        "benchmark.py" in root_level
        or "benchmark/benchmark.py" in lower_paths
        or "benchmarks/benchmark.py" in lower_paths
        or any(
            (n.startswith("benchmark/") or n.startswith("benchmarks/")) and n.endswith(".py")
            for n in unwrapped
        )
    ):
        return "custom"

    # Root-level project markers
    if "package.json" in root_level:
        return "node"
    if root_level & {"pom.xml", "build.gradle", "build.gradle.kts"}:
        return "java"
    if root_level & {"requirements.txt", "pyproject.toml", "setup.py"} or any(
        f.endswith(".py") for f in root_level
    ):
        return "python"

    # Nested project markers (e.g. monorepo or src/ layout without root manifests)
    basenames = {PurePosixPath(n).name for n in unwrapped}
    if "package.json" in basenames:
        return "node"
    if basenames & {"pom.xml", "build.gradle", "build.gradle.kts"}:
        return "java"
    if basenames & {"requirements.txt", "pyproject.toml", "setup.py"} or any(
        n.endswith(".py") for n in unwrapped
    ):
        return "python"
    if any(n.endswith((".js", ".mjs", ".cjs", ".ts")) for n in unwrapped):
        return "node"
    if any(n.endswith(".java") for n in unwrapped):
        return "java"
    if "index.html" in basenames or any(n.endswith(".html") for n in unwrapped):
        return "web"

    return "generic"


def detect_project_type(archive_path: str) -> str:
    """Cheap upload-time check of a ZIP archive on disk."""
    try:
        with ZipFile(archive_path) as archive:
            names = [
                m.filename for m in archive.infolist() if not m.is_dir()
            ]
    except BadZipFile:
        return "generic"

    return detect_project_type_from_names(names)


# --------------------------------------------------------------------------
# Docker helpers
# --------------------------------------------------------------------------

def _cleanup_container(container_name: str):
    """Best-effort removal of a container after timeout or CLI interruption."""
    try:
        subprocess.run(
            ["docker", "rm", "--force", container_name],
            capture_output=True,
            text=True,
            timeout=DOCKER_CLEANUP_TIMEOUT,
            check=False,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        pass


def _make_workspace_writable(workspace: Path):
    """Let the container user write into the bind-mounted workspace."""
    os.chmod(workspace, 0o777)
    for path in workspace.rglob("*"):
        try:
            if path.is_dir():
                os.chmod(path, 0o777)
            else:
                mode = path.stat().st_mode
                os.chmod(path, mode | 0o666)
        except OSError:
            pass


def _container_user() -> str:
    """Run as the host user when possible so the host can clean up the files
    the container creates (node_modules, target/, ...). Never run as root."""
    getuid = getattr(os, "getuid", None)
    if getuid is None or getuid() == 0:
        return "10001:10001"
    return f"{getuid()}:{os.getgid()}"


def _container_command(container_name: str, workspace: Path, phase: str, readonly: bool):
    install = phase == "install"
    memory = "2g" if install else "1536m"
    mount = f"type=bind,source={workspace.resolve()},target=/workspace"
    if readonly:
        mount += ",readonly"

    cmd = [
        "docker", "run", "--rm",
        "--name", container_name,
        # Network is only available while installing dependencies.
        "--network=bridge" if install else "--network=none",
        f"--memory={memory}",
        f"--memory-swap={memory}",
        "--cpus=2",
        "--pids-limit=1024",
        "--read-only",
        f"--tmpfs=/tmp:rw,nosuid,size={'1g' if install else '512m'}",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        f"--user={_container_user()}",
        "--env=PYTHONDONTWRITEBYTECODE=1",
        "--mount", mount,
    ]

    # Bind-mount the latest sandbox runner scripts so container behaviour always
    # matches the host repo even if the base image hasn't been rebuilt yet.
    runner_script = SANDBOX_DIR / "runner.py"
    legacy_script = SANDBOX_DIR / "legacy_runner.py"
    if runner_script.is_file():
        cmd.extend(["--mount", f"type=bind,source={runner_script.resolve()},target=/opt/runner.py,readonly"])
    if legacy_script.is_file():
        cmd.extend(["--mount", f"type=bind,source={legacy_script.resolve()},target=/opt/legacy_runner.py,readonly"])

    cmd.extend([DOCKER_IMAGE, phase])
    return cmd


def _run_container(command, container_name: str, timeout: int, timeout_message: str):
    """Run a docker command. Returns (CompletedProcess | None, error_dict | None)."""
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        _cleanup_container(container_name)
        return None, {"success": False, "error": timeout_message}
    except FileNotFoundError:
        return None, {
            "success": False,
            "error": "Docker command was not found; check Docker installation and PATH",
        }
    except OSError as error:
        return None, {"success": False, "error": f"Could not start Docker: {error}"}

    return result, None


def _last_json_object(stdout: str):
    """Return the last JSON object printed on stdout, or None."""
    if not stdout:
        return None
    for line in reversed(stdout.splitlines()):
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            return payload
    return None


def _failure_from_result(result):
    """Build an error dict from a failed docker run."""
    payload = _last_json_object(result.stdout)
    if payload and payload.get("error"):
        return {"success": False, "error": str(payload["error"])[-2000:]}

    error_text = (result.stderr or result.stdout or "").strip()
    return {
        "success": False,
        "error": error_text[-2000:]
        or f"Docker execution failed with exit code {result.returncode}",
    }


# --------------------------------------------------------------------------
# Runner output parsing
# --------------------------------------------------------------------------

def _parse_runner_output(stdout: str):
    """Parse and validate the JSON result emitted by sandbox/runner.py."""
    if not stdout or not stdout.strip():
        return {"success": False, "error": "Benchmark runner returned no output"}

    payload = _last_json_object(stdout)
    if payload is None:
        return {"success": False, "error": "Benchmark runner returned invalid JSON"}

    if not payload.get("success"):
        return {
            "success": False,
            "error": str(payload.get("error") or "Benchmark execution failed"),
            "execution_time_seconds": payload.get("execution_time_seconds"),
            "cpu_percent": payload.get("cpu_percent"),
            "memory_mb": payload.get("memory_mb"),
        }

    try:
        execution_time = float(payload["execution_time_seconds"])
    except (KeyError, TypeError, ValueError):
        return {
            "success": False,
            "error": "Benchmark runner returned an invalid execution time",
        }

    if execution_time < 0 or not math.isfinite(execution_time):
        return {
            "success": False,
            "error": "Benchmark runner returned an invalid execution time",
        }

    normalized = {
        "success": True,
        "execution_time_seconds": execution_time,
        "cpu_percent": payload.get("cpu_percent"),
        "memory_mb": payload.get("memory_mb"),
    }

    for field in ("cpu_percent", "memory_mb"):
        value = normalized[field]
        if value is not None:
            try:
                number = float(value)
            except (TypeError, ValueError):
                return {
                    "success": False,
                    "error": f"Benchmark runner returned invalid {field}",
                }

            if number < 0 or not math.isfinite(number):
                return {
                    "success": False,
                    "error": f"Benchmark runner returned invalid {field}",
                }

            normalized[field] = number

    if isinstance(payload.get("details"), dict):
        normalized["details"] = payload["details"]

    return normalized


# --------------------------------------------------------------------------
# Benchmark session & public entry points
# --------------------------------------------------------------------------

def _is_bare_legacy_benchmark(workspace: Path) -> bool:
    """True only when workspace has a root benchmark.py with no dependency manifests."""
    if not (workspace / "benchmark.py").is_file():
        return False
    manifests = ("requirements.txt", "pyproject.toml", "setup.py", "package.json", "pom.xml")
    return not any((workspace / name).is_file() for name in manifests)


class BenchmarkSession:
    """Prepares a version archive once and runs one or more isolated iterations."""

    def __init__(self, archive_path: str):
        self.archive_path = archive_path
        self._temp_dir: tempfile.TemporaryDirectory | None = None
        self.workspace: Path | None = None
        self.readonly = False

    def __enter__(self):
        self._temp_dir = tempfile.TemporaryDirectory(
            prefix="perftrack_", ignore_cleanup_errors=True
        )
        self.workspace = Path(self._temp_dir.name)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._temp_dir is not None:
            try:
                self._temp_dir.cleanup()
            except OSError:
                pass
            self._temp_dir = None

    def prepare(self) -> dict:
        archive = Path(self.archive_path)
        if not archive.is_file():
            return {
                "success": False,
                "error": "Uploaded benchmark ZIP archive could not be found",
            }

        try:
            extract_archive(str(archive), self.workspace)
        except (ValueError, OSError) as error:
            return {
                "success": False,
                "error": f"Could not prepare benchmark archive: {error}",
            }

        self.readonly = _is_bare_legacy_benchmark(self.workspace)
        _make_workspace_writable(self.workspace)

        if not self.readonly:
            install_name = f"perftrack-install-{uuid4().hex}"
            result, error = _run_container(
                _container_command(install_name, self.workspace, "install", readonly=False),
                install_name,
                INSTALL_TIMEOUT,
                f"Dependency installation exceeded the {INSTALL_TIMEOUT}-second "
                "time limit; the container was stopped",
            )
            if error:
                return error

            payload = _last_json_object(result.stdout)
            if result.returncode != 0 or not payload or not payload.get("success"):
                failure = _failure_from_result(result)
                failure["error"] = f"Project setup failed: {failure['error']}"
                return failure

        return {"success": True}

    def run_iteration(self) -> dict:
        if self.workspace is None:
            return {"success": False, "error": "Benchmark session is not initialized"}

        run_name = f"perftrack-run-{uuid4().hex}"
        result, error = _run_container(
            _container_command(run_name, self.workspace, "run", readonly=self.readonly),
            run_name,
            BENCHMARK_TIMEOUT,
            f"Benchmark exceeded the {BENCHMARK_TIMEOUT}-second "
            "time limit; the container was stopped",
        )
        if error:
            return error

        if result.returncode != 0:
            return _failure_from_result(result)

        return _parse_runner_output(result.stdout)


def run_version_benchmark(archive_path: str):
    """Run one benchmark iteration (extract + install + single run)."""
    try:
        with BenchmarkSession(archive_path) as session:
            prep = session.prepare()
            if not prep.get("success"):
                return prep
            return session.run_iteration()
    except (ValueError, OSError) as error:
        return {
            "success": False,
            "error": f"Benchmark setup failed: {error}",
        }
