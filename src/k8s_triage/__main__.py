"""
CLI entry point for k8s-triage.

Usage:
    python -m k8s_triage <file.jsonl> [--json]

Exit codes:
    0 — no actionable findings
    1 — CRITICAL findings detected
    2 — WARNING findings only (no CRITICAL)
"""

from __future__ import annotations

import argparse
import sys

from .coalesce import coalesce
from .correlate import correlate
from .diagnose import diagnose
from .filter import is_noise
from .output import render_json, render_text
from .parser import iter_records


def main(argv: list[str] | None = None) -> int:
    """Run the triage pipeline and return an exit code."""
    parser = argparse.ArgumentParser(
        prog="k8s-triage",
        description=("Kubernetes Event Triage: diagnose failures from OTel event logs"),
    )
    parser.add_argument(
        "file",
        help="Path to JSONL file of OTel K8s event log records",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output structured JSON instead of human-readable text",
    )
    args = parser.parse_args(argv)

    # 1. Parse
    records = list(iter_records(args.file))
    total = len(records)
    cluster = next((r.cluster for r in records if r.cluster), "")

    # 2. Filter noise
    interesting = [r for r in records if not is_noise(r)]
    noise_count = total - len(interesting)

    # 3. Coalesce
    findings = coalesce(interesting)

    # 4. Diagnose
    diagnosed = [diagnose(f) for f in findings]

    # 5. Correlate
    diagnosed = correlate(diagnosed)

    # 6. Render
    if args.json:
        print(render_json(diagnosed, total, noise_count, cluster))
    else:
        print(render_text(diagnosed, total, noise_count, cluster))

    # 7. Exit code
    actionable = [f for f in diagnosed if not f.is_transient]
    if not actionable:
        return 0
    if any(f.severity == "CRITICAL" for f in actionable):
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
