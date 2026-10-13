"""
Noise filter: removes normal Kubernetes lifecycle events.

Events with reasons in :data:`config.NOISE_REASONS` (Pulled, Created,
Started, etc.) are discarded — they represent healthy pod operations and
overwhelm the signal in a busy cluster.
"""

from __future__ import annotations

from .config import NOISE_REASONS
from .models import EventRecord


def is_noise(rec: EventRecord) -> bool:
    """Return True if the event is normal lifecycle noise."""
    return rec.reason in NOISE_REASONS
