FROM python:3.15-slim

# Runtimes for Node.js, Java (Maven) and Python projects
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
    ca-certificates nodejs npm default-jdk-headless maven \
    && rm -rf /var/lib/apt/lists/*

# Create a non-root user (the host overrides the uid with --user at run time)
RUN useradd --create-home --uid 10001 runner

# Monitoring dependency
RUN pip install --no-cache-dir psutil

# New automatic runner + your ORIGINAL runner (kept for benchmark.py ZIPs)
COPY runner.py /opt/runner.py
COPY legacy_runner.py /opt/legacy_runner.py

WORKDIR /workspace
USER runner

# Mode ("install" or "run") is passed by the host as an argument
ENTRYPOINT ["python", "/opt/runner.py"]
CMD ["run"]
