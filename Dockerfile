FROM python:3.12-slim AS base

WORKDIR /app

# Copy project files
COPY pyproject.toml .
COPY src/ src/
COPY tests/ tests/
COPY Makefile .

# Install the package
RUN pip install --no-cache-dir -e . && \
    pip install --no-cache-dir pytest ruff mypy

# Copy test data (separate layer — changes less often than code)
COPY test-cases/ test-cases/

# Verify the install works
RUN python -m k8s_triage --help

# Default: run the tool on the memory-leak scenario
ENTRYPOINT ["python", "-m", "k8s_triage"]
CMD ["test-cases/02-memory-leak.jsonl"]
