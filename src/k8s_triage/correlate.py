"""
Cross-finding correlation engine.

A single root cause often manifests as multiple seemingly-unrelated findings.
This module looks for shared dimensions (same service, same node, same time
window) and annotates the connection:

* OOMKilling + BackOff on the same service → crash-loop is caused by OOM.
* NodeHasDiskPressure + Evictions on the same node → evictions are a
  consequence of disk exhaustion.
* Failed (image-pull) + BackOff (image-pull) on the same service → two
  facets of the same image problem.
"""

from __future__ import annotations

from collections import defaultdict

from .models import DiagnosedFinding


def correlate(findings: list[DiagnosedFinding]) -> list[DiagnosedFinding]:
    """Annotate cross-finding correlations in-place and return *findings*."""
    by_service_ns: dict[tuple[str, str], list[DiagnosedFinding]] = defaultdict(list)
    by_node: dict[str, list[DiagnosedFinding]] = defaultdict(list)

    for f in findings:
        by_service_ns[(f.service, f.namespace)].append(f)
        for n in f.nodes:
            by_node[n].append(f)

    _correlate_oom_backoff(by_service_ns)
    _correlate_disk_pressure(findings, by_node)
    _correlate_image_pull(by_service_ns)

    return findings


# ---------------------------------------------------------------------------
# Correlation strategies
# ---------------------------------------------------------------------------


def _correlate_oom_backoff(
    index: dict[tuple[str, str], list[DiagnosedFinding]],
) -> None:
    """Link crash-loop BackOff findings to co-occurring OOMKilling."""
    for _key, group in index.items():
        reasons = {f.reason for f in group}
        if "OOMKilling" not in reasons or "BackOff" not in reasons:
            continue
        for f in group:
            if f.reason == "BackOff" and f.sub_class == "crash-loop-backoff":
                f.correlated_with = "OOMKilling"
                f.cause = (
                    f"{f.cause} NOTE: Co-occurring with OOMKilling on the "
                    f"same service — the crash-loop is caused by OOM kills."
                )


def _correlate_disk_pressure(
    findings: list[DiagnosedFinding],
    by_node: dict[str, list[DiagnosedFinding]],
) -> None:
    """Link evictions to NodeHasDiskPressure on the same node."""
    disk_pressure_nodes: set[str] = {
        f.service for f in findings if f.reason == "NodeHasDiskPressure"
    }

    for node, group in by_node.items():
        reasons = {f.reason for f in group}
        if not ("NodeHasDiskPressure" in reasons or node in disk_pressure_nodes):
            continue
        if "Evicted" not in reasons:
            continue
        for f in group:
            if f.reason == "Evicted":
                f.correlated_with = f"NodeHasDiskPressure on {node}"
                if "disk" not in f.cause.lower():
                    f.cause += f" Correlated with NodeHasDiskPressure on {node}."

    # Promote transient NodeHasDiskPressure if correlated evictions exist
    for f in findings:
        if f.reason != "NodeHasDiskPressure" or not f.is_transient:
            continue
        node_name = f.service
        has_evictions = any(
            g.reason == "Evicted"
            and (node_name in g.nodes or f"node:{node_name}" in g.service)
            for g in findings
        )
        if has_evictions:
            f.is_transient = False
            f.severity = "CRITICAL"
            for g in findings:
                if g.reason == "Evicted" and (
                    node_name in g.nodes or f"node:{node_name}" in g.service
                ):
                    g.is_transient = False


def _correlate_image_pull(
    index: dict[tuple[str, str], list[DiagnosedFinding]],
) -> None:
    """Link image-pull BackOff to image-pull Failed on the same service."""
    for _key, group in index.items():
        subs = {f.sub_class for f in group}
        if "image-pull-failure" not in subs or "image-pull-backoff" not in subs:
            continue
        for f in group:
            if f.sub_class == "image-pull-backoff":
                f.correlated_with = "image-pull-failure"
                f.severity = "CRITICAL"
