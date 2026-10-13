"""
Diagnosis engine: classifies severity and produces human-readable causes.

Each :class:`Finding` is transformed into a :class:`DiagnosedFinding` with
a severity level, pattern classification, likely-cause narrative, and
suggested remediation.  Thresholds are pulled from :mod:`config`.
"""

from __future__ import annotations

import re

from .config import (
    EVICTION_CRITICAL_EVENTS,
    READINESS_CRITICAL_EVENTS,
    REASON_SEVERITY,
    RECURRING_DURATION_S,
    RECURRING_MIN_EVENTS,
    SCHEDULING_CRITICAL_EVENTS,
    SCHEDULING_CRITICAL_PODS,
    SUSTAINED_DURATION_S,
    SUSTAINED_MIN_EVENTS,
    SUSTAINED_THRESHOLD,
    TRANSIENT_MAX_DURATION_S,
    TRANSIENT_MAX_EVENTS,
    TRANSIENT_MAX_PODS,
)
from .models import DiagnosedFinding, Finding


def _classify_pattern(count: int, duration_s: float) -> str:
    """Classify the temporal pattern of a finding."""
    if duration_s > SUSTAINED_DURATION_S and count >= SUSTAINED_MIN_EVENTS:
        return "sustained"
    if duration_s > RECURRING_DURATION_S and count >= RECURRING_MIN_EVENTS:
        return "recurring"
    if count <= 2:
        return "transient"
    return "brief-burst"


def _is_transient(count: int, duration_s: float, pod_count: int) -> bool:
    """Decide whether a finding is a transient blip that should be suppressed."""
    if count < SUSTAINED_THRESHOLD:
        return True
    return bool(
        count < TRANSIENT_MAX_EVENTS
        and duration_s < TRANSIENT_MAX_DURATION_S
        and pod_count <= TRANSIENT_MAX_PODS
    )


