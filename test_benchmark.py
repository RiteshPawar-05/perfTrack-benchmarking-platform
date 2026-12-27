
from backend.app.runner import run_version_benchmark
import json

result = run_version_benchmark(
    "backend/sandbox/candidate.zip"
)

print(json.dumps(result, indent=4))
