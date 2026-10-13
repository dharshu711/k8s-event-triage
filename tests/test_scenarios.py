"""
Integration tests: run the full pipeline on the three provided scenarios.

These tests verify end-to-end correctness: parsing, filtering, coalescing,
diagnosis, correlation, and output.
"""

from __future__ import annotations

import json
import time

from k8s_triage.__main__ import main

from .conftest import scenario_path


def _run(filename: str, json_output: bool = False) -> tuple[str, int]:
    """Run the CLI and capture stdout + exit code."""
    import io
    import sys

    path = scenario_path(filename)
    args = [path]
    if json_output:
        args.append("--json")

    old_stdout = sys.stdout
    sys.stdout = captured = io.StringIO()
    try:
        code = main(args)
    finally:
        sys.stdout = old_stdout

    return captured.getvalue(), code


def _run_json(filename: str) -> tuple[dict, int]:
    stdout, code = _run(filename, json_output=True)
    return json.loads(stdout), code


# =========================================================================
# Scenario 01: Healthy cluster
# =========================================================================


class TestHealthyCluster:
    def test_exit_code_zero(self):
        _, code = _run("01-healthy.jsonl")
        assert code == 0

    def test_no_findings(self):
        data, _ = _run_json("01-healthy.jsonl")
        assert data["summary"]["finding_count"] == 0

    def test_all_records_ingested(self):
        data, _ = _run_json("01-healthy.jsonl")
        assert data["summary"]["total_records"] == 20000

    def test_noise_filtered(self):
        data, _ = _run_json("01-healthy.jsonl")
        assert data["summary"]["noise_filtered"] >= 19990

    def test_transient_warnings_suppressed(self):
        data, _ = _run_json("01-healthy.jsonl")
        assert data["summary"]["transient_suppressed"] >= 1

    def test_no_false_positives(self):
        """Critical acceptance criterion: no false positives on healthy cluster."""
        data, _ = _run_json("01-healthy.jsonl")
        assert len(data["findings"]) == 0


# =========================================================================
# Scenario 02: Memory leak — OOMKilling
# =========================================================================


class TestMemoryLeak:
    def test_exit_code_critical(self):
        _, code = _run("02-memory-leak.jsonl")
        assert code == 1

    def test_identifies_oom_killing(self):
        data, _ = _run_json("02-memory-leak.jsonl")
        oom = [f for f in data["findings"] if f["reason"] == "OOMKilling"]
        assert len(oom) >= 1

    def test_oom_on_recommendation_service(self):
        data, _ = _run_json("02-memory-leak.jsonl")
        oom = [f for f in data["findings"] if f["reason"] == "OOMKilling"]
        assert any(f["service"] == "recommendation-service" for f in oom)

    def test_oom_is_critical(self):
        data, _ = _run_json("02-memory-leak.jsonl")
        oom = [f for f in data["findings"] if f["reason"] == "OOMKilling"]
        assert all(f["severity"] == "CRITICAL" for f in oom)

    def test_crash_loop_correlated_with_oom(self):
        data, _ = _run_json("02-memory-leak.jsonl")
        backoff = [
            f
            for f in data["findings"]
            if f["reason"] == "BackOff" and f["service"] == "recommendation-service"
        ]
        assert len(backoff) >= 1
        assert any(f["correlated_with"] == "OOMKilling" for f in backoff)

    def test_multi_pod_oom(self):
        data, _ = _run_json("02-memory-leak.jsonl")
        oom = next(f for f in data["findings"] if f["reason"] == "OOMKilling")
        assert oom["pod_count"] >= 3

    def test_sustained_pattern(self):
        data, _ = _run_json("02-memory-leak.jsonl")
        oom = next(f for f in data["findings"] if f["reason"] == "OOMKilling")
        assert oom["pattern"] == "sustained"


# =========================================================================
# Scenario 03: Image pull failure
# =========================================================================


class TestImagePullFailure:
    def test_exit_code_critical(self):
        _, code = _run("03-image-pull-failure.jsonl")
        assert code == 1

    def test_identifies_failed_image_pull(self):
        data, _ = _run_json("03-image-pull-failure.jsonl")
        failed = [f for f in data["findings"] if f["sub_class"] == "image-pull-failure"]
        assert len(failed) >= 1

    def test_payment_service_affected(self):
        data, _ = _run_json("03-image-pull-failure.jsonl")
        failed = [f for f in data["findings"] if f["sub_class"] == "image-pull-failure"]
        assert any(f["service"] == "payment-service" for f in failed)

    def test_image_pull_is_critical(self):
        data, _ = _run_json("03-image-pull-failure.jsonl")
        failed = [f for f in data["findings"] if f["sub_class"] == "image-pull-failure"]
        assert all(f["severity"] == "CRITICAL" for f in failed)

    def test_identifies_image_tag(self):
        data, _ = _run_json("03-image-pull-failure.jsonl")
        failed = next(
            f for f in data["findings"] if f["sub_class"] == "image-pull-failure"
        )
        assert "v2.14.0-rc3" in failed["cause"]

    def test_backoff_pulling_detected(self):
        data, _ = _run_json("03-image-pull-failure.jsonl")
        backoff = [
            f for f in data["findings"] if f["sub_class"] == "image-pull-backoff"
        ]
        assert len(backoff) >= 1

    def test_multi_pod_failure(self):
        data, _ = _run_json("03-image-pull-failure.jsonl")
        failed = next(
            f for f in data["findings"] if f["sub_class"] == "image-pull-failure"
        )
        assert failed["pod_count"] >= 2


# =========================================================================
# Performance
# =========================================================================


class TestPerformance:
    def test_processes_within_5_seconds(self, test_cases_dir):
        """Each 20K-record file must process in under 5 seconds."""
        import os

        for filename in os.listdir(test_cases_dir):
            if not filename.endswith(".jsonl"):
                continue
            start = time.time()
            _run(filename)
            elapsed = time.time() - start
            assert elapsed < 5.0, f"{filename} took {elapsed:.1f}s (limit: 5s)"
