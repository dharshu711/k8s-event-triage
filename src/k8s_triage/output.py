"""
Output renderers: human-readable text and structured JSON.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from .config import SUSTAINED_THRESHOLD
from .models import DiagnosedFinding

_SEVERITY_ORDER: dict[str, int] = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _format_duration(seconds: float) -> str:
    """Format a duration in seconds as a human-readable string."""
    if seconds < 60:
        return f"{seconds:.0f}s"
    if seconds < 3600:
        return f"{seconds / 60:.0f}m"
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    return f"{h}h{m}m"


def _format_time(iso: str) -> str:
    """Shorten an ISO timestamp for display."""
    return iso.replace("+00:00", "Z").replace("T", " ")[:19]


def _split_and_sort(
    findings: Sequence[DiagnosedFinding],
) -> tuple[list[DiagnosedFinding], list[DiagnosedFinding]]:
    """Split findings into actionable and transient, sorting actionable."""
    actionable = [f for f in findings if not f.is_transient]
    transient = [f for f in findings if f.is_transient]
    actionable.sort(
        key=lambda f: (_SEVERITY_ORDER.get(f.severity, 9), -f.count),
    )
    return actionable, transient


# ---------------------------------------------------------------------------
# Text output
# ---------------------------------------------------------------------------


def render_text(
    findings: Sequence[DiagnosedFinding],
    total: int,
    noise: int,
    cluster: str,
) -> str:
    """Render a human-readable triage report."""
    actionable, transient = _split_and_sort(findings)

    lines: list[str] = []
    lines.append("=" * 70)
    lines.append("KUBERNETES CLUSTER EVENT TRIAGE")
    if cluster:
        lines.append(f"Cluster: {cluster}")
    lines.append(
        f"Records ingested: {total:,} | "
        f"Filtered as noise: {noise:,} | "
        f"Findings: {len(actionable)}"
    )
    lines.append("=" * 70)

    if not actionable:
        lines.append("")
        lines.append(
            "No issues detected. All warning events are transient or below threshold."
        )
        if transient:
            lines.append("")
            lines.append(
                f"({len(transient)} transient warning(s) suppressed — "
                f"below {SUSTAINED_THRESHOLD}-occurrence threshold)"
            )
            for f in transient:
                lines.append(
                    f"  - {f.reason} on {f.service} ({f.namespace}): "
                    f"{f.count} occurrence(s)"
                )
        lines.append("")
        return "\n".join(lines)

    for f in actionable:
        lines.append("")
        lines.append(f"[{f.severity}] {f.reason} on {f.service} ({f.namespace})")
        lines.append(
            f"  Scope: {f.pod_count} pod(s), {f.count} events over "
            f"{_format_duration(f.duration_s)} "
            f"({_format_time(f.first_seen)} → "
            f"{_format_time(f.last_seen)})"
        )
        if f.nodes:
            lines.append(f"  Nodes: {', '.join(f.nodes)}")
        lines.append(f"  Pattern: {f.pattern}")

        if f.bodies:
            sample = f.bodies[0]
            if len(sample) > 120:
                sample = sample[:117] + "..."
            lines.append(f"  Sample: {sample}")

        lines.append(f"  Likely cause: {f.cause}")
        if f.recommendation:
            lines.append(f"  Suggested action: {f.recommendation}")

    if transient:
        lines.append("")
        lines.append("-" * 70)
        lines.append(f"Suppressed transient warnings ({len(transient)}):")
        for f in transient:
            lines.append(
                f"  - {f.reason} on {f.service} ({f.namespace}): {f.count} event(s)"
            )

    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# JSON output
# ---------------------------------------------------------------------------


def render_json(
    findings: Sequence[DiagnosedFinding],
    total: int,
    noise: int,
    cluster: str,
) -> str:
    """Render findings as structured JSON."""
    actionable, transient = _split_and_sort(findings)

    output = {
        "cluster": cluster,
        "summary": {
            "total_records": total,
            "noise_filtered": noise,
            "finding_count": len(actionable),
            "transient_suppressed": len(transient),
        },
        "findings": [
            {
                "severity": f.severity,
                "reason": f.reason,
                "sub_class": f.sub_class,
                "service": f.service,
                "namespace": f.namespace,
                "pod_count": f.pod_count,
                "event_count": f.count,
                "pattern": f.pattern,
                "first_seen": f.first_seen,
                "last_seen": f.last_seen,
                "duration_s": f.duration_s,
                "nodes": f.nodes,
                "pods": f.pods,
                "cause": f.cause,
                "recommendation": f.recommendation,
                "sample_bodies": f.bodies,
                "correlated_with": f.correlated_with,
            }
            for f in actionable
        ],
        "transient": [
            {
                "reason": f.reason,
                "service": f.service,
                "namespace": f.namespace,
                "count": f.count,
            }
            for f in transient
        ],
    }

    return json.dumps(output, indent=2)
