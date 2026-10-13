# k8s-triage

A CLI tool that ingests OpenTelemetry-format Kubernetes event logs, filters out lifecycle noise, coalesces related events, diagnoses failure patterns, and produces a prioritized human-readable summary.

## Quick Start

### With Docker (recommended)

```bash
docker build -t k8s-triage .

# Run on a scenario
docker run --rm k8s-triage test-cases/02-memory-leak.jsonl

# Run tests inside the container
docker run --rm --entrypoint python k8s-triage -m pytest tests/ -v

# Triage your own file
docker run --rm -v /path/to/your/file.jsonl:/data/events.jsonl k8s-triage /data/events.jsonl
```

### With Make

```bash
make install    # Install package + dev dependencies
make test       # Run the test suite (41 tests)
make lint       # Run ruff + mypy
make check      # lint + test combined
make run        # Run on default scenario (02-memory-leak.jsonl)
make run FILE=test-cases/04-test-a.jsonl   # Run on a specific file
make run-all    # Run on all 6 scenarios, save output to output/
```

### Direct

```bash
pip install -e .
python -m k8s_triage test-cases/02-memory-leak.jsonl         # text output
python -m k8s_triage test-cases/02-memory-leak.jsonl --json   # JSON output
```

## Dependencies

- **Python 3.10+** — the only runtime dependency. No third-party packages required.
- **Dev dependencies** (for testing/linting): `pytest`, `ruff`, `mypy` — installed by `make install`.

## Exit Codes

| Code | Meaning |
|------|---------|
| 0    | No actionable findings (healthy cluster) |
| 1    | CRITICAL findings detected |
| 2    | WARNING findings only |

## Example Output

Running against `02-memory-leak.jsonl`:

```
======================================================================
KUBERNETES CLUSTER EVENT TRIAGE
Cluster: prod-us-east-1
Records ingested: 20,000 | Filtered as noise: 19,878 | Findings: 2
======================================================================

[CRITICAL] BackOff on recommendation-service (production)
  Scope: 4 pod(s), 91 events over 26m (2024-06-01 10:02:44 → 2024-06-01 10:28:50)
  Nodes: node-1, node-3, node-4, node-6
  Pattern: sustained
  Sample: Back-off restarting failed container recommendation in pod ...
  Likely cause: Container is crash-looping (91 BackOff events across 4 pod(s)).
    The container starts and immediately exits. NOTE: Co-occurring with OOMKilling
    on the same service — the crash-loop is caused by OOM kills.
  Suggested action: Check container logs for crash reason. If co-occurring with
    OOMKilling, address the memory issue first.

[CRITICAL] OOMKilling on recommendation-service (production)
  Scope: 4 pod(s), 26 events over 26m (2024-06-01 10:02:37 → 2024-06-01 10:28:20)
  Nodes: node-1, node-3, node-4, node-6
  Pattern: sustained
  Sample: Container recommendation in pod ... exceeded memory limit (512Mi)
  Likely cause: Container is being OOM-killed repeatedly (26 kills across 4 pod(s)).
    Memory usage exceeds the configured limit. This is consistent with a memory
    leak or undersized memory limits.
  Suggested action: Check container memory limits vs actual usage. Profile for
    memory leaks. Consider increasing limits as a short-term mitigation.

----------------------------------------------------------------------
Suppressed transient warnings (3):
  - Evicted on data-pipeline (data): 1 event(s)
  - Unhealthy on order-service (production): 3 event(s)
  - FailedMount on inventory-service (production): 1 event(s)
```

## Design

### Problem

A busy Kubernetes cluster emits tens of thousands of events per hour through the OTel Collector's k8seventsreceiver. Each occurrence is an independent log record. When something breaks, the on-call engineer needs the actual failure surfaced from this wall of noise — not a list of 20,000 lines.

### Pipeline Architecture

The tool is a five-stage pipeline, each stage cleanly separated into its own module:

```
JSONL file → Parse → Filter → Coalesce → Diagnose → Correlate → Render
              ↓        ↓         ↓           ↓          ↓          ↓
           parser.py filter.py coalesce.py diagnose.py correlate.py output.py
```

**1. Parse** (`parser.py`): Reads the nested OTel JSON schema (attributes nested under `attributes`, resource metadata under `resource`) and normalises it into flat `EventRecord` dataclasses. This decouples the rest of the pipeline from the OTel wire format.

**2. Filter** (`filter.py`): Removes normal lifecycle events (Pulled, Created, Started, Scheduled, Killing, SuccessfulCreate, SuccessfulDelete, ScalingReplicaSet). The noise reasons are configured in `config.py`, not hardcoded in the filter logic.

