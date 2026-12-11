"""Approval workflow and export, shared by the UI (and usable from scripts).

Decisions live next to the run's report in approvals.json, keyed by creative path:
    {"<campaign>/<product>/<ratio>/<file>.png": {"decision": "approved", "at": "..."}}

Keeping decisions out of report.json means a rerun regenerates the report without
wiping a reviewer's work; decisions for creatives that no longer exist are ignored.
"""
from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

DECISIONS = ("approved", "rejected")


def list_campaigns(output_root: Path) -> list[str]:
    if not output_root.is_dir():
        return []
    return sorted(p.name for p in output_root.iterdir() if (p / "report.json").exists())


def load_report(output_root: Path, campaign_id: str) -> dict:
    return json.loads((output_root / campaign_id / "report.json").read_text(encoding="utf-8"))


def load_decisions(output_root: Path, campaign_id: str) -> dict:
    p = output_root / campaign_id / "approvals.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def set_decision(output_root: Path, campaign_id: str, creative_path: str, decision: str | None) -> dict:
    """Record approved/rejected for one creative; None clears it."""
    if decision is not None and decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS} or None")
    decisions = load_decisions(output_root, campaign_id)
    if decision is None:
        decisions.pop(creative_path, None)
    else:
        decisions[creative_path] = {
            "decision": decision,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    p = output_root / campaign_id / "approvals.json"
    p.write_text(json.dumps(decisions, indent=2), encoding="utf-8")
    return decisions


def build_export_zip(output_root: Path, campaign_id: str, only_approved: bool = True) -> tuple[bytes, int]:
    """ZIP of creatives in <product>/<ratio>/ folders plus manifest.json.

    Returns (zip_bytes, number_of_creatives).
    """
    report = load_report(output_root, campaign_id)
    decisions = load_decisions(output_root, campaign_id)
    prefix = campaign_id + "/"
    chosen = [
        c for c in report["creatives"]
        if not only_approved or decisions.get(c["path"], {}).get("decision") == "approved"
    ]
    manifest = {
        "campaign_id": campaign_id,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "filter": "approved" if only_approved else "all",
        "provider": report.get("provider"),
        "creatives": [
            {
                "file": c["path"][len(prefix):] if c["path"].startswith(prefix) else c["path"],
                "product": c["product"], "ratio": c["ratio"], "locale": c["locale"],
                "qa_status": c["status"], "copy_source": c["copy_source"],
                "decision": decisions.get(c["path"], {}).get("decision"),
                "checks": c["checks"],
            }
            for c in chosen
        ],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
        for c, m in zip(chosen, manifest["creatives"]):
            z.write(output_root / c["path"], m["file"])
    return buf.getvalue(), len(chosen)
