"""
JSONL parsing for OTel K8s event log records.

Each line in the input file is one OTel log record emitted by the
k8seventsreceiver.  This module normalises the nested OTel schema into
flat :class:`EventRecord` objects.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime, timezone

from .models import EventRecord


def parse_record(line: str) -> EventRecord | None:
    """Parse a single JSONL line into an EventRecord, or None on error."""
    try:
        raw = json.loads(line)
    except json.JSONDecodeError:
        return None

    attrs = raw.get("attributes") or {}
    res = raw.get("resource") or {}

    return EventRecord(
        timestamp=raw.get("timestamp", ""),
        severity=raw.get("severity_text", "Normal"),
        body=raw.get("body", ""),
        reason=attrs.get("k8s.event.reason", ""),
        namespace=attrs.get("k8s.namespace.name", ""),
        event_count=attrs.get("k8s.event.count", 1),
        object_kind=res.get("k8s.object.kind", ""),
        object_name=res.get("k8s.object.name", ""),
        object_uid=res.get("k8s.object.uid", ""),
        node=res.get("k8s.node.name", ""),
        fieldpath=res.get("k8s.object.fieldpath", ""),
        cluster=res.get("k8s.cluster.name", ""),
    )


def parse_timestamp(ts: str) -> datetime:
    """Parse an ISO-8601 timestamp string to a timezone-aware datetime."""
    normalised = ts.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalised)
    except (ValueError, TypeError):
        return datetime.min.replace(tzinfo=timezone.utc)


def iter_records(path: str) -> Iterator[EventRecord]:
    """Yield EventRecords from a JSONL file, skipping unparseable lines."""
    with open(path) as fh:
        for line in fh:
            stripped = line.strip()
            if not stripped:
                continue
            rec = parse_record(stripped)
            if rec is not None:
                yield rec
