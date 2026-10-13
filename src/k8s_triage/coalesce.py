"""
Event coalescing: groups independent OTel log records into findings.

In the OTel model each event *occurrence* is its own log record.  This
module groups them by a composite key (service, namespace, reason,
sub-classification) and computes aggregate statistics (count, time range,
affected pods, body signatures) that the diagnosis engine can work with.

Node-scoped events (Evicted due to DiskPressure, NodeHasDiskPressure,
NodeNotReady) are grouped by *node* rather than by service, because the
root cause is the node itself.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from .config import MAX_SAMPLE_BODIES
from .models import EventRecord, Finding
from .parser import parse_timestamp

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Pre-compiled regexes for service-name extraction
_POD_RE = re.compile(r"^(.+)-[a-f0-9]{8,10}-[a-z0-9]{5}$")
_RS_RE = re.compile(r"^(.+)-[a-f0-9]{8,10}$")


def derive_service_name(object_name: str) -> str:
    """
    Extract the deployment/service name from a K8s object name.

    Pod names follow ``<deploy>-<rs-hash>-<pod-hash>``.
    ReplicaSet names follow ``<deploy>-<rs-hash>``.
    Everything else (e.g. node names) is returned as-is.
    """
    m = _POD_RE.match(object_name)
    if m:
        return m.group(1)
    m = _RS_RE.match(object_name)
    if m:
        return m.group(1)
    return object_name


def classify_body(reason: str, body: str) -> str:
    """
    Sub-classify an event by its body text.

    This distinguishes image-pull BackOff from crash-loop BackOff,
    readiness from liveness probe failures, disk-pressure from
    memory-pressure evictions, and so on.
    """
    bl = body.lower()

    if reason == "BackOff":
        if "pulling image" in bl or "imagepullbackoff" in bl:
            return "image-pull-backoff"
        return "crash-loop-backoff"

    if reason == "Failed":
        if any(
            s in bl
            for s in (
                "errimagepull",
                "imagepullbackoff",
                "failed to pull image",
                "image",
                "manifest",
            )
        ):
            return "image-pull-failure"
        if "sandbox" in bl:
            return "pod-sandbox-failure"
        return "container-failure"

    if reason == "Unhealthy":
        if "liveness" in bl:
            return "liveness-probe-failure"
        if "readiness" in bl:
            return "readiness-probe-failure"
        if "startup" in bl:
            return "startup-probe-failure"
        return "probe-failure"

    if reason == "Evicted":
        if "diskpressure" in bl:
            return "evicted-disk-pressure"
        if "memory" in bl:
            return "evicted-memory-pressure"
        return "evicted"

    if reason == "FailedScheduling":
        constraints: list[str] = []
        if "insufficient cpu" in bl:
            constraints.append("cpu")
        if "insufficient memory" in bl:
            constraints.append("memory")
        if "taint" in bl:
            constraints.append("taints")
        if constraints:
            return f"scheduling-{'+'.join(constraints)}"
        return "scheduling-failure"

    return reason.lower()


# ---------------------------------------------------------------------------
# Body-signature extraction (scanned from every record, not just samples)
# ---------------------------------------------------------------------------

_SIGNATURE_PATTERNS: list[tuple[str, str]] = [
    ("404", "HTTP 404"),
    ("connection refused", "connection refused"),
    ("deadline exceeded", "timeout"),
    ("liveness", "liveness"),
    ("readiness", "readiness"),
]


def _extract_signatures(body: str) -> set[str]:
    """Return body signatures that appear in *body*."""
    bl = body.lower()
    return {sig for pattern, sig in _SIGNATURE_PATTERNS if pattern in bl}


# ---------------------------------------------------------------------------
# Group-key computation
# ---------------------------------------------------------------------------


def _group_key(rec: EventRecord) -> tuple[str, str, str, str]:
    """
    Build the coalescing key for a record.

    Node-level events group by node (across namespaces) so that a single
    finding captures the full scope of a node problem.
    """
    reason = rec.reason
    sub = classify_body(reason, rec.body)

    if reason in ("NodeHasDiskPressure", "NodeNotReady"):
        return (rec.object_name, rec.namespace, reason, sub)

    if reason == "Evicted" and sub == "evicted-disk-pressure" and rec.node:
        return (f"node:{rec.node}", "*", reason, sub)

    service = derive_service_name(rec.object_name)
    return (service, rec.namespace, reason, sub)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def coalesce(records: Sequence[EventRecord]) -> list[Finding]:
    """
    Group *records* into :class:`Finding` objects.

    Each finding aggregates all records that share the same coalescing key.
    """
    groups: dict[tuple[str, str, str, str], dict[str, Any]] = defaultdict(
        lambda: {
            "pods": set(),
            "nodes": set(),
            "namespaces": set(),
            "bodies": set(),
            "body_signatures": set(),
            "timestamps": list[datetime](),
            "count": 0,
        }
    )

    for rec in records:
        key = _group_key(rec)
        g = groups[key]
        g["pods"].add(rec.object_name)
        if rec.node:
            g["nodes"].add(rec.node)
        g["namespaces"].add(rec.namespace)
        g["bodies"].add(rec.body[:200])
        g["timestamps"].append(parse_timestamp(rec.timestamp))
        g["body_signatures"].update(_extract_signatures(rec.body))
        g["count"] += 1

    findings: list[Finding] = []
    for (service, namespace, reason, sub_class), g in groups.items():
        ts_sorted = sorted(g["timestamps"])
        first, last = ts_sorted[0], ts_sorted[-1]

        ns_display = (
            ", ".join(sorted(g["namespaces"])) if namespace == "*" else namespace
        )

        findings.append(
            Finding(
                service=service,
                namespace=ns_display,
                reason=reason,
                sub_class=sub_class,
                count=g["count"],
                pod_count=len(g["pods"]),
                pods=sorted(g["pods"]),
                nodes=sorted(g["nodes"]),
                first_seen=first,
                last_seen=last,
                duration_s=(last - first).total_seconds(),
                bodies=sorted(g["bodies"])[:MAX_SAMPLE_BODIES],
                body_signatures=sorted(g["body_signatures"]),
            )
        )

    return findings
