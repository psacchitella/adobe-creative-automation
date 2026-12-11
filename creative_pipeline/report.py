"""Run reporting: structured JSON for machines, an HTML contact sheet for reviewers,
and a plain log file. The JSON is the hook for analytics (join creative IDs to
platform CTR/conversion data later)."""
from __future__ import annotations

import html
import json
import logging
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)

MANUAL_MINUTES_PER_VARIANT = 20  # illustrative assumption for the effort-saved estimate


def setup_console_logging(verbose: bool = False):
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    for noisy in ("httpx", "urllib3", "anthropic", "openai", "google_genai", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def attach_file_logger(path: Path):
    root = logging.getLogger()
    for h in list(root.handlers):
        if isinstance(h, logging.FileHandler):
            root.removeHandler(h)
            h.close()
    fh = logging.FileHandler(path, mode="w", encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    root.addHandler(fh)
    if root.level > logging.INFO or root.level == logging.NOTSET:
        root.setLevel(logging.INFO)


def summarize(result, est_cost: float = 0.0) -> dict:
    statuses = Counter(c["status"] for c in result.creatives)
    sources = Counter(a["source"] for a in result.assets)
    generated = sources.get("generated", 0)
    return {
        "creatives": len(result.creatives),
        "status_counts": dict(statuses),
        "overall_status": result.status if result.creatives else ("blocked" if result.legal else "empty"),
        "asset_sources": dict(sources),
        "images_generated": generated,
        "est_generation_cost_usd": round(generated * est_cost, 2),
        "llm_calls": result.llm_calls,
        "runtime_seconds": result.seconds,
        "est_manual_hours_avoided": round(len(result.creatives) * MANUAL_MINUTES_PER_VARIANT / 60, 1),
        "assumptions": f"manual effort estimate assumes {MANUAL_MINUTES_PER_VARIANT} min per resized/localized variant",
    }


def write(result, campaign_dir: Path, storage, est_cost: float = 0.0) -> str:
    b = result.brief
    data = {
        "campaign_id": b.campaign_id,
        "campaign_name": b.campaign_name,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provider": result.provider,
        "llm_model": result.llm_model,
        "summary": summarize(result, est_cost),
        "copy": result.copy,
        "legal_findings": result.legal,
        "assets": result.assets,
        "creatives": result.creatives,
    }
    storage.put(f"{b.campaign_id}/report.json", json.dumps(data, indent=2, ensure_ascii=False).encode())
    storage.put(f"{b.campaign_id}/report.html", _html(data).encode())
    return str(campaign_dir / "report.html")


BADGE = {"pass": "#1a7f37", "warn": "#9a6700", "fail": "#cf222e"}


def _html(d: dict) -> str:
    e = html.escape
    s = d["summary"]
    prefix = d["campaign_id"] + "/"
    cards_by_product: dict[str, list[str]] = {}
    for c in d["creatives"]:
        rel = c["path"][len(prefix):] if c["path"].startswith(prefix) else c["path"]
        checks = "".join(
            f'<li><span style="color:{BADGE[k["status"]]}">{k["status"]}</span> '
            f'{e(k["check"])}: {e(k["detail"])}</li>' for k in c["checks"]
        )
        cards_by_product.setdefault(c["product_name"], []).append(
            f'<div class="card"><a href="{e(rel)}"><img src="{e(rel)}" loading="lazy"></a>'
            f'<div class="meta"><b>{e(c["ratio"])}</b> &middot; {e(c["locale"])} '
            f'<span class="badge" style="background:{BADGE[c["status"]]}">{c["status"]}</span>'
            f'<div class="small">copy: {e(c["copy_source"])}</div><ul>{checks}</ul></div></div>'
        )
    legal = "".join(
        f'<li><span style="color:{BADGE[f["status"]]}">{f["status"]}</span> {e(f["detail"])}</li>'
        for f in d["legal_findings"]
    ) or "<li>No legal flags</li>"
    assets = "".join(
        f"<tr><td>{e(a['product'])}</td><td>{e(a['source'])}</td><td class='small'>{e(a['location'])}</td></tr>"
        for a in d["assets"]
    )
    sections = "".join(
        f"<h2>{e(name)}</h2><div class='grid'>{''.join(cards)}</div>" for name, cards in cards_by_product.items()
    )
    stats = (
        f"{s['creatives']} creatives &middot; status <b>{e(str(s['overall_status']).upper())}</b> &middot; "
        f"assets {e(json.dumps(s['asset_sources']))} &middot; est. GenAI cost ${s['est_generation_cost_usd']} "
        f"&middot; {s['runtime_seconds']}s &middot; provider {e(d['provider'] or '-')} &middot; "
        f"LLM {e(d['llm_model'] or 'off')} ({s['llm_calls']} calls)"
    )
    return f"""<!doctype html><html><head><meta charset="utf-8">
<title>{e(d['campaign_id'])} creative report</title>
<style>
body{{font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;margin:24px;color:#1f2328;background:#f6f8fa}}
h1{{margin:0 0 4px}} .sub{{color:#57606a;margin-bottom:16px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px}}
.card{{background:#fff;border:1px solid #d0d7de;border-radius:10px;overflow:hidden}}
.card img{{width:100%;height:260px;object-fit:contain;background:#eaeef2;display:block}}
.meta{{padding:10px 12px;font-size:13px}} .meta ul{{padding-left:16px;margin:6px 0 0}}
.badge{{color:#fff;border-radius:10px;padding:1px 8px;font-size:11px;margin-left:6px}}
.small{{color:#57606a;font-size:12px}} table{{border-collapse:collapse;background:#fff}}
td{{border:1px solid #d0d7de;padding:4px 8px;font-size:13px}} .box{{background:#fff;border:1px solid #d0d7de;border-radius:10px;padding:8px 16px;margin-bottom:16px}}
</style></head><body>
<h1>{e(d['campaign_name'] or d['campaign_id'])}</h1>
<div class="sub">{stats}<br>generated {e(d['generated_at'])}</div>
<div class="box"><h3>Legal review</h3><ul>{legal}</ul></div>
<div class="box"><h3>Hero assets</h3><table><tr><td><b>product</b></td><td><b>source</b></td><td><b>location</b></td></tr>{assets}</table></div>
{sections}
</body></html>"""
