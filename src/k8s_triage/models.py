"""
Data models for the triage pipeline.

Uses dataclasses for clarity and type safety.  Every stage of the pipeline
(parse → filter → coalesce → diagnose → correlate → render) passes typed
objects rather than bare dicts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True, slots=True)
class EventRecord:
    """A single normalised OTel K8s event log record."""

    timestamp: str
    severity: str
    body: str
    reason: str
    namespace: str
    event_count: int
    object_kind: str
    object_name: str
    object_uid: str
    node: str
    fieldpath: str
    cluster: str


@dataclass
class Finding:
    """A coalesced group of related events, before diagnosis."""

    service: str
    namespace: str
    reason: str
    sub_class: str
    count: int
    pod_count: int
    pods: list[str]
    nodes: list[str]
    first_seen: datetime
    last_seen: datetime
    duration_s: float
    bodies: list[str]
    body_signatures: list[str]


@dataclass
class DiagnosedFinding:
    """A finding after severity classification and cause analysis."""

    # Inherited from Finding
    service: str
    namespace: str
    reason: str
    sub_class: str
    count: int
    pod_count: int
    pods: list[str]
    nodes: list[str]
    first_seen: str  # ISO format for serialization
    last_seen: str
    duration_s: float
    bodies: list[str]
    body_signatures: list[str]

    # Added by diagnosis
    severity: str = "INFO"
    pattern: str = "unknown"
    cause: str = ""
    recommendation: str = ""
    is_transient: bool = False
    correlated_with: str | None = field(default=None)

    @classmethod
    def from_finding(cls, f: Finding, **kwargs: object) -> DiagnosedFinding:
        """Create a DiagnosedFinding from a Finding plus diagnosis fields."""
        return cls(
            service=f.service,
            namespace=f.namespace,
            reason=f.reason,
            sub_class=f.sub_class,
            count=f.count,
            pod_count=f.pod_count,
            pods=f.pods,
            nodes=f.nodes,
            first_seen=f.first_seen.isoformat(),
            last_seen=f.last_seen.isoformat(),
            duration_s=f.duration_s,
            bodies=f.bodies,
            body_signatures=f.body_signatures,
            **kwargs,  # type: ignore[arg-type]
        )
