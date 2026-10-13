"""Unit tests for individual modules."""

from __future__ import annotations

import json

from k8s_triage.coalesce import classify_body, derive_service_name
from k8s_triage.filter import is_noise
from k8s_triage.models import EventRecord
from k8s_triage.parser import parse_record, parse_timestamp

# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------


class TestParseRecord:
    def test_valid_record(self):
        line = json.dumps(
            {
                "timestamp": "2024-06-01T10:00:00.000Z",
                "severity_text": "Warning",
                "body": "some body",
                "attributes": {
                    "k8s.event.reason": "BackOff",
                    "k8s.namespace.name": "production",
                    "k8s.event.count": 1,
                },
                "resource": {
                    "k8s.cluster.name": "prod",
                    "k8s.object.kind": "Pod",
                    "k8s.object.name": "app-abc12-xyz99",
                    "k8s.object.uid": "uid-1",
                    "k8s.node.name": "node-1",
                },
            }
        )
        rec = parse_record(line)
        assert rec is not None
        assert rec.reason == "BackOff"
        assert rec.namespace == "production"
        assert rec.object_name == "app-abc12-xyz99"
        assert rec.node == "node-1"

    def test_invalid_json(self):
        assert parse_record("not json") is None

    def test_missing_fields_use_defaults(self):
        rec = parse_record("{}")
        assert rec is not None
        assert rec.reason == ""
        assert rec.severity == "Normal"


class TestParseTimestamp:
    def test_z_suffix(self):
        dt = parse_timestamp("2024-06-01T10:15:23.456Z")
        assert dt.year == 2024
        assert dt.hour == 10

    def test_invalid(self):
        dt = parse_timestamp("not-a-date")
        assert dt.year == 1  # datetime.min


# ---------------------------------------------------------------------------
# filter
# ---------------------------------------------------------------------------


class TestIsNoise:
    def test_normal_lifecycle(self):
        for reason in ("Pulled", "Created", "Started", "Scheduled", "Killing"):
            rec = _make_record(reason=reason)
            assert is_noise(rec), f"{reason} should be noise"

    def test_warning_not_noise(self):
        for reason in ("BackOff", "OOMKilling", "Failed", "Unhealthy"):
            rec = _make_record(reason=reason)
            assert not is_noise(rec), f"{reason} should not be noise"


# ---------------------------------------------------------------------------
# coalesce helpers
# ---------------------------------------------------------------------------


class TestDeriveServiceName:
    def test_pod_name(self):
        assert (
            derive_service_name("checkout-service-7d4f8b9c5-abc12")
            == "checkout-service"
        )

    def test_replicaset_name(self):
        assert derive_service_name("checkout-service-7d4f8b9c5") == "checkout-service"

    def test_node_name(self):
        assert derive_service_name("node-3") == "node-3"

    def test_simple_name(self):
        assert derive_service_name("myapp") == "myapp"


class TestClassifyBody:
    def test_crash_loop_backoff(self):
        assert (
            classify_body("BackOff", "Back-off restarting failed container checkout")
            == "crash-loop-backoff"
        )

    def test_image_pull_backoff(self):
        assert (
            classify_body("BackOff", 'Back-off pulling image "registry/app:v1"')
            == "image-pull-backoff"
        )

    def test_image_pull_failure(self):
        assert classify_body("Failed", "Error: ErrImagePull") == "image-pull-failure"

    def test_readiness_probe(self):
        assert (
            classify_body("Unhealthy", "Readiness probe failed: HTTP 404")
            == "readiness-probe-failure"
        )

    def test_liveness_probe(self):
        assert (
            classify_body("Unhealthy", "Liveness probe failed: connection refused")
            == "liveness-probe-failure"
        )

    def test_disk_pressure_eviction(self):
        assert (
            classify_body("Evicted", "The node had condition: [DiskPressure].")
            == "evicted-disk-pressure"
        )

    def test_memory_pressure_eviction(self):
        assert (
            classify_body("Evicted", "low on resource: memory.")
            == "evicted-memory-pressure"
        )

    def test_scheduling_cpu(self):
        assert (
            classify_body(
                "FailedScheduling",
                "0/6 nodes are available: 6 Insufficient cpu.",
            )
            == "scheduling-cpu"
        )

    def test_scheduling_cpu_memory(self):
        result = classify_body(
            "FailedScheduling",
            "0/6 nodes: 3 Insufficient cpu, 3 Insufficient memory.",
        )
        assert "cpu" in result
        assert "memory" in result


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_record(reason: str = "Pulled", **kwargs) -> EventRecord:
    """Create a minimal EventRecord for testing."""
    defaults = dict(
        timestamp="2024-06-01T10:00:00.000Z",
        severity="Normal",
        body="",
        reason=reason,
        namespace="default",
        event_count=1,
        object_kind="Pod",
        object_name="test-pod-abc12-xyz99",
        object_uid="uid-1",
        node="node-1",
        fieldpath="",
        cluster="test",
    )
    defaults.update(kwargs)
    return EventRecord(**defaults)