**3. Coalesce** (`coalesce.py`): This is the core of the tool. Since every occurrence is its own log record, the tool must group them itself. The coalescing key is `(service, namespace, reason, sub_class)`, where:

- **Service name** is derived from pod/replicaset names using regex patterns (stripping the RS hash and pod hash suffixes).
- **Sub-class** is determined by reading the event body — this distinguishes image-pull BackOff from crash-loop BackOff, readiness from liveness probe failures, disk-pressure from memory-pressure evictions, and different scheduling constraint combinations.
- **Node-scoped events** (Evicted/DiskPressure, NodeHasDiskPressure, NodeNotReady) are grouped by *node* rather than by service, because the root cause is the node. Disk-pressure evictions on the same node are grouped *across namespaces* into a single finding, so the full blast radius of a node problem is visible in one place.

During coalescing, body signatures (HTTP 404, connection refused, timeout, etc.) are extracted from *every* record — not just the stored samples — so the diagnosis engine has complete signal.

**4. Diagnose** (`diagnose.py`): Each finding receives a severity, pattern classification, cause narrative, and remediation suggestion. The logic is reason-specific: OOMKilling gets memory-leak language, FailedScheduling extracts the constraint breakdown from the body, readiness probe failures identify the dominant failure mode (404 vs timeout vs connection refused) and call out the bad-deploy pattern when 404 is present.

Transient detection suppresses low-count, short-duration, single-pod findings that are normal cluster noise (e.g., 3 readiness probe timeouts on one pod in 12 seconds). The thresholds are configurable in `config.py`.

**5. Correlate** (`correlate.py`): Looks across findings for shared root causes:
- OOMKilling + BackOff on the same service → annotates the crash-loop as OOM-caused
- NodeHasDiskPressure + Evictions on the same node → links evictions to the pressure event, and promotes a transient 1-event NodeHasDiskPressure to non-transient when it triggered mass evictions
- Failed (image-pull) + BackOff (image-pull) on the same service → two facets of one problem

**6. Render** (`output.py`): Produces either a human-readable text report (sorted CRITICAL-first, then WARNING, then by count descending) or structured JSON for programmatic consumption.

### Key Design Decisions

**Why sub-classify by body text?** Kubernetes reuses the same event reason for different root causes. `BackOff` on a pod can mean either "crash-loop" or "image pull retry" — the body is the only way to tell them apart. Similarly, `Failed` covers both image-pull errors and sandbox creation failures. Without body analysis, the tool would conflate unrelated issues.

**Why group evictions by node?** A disk-pressure event on one node can evict pods from five different services across three namespaces. If grouped by service, each appears as a 1-2 event finding below the transient threshold. Grouping by node shows the full impact: "10 pods evicted from node-4 due to DiskPressure" — a much clearer picture for the on-call engineer.

**Why configurable thresholds?** What counts as "transient" depends on the cluster. A 3-event threshold works for the provided scenarios, but a noisier cluster might need 5. All thresholds live in `config.py` so they can be tuned without touching the logic.

**Zero external dependencies at runtime.** The tool uses only the Python standard library. This simplifies deployment (no virtualenv needed), keeps the Docker image small, and eliminates supply-chain risk for a tool that runs in production incident workflows.

### Performance

All six 20,000-record files process in under 100ms each (measured on a standard Linux VM). The pipeline does a single pass through the file with O(n) coalescing using hash-based grouping, so it scales linearly with record count.

## Project Structure

```
k8s-event-triage/
├── Dockerfile
├── Makefile
├── README.md
├── ANALYSIS.md              # Diagnosis for test scenarios 04–06
├── pyproject.toml
├── src/
│   └── k8s_triage/
│       ├── __init__.py
│       ├── __main__.py      # CLI entry point
│       ├── config.py        # All tunable thresholds and tables
│       ├── models.py        # EventRecord, Finding, DiagnosedFinding
│       ├── parser.py        # JSONL parsing
│       ├── filter.py        # Noise filtering
│       ├── coalesce.py      # Event grouping + body sub-classification
│       ├── diagnose.py      # Severity classification + cause analysis
│       ├── correlate.py     # Cross-finding root-cause correlation
│       └── output.py        # Text and JSON renderers
├── tests/
│   ├── conftest.py
│   ├── test_unit.py         # Unit tests for parser, filter, coalesce helpers
│   └── test_scenarios.py    # Integration tests for all 3 provided scenarios
├── test-cases/              # JSONL input files (01–06)
└── output/                  # Raw tool output (text + JSON) for all scenarios
```