def diagnose(finding: Finding) -> DiagnosedFinding:
    """Classify severity and produce a diagnosis for *finding*."""
    reason = finding.reason
    sub = finding.sub_class
    count = finding.count
    pod_count = finding.pod_count
    dur = finding.duration_s
    bodies = finding.bodies
    nodes = finding.nodes

    severity = REASON_SEVERITY.get(reason, "INFO")
    pattern = _classify_pattern(count, dur)
    cause = ""
    recommendation = ""

    # ── OOMKilling ──────────────────────────────────────────────────────
    if reason == "OOMKilling":
        severity = "CRITICAL"
        if count >= SUSTAINED_THRESHOLD:
            pattern = "sustained"
        cause = (
            f"Container is being OOM-killed repeatedly ({count} kills across "
            f"{pod_count} pod(s)). Memory usage exceeds the configured limit. "
            f"This is consistent with a memory leak or undersized memory limits."
        )
        recommendation = (
            "Check container memory limits vs actual usage. Profile for memory "
            "leaks. Consider increasing limits as a short-term mitigation."
        )

    # ── Crash-loop BackOff ──────────────────────────────────────────────
    elif sub == "crash-loop-backoff":
        severity = "CRITICAL"
        cause = (
            f"Container is crash-looping ({count} BackOff events across "
            f"{pod_count} pod(s)). The container starts and immediately exits."
        )
        recommendation = (
            "Check container logs for crash reason. If co-occurring with "
            "OOMKilling, address the memory issue first."
        )

    # ── Image-pull BackOff ──────────────────────────────────────────────
    elif sub == "image-pull-backoff":
        severity = "CRITICAL"
        cause = (
            f"Image pull is failing repeatedly ({count} events across "
            f"{pod_count} pod(s)). The kubelet cannot pull the container image."
        )
        recommendation = (
            "Verify the image tag exists in the registry. Check registry "
            "credentials and network connectivity."
        )

    # ── Image-pull failure (Failed reason) ──────────────────────────────
    elif sub == "image-pull-failure":
        severity = "CRITICAL"
        image = "unknown"
        for b in bodies:
            m = re.search(r'"([^"]+)"', b)
            if m:
                image = m.group(1)
                break
        cause = (
            f"Image pull failed for '{image}' ({count} events across "
            f"{pod_count} pod(s)). The referenced image tag likely does not "
            f"exist in the registry."
        )
        recommendation = (
            "Verify the image tag exists. Check if a recent deployment "
            "referenced a non-existent tag. Roll back to the last known-good "
            "image."
        )

    # ── FailedScheduling ────────────────────────────────────────────────
    elif reason == "FailedScheduling":
        severity = "WARNING"
        constraints_set: set[str] = set()
        for b in bodies:
            bl = b.lower()
            if "insufficient cpu" in bl:
                constraints_set.add("CPU")
            if "insufficient memory" in bl:
                constraints_set.add("memory")
            if "taint" in bl:
                constraints_set.add("taints")
        constraint_str = ", ".join(sorted(constraints_set)) or "resource constraints"

        node_match = re.search(
            r"0/(\d+) nodes are available",
            bodies[0] if bodies else "",
        )
        total_nodes = node_match.group(1) if node_match else "N"

        if (
            count >= SCHEDULING_CRITICAL_EVENTS
            and pod_count >= SCHEDULING_CRITICAL_PODS
        ):
            severity = "CRITICAL"
            pattern = "sustained"
            cause = (
                f"Cluster capacity exhaustion: {pod_count} pod(s) cannot be "
                f"scheduled. 0/{total_nodes} nodes have sufficient "
                f"{constraint_str}. {count} scheduling failures over the "
                f"observation window."
            )
        else:
            cause = (
                f"{pod_count} pod(s) cannot be scheduled due to "
                f"{constraint_str}. 0/{total_nodes} nodes are available."
            )
        recommendation = (
            "Scale up the cluster or free resources. Check for pods with "
            "excessive resource requests. Consider enabling cluster autoscaler."
        )

    # ── Readiness probe failure ─────────────────────────────────────────
    elif sub == "readiness-probe-failure":
        if count >= 10 and pod_count >= 2:
            pattern = "sustained"
        sigs = finding.body_signatures
        probe_details = [
            s for s in sigs if s in ("HTTP 404", "connection refused", "timeout")
        ]
        detail_str = ", ".join(probe_details) if probe_details else "failing"

        cause = (
            f"Readiness probes failing on {pod_count} pod(s) ({count} events). "
            f"Probe responses: {detail_str}. Pods will be removed from "
            f"service endpoints."
        )
        if "HTTP 404" in probe_details:
            cause += (
                " HTTP 404 suggests the health-check endpoint path changed or "
                "is misconfigured (possibly a bad deploy that moved/renamed "
                "the endpoint)."
            )
        recommendation = (
            "Check if a recent deployment changed the health-check endpoint "
            "path. Verify the application is listening on the expected port "
            "and path."
        )
        if count >= READINESS_CRITICAL_EVENTS:
            severity = "CRITICAL"

    # ── Liveness probe failure ──────────────────────────────────────────
    elif sub == "liveness-probe-failure":
        severity = "WARNING"
        cause = (
            f"Liveness probes failing on {pod_count} pod(s) ({count} events). "
            f"Kubelet will restart containers that fail liveness checks."
        )
        recommendation = (
            "Check application health. Liveness failures trigger restarts — "
            "look for upstream dependency issues or resource starvation."
        )

    # ── Evicted ─────────────────────────────────────────────────────────
    elif reason == "Evicted":
        if sub == "evicted-disk-pressure":
            severity = "WARNING"
            cause = (
                f"{pod_count} pod(s) evicted due to node DiskPressure "
                f"({count} events). Nodes affected: "
                f"{', '.join(nodes) if nodes else 'unknown'}."
            )
            if count >= EVICTION_CRITICAL_EVENTS:
                severity = "CRITICAL"
                cause += " Mass eviction indicates a node-level disk exhaustion event."
            recommendation = (
                "Check disk usage on affected node(s). Clean up unused images, "
                "logs, and ephemeral storage. Consider expanding node disk."
            )
        elif sub == "evicted-memory-pressure":
            cause = (
                f"{pod_count} pod(s) evicted due to memory pressure on "
                f"{', '.join(nodes) if nodes else 'unknown node'}."
            )
            recommendation = (
                "Review memory requests/limits for pods on the affected node."
            )
        else:
            cause = f"{pod_count} pod(s) evicted ({count} events)."
            recommendation = "Check node conditions for the eviction cause."

    # ── NodeHasDiskPressure ─────────────────────────────────────────────
    elif reason == "NodeHasDiskPressure":
        severity = "CRITICAL"
        cause = (
            f"Node {finding.service} is reporting DiskPressure condition. "
            f"Pods will be evicted until disk is freed."
        )
        recommendation = (
            "Immediate action: free disk on the node. Check for runaway log "
            "files, large images, or ephemeral storage abuse."
        )

    # ── NodeNotReady ────────────────────────────────────────────────────
    elif reason == "NodeNotReady":
        severity = "CRITICAL"
        cause = (
            f"Node {finding.service} is NotReady ({count} events). "
            f"The node is unavailable for scheduling and running pods."
        )
        recommendation = (
            "Check node status: kubelet health, network connectivity, "
            "system resources. May need to drain and investigate."
        )

    # ── FailedMount ─────────────────────────────────────────────────────
    elif reason == "FailedMount":
        severity = "WARNING"
        vol_info = ""
        for b in bodies:
            m = re.search(r'volume "([^"]+)"', b)
            if m:
                vol_info = m.group(1)
                break
            m = re.search(r'configmap "([^"]+)"', b)
            if m:
                vol_info = f"configmap '{m.group(1)}'"
                break
        cause = (
            f"Volume mount failed on {pod_count} pod(s) ({count} events). "
            f"{'Volume: ' + vol_info + '. ' if vol_info else ''}"
            f"Pod cannot start until the volume is available."
        )
        recommendation = (
            "Check that the referenced ConfigMap/Secret/PV exists. "
            "Verify the volume name matches what the deployment expects."
        )

    # ── Catch-all ───────────────────────────────────────────────────────
    else:
        cause = f"{reason} event on {pod_count} pod(s), {count} occurrences."
        recommendation = f"Investigate {reason} events on the affected resource."

    transient = _is_transient(count, dur, pod_count)

    return DiagnosedFinding.from_finding(
        finding,
        severity=severity,
        pattern=pattern,
        cause=cause,
        recommendation=recommendation,
        is_transient=transient,
    )
