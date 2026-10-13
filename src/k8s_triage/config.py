"""
Configuration constants for the triage engine.

All tunable thresholds and classification tables live here so they can be
adjusted without touching the diagnosis logic.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Noise filter: event reasons that represent normal pod lifecycle
# ---------------------------------------------------------------------------
NOISE_REASONS: frozenset[str] = frozenset(
    {
        "Pulled",
        "Pulling",
        "Created",
        "Started",
        "Scheduled",
        "Killing",
        "SuccessfulCreate",
        "SuccessfulDelete",
        "ScalingReplicaSet",
        "NoPods",
    }
)

# ---------------------------------------------------------------------------
# Default severity by reason (refined at diagnosis time by context)
# ---------------------------------------------------------------------------
REASON_SEVERITY: dict[str, str] = {
    "BackOff": "CRITICAL",
    "Failed": "CRITICAL",
    "FailedCreatePodSandbox": "CRITICAL",
    "OOMKilling": "CRITICAL",
    "NodeNotReady": "CRITICAL",
    "NodeHasDiskPressure": "CRITICAL",
    "FailedScheduling": "WARNING",
    "Unhealthy": "WARNING",
    "FailedMount": "WARNING",
    "Evicted": "WARNING",
}

# ---------------------------------------------------------------------------
# Transient-detection thresholds
# ---------------------------------------------------------------------------

# Minimum total occurrences to surface a finding
SUSTAINED_THRESHOLD: int = 3

# If a finding has fewer than this many events, spans less than this many
# seconds, and affects at most one pod, treat it as a transient blip.
TRANSIENT_MAX_EVENTS: int = 5
TRANSIENT_MAX_DURATION_S: float = 120.0
TRANSIENT_MAX_PODS: int = 1

# ---------------------------------------------------------------------------
# Pattern-classification thresholds
# ---------------------------------------------------------------------------

# A finding is "sustained" if it exceeds both of these
SUSTAINED_DURATION_S: float = 300.0
SUSTAINED_MIN_EVENTS: int = 5

# A finding is "recurring" if it exceeds both of these (but not sustained)
RECURRING_DURATION_S: float = 60.0
RECURRING_MIN_EVENTS: int = 3

# ---------------------------------------------------------------------------
# Diagnosis escalation thresholds
# ---------------------------------------------------------------------------

# FailedScheduling escalates to CRITICAL above these
SCHEDULING_CRITICAL_EVENTS: int = 10
SCHEDULING_CRITICAL_PODS: int = 3

# Readiness-probe findings escalate to CRITICAL above this
READINESS_CRITICAL_EVENTS: int = 20

# Disk-pressure eviction escalates to CRITICAL above this
EVICTION_CRITICAL_EVENTS: int = 5

# Max sample bodies retained per coalesced group
MAX_SAMPLE_BODIES: int = 5
