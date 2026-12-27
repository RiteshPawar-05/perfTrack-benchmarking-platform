from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess

from backend.app.runner import extract_archive

zip_path = Path("backend/sandbox/baseline.zip").resolve()

with TemporaryDirectory() as temp_dir:
    workspace = Path(temp_dir)

    extract_archive(str(zip_path), workspace)

    command = [
        "docker",
        "run",
        "--rm",
        "--entrypoint",
        "python",
        "--mount",
        f"type=bind,source={workspace},target=/workspace,readonly",
        "perftrack-sandbox",
        "-c",
        "import os; print(os.listdir('/workspace')); print(os.path.isfile('/workspace/benchmark.py'))",
    ]

    result = subprocess.run(
        command,
        capture_output=True,
        text=True
    )

    print("STDOUT:", result.stdout)
    print("STDERR:", result.stderr)
    print("EXIT CODE:", result.returncode)
