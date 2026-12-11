"""Orchestration: brief -> copy -> legal gate -> heroes -> compose -> QA -> report."""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import compliance, report
from .assets import resolve_hero
from .compose import compose
from .llm import Copywriter
from .models import CampaignBrief, load_brand, load_brief
from .providers import make_provider
from .storage import make_storage

log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]


class LegalBlock(Exception):
    def __init__(self, findings):
        self.findings = findings
        super().__init__("; ".join(f.detail for f in findings))


@dataclass
class RunOptions:
    provider: str | None = None
    use_llm: bool = True
    vision_qa: bool = False
    output_dir: Path = ROOT / "output"
    allow_legal_flags: bool = False
    workers: int = 4


@dataclass
class RunResult:
    brief: CampaignBrief
    creatives: list[dict] = field(default_factory=list)
    assets: list[dict] = field(default_factory=list)
    legal: list[dict] = field(default_factory=list)
    copy: dict = field(default_factory=dict)
    provider: str = ""
    llm_model: str | None = None
    llm_calls: int = 0
    seconds: float = 0.0
    report_path: str = ""

    @property
    def status(self) -> str:
        statuses = {c["status"] for c in self.creatives}
        return "fail" if "fail" in statuses else "warn" if "warn" in statuses else "pass"


def _cache_basis(brief, product, brand, llm: bool) -> str:
    """Everything that should yield the same hero image. Excludes copy and locales,
    which never appear in the image, so other markets reuse the same hero."""
    return "|".join([
        product.model_dump_json(exclude={"hero_image"}),
        brief.target_region, brief.target_audience, brief.campaign_message,
        ",".join(brand.primary_colors), f"llm={llm}",
    ])


def run(brief_path: str | Path | CampaignBrief, opts: RunOptions) -> RunResult:
    """Run one campaign. Accepts a brief file path (CLI) or a validated brief (UI)."""
    t0 = time.time()
    brief = brief_path if isinstance(brief_path, CampaignBrief) else load_brief(brief_path)
    brand = load_brand(ROOT / brief.brand)
    campaign_dir = Path(opts.output_dir) / brief.campaign_id
    campaign_dir.mkdir(parents=True, exist_ok=True)
    report.attach_file_logger(campaign_dir / "run.log")
    log.info("=== Campaign %s | %d products | %s | locales %s ===",
             brief.campaign_id, len(brief.products), brief.aspect_ratios, brief.locales)

    storage = make_storage(opts.output_dir)
    writer = Copywriter(enabled=opts.use_llm)
    result = RunResult(brief=brief, llm_model=writer.model if writer.enabled else None)

    # 1. Copy per locale (human-approved > Claude transcreation > English fallback)
    copy = {loc: writer.localize(brief, brand, loc) for loc in brief.locales}
    result.copy = copy

    # 2. Legal gate BEFORE spending on generation
    rules = compliance.load_legal_rules(ROOT / "config" / "legal_rules.yaml")
    legal: list[compliance.Finding] = []
    categories = {p.category for p in brief.products}
    for loc, c in copy.items():
        text = f"{c['message']} {c['cta']}"
        for cat in categories:
            legal += compliance.legal_check(text, loc, cat, rules)
        for issue in writer.legal_review(text, loc, ", ".join(sorted(categories))):
            sev = "fail" if issue.get("severity") == "block" else "warn"
            legal.append(compliance.Finding("legal:llm_review", sev,
                                            f"'{issue.get('term')}' ({loc}): {issue.get('reason')}"))
    # Machine-translated copy must stay headline-sized, or it will not fit the layout
    src_words = len(brief.campaign_message.split())
    for loc, c in copy.items():
        n = len(c["message"].split())
        if c["source"] == "claude" and n > src_words * 1.6 + 2:
            legal.append(compliance.Finding(
                "copy:length", "warn", f"{loc} headline is {n} words vs {src_words} in the brief; review before use"))
    # de-duplicate (same term can hit for several categories)
    legal = list({(f.check, f.detail): f for f in legal}.values())
    result.legal = [f.to_dict() for f in legal]
    for f in legal:
        (log.error if f.status == "fail" else log.warning)("LEGAL %s: %s", f.status.upper(), f.detail)
    blocking = [f for f in legal if f.status == "fail"]
    if blocking and not opts.allow_legal_flags:
        report.write(result, campaign_dir, storage)
        raise LegalBlock(blocking)

    # 3. Resolve hero assets (reuse first, generate in parallel when missing)
    provider = make_provider(opts.provider, brand.primary_colors)
    result.provider = provider.name
    with ThreadPoolExecutor(max_workers=opts.workers) as ex:
        heroes = list(ex.map(
            lambda p: resolve_hero(p, ROOT, ROOT / "assets" / "products", storage, provider,
                                   lambda prod: writer.image_prompt(brief, prod, brand),
                                   cache_basis=_cache_basis(brief, p, brand, writer.enabled)),
            brief.products,
        ))
    for h in heroes:
        result.assets.append({"product": h.product_id, "source": h.source, "location": h.location,
                              "prompt": h.prompt, "seconds": round(h.seconds, 2)})

    # 4. Compose every product x ratio x locale, then verify the pixels
    jobs = []
    for product, hero in zip(brief.products, heroes):
        for ratio in brief.aspect_ratios:
            rslug = ratio.replace(":", "x")
            for loc in brief.locales:
                c = copy[loc]
                png, layout = compose(hero.png, ratio, c["message"], c["cta"], brand, ROOT)
                findings = compliance.brand_checks(png, layout, brand, ROOT)
                key = f"{brief.campaign_id}/{product.id}/{rslug}/{brief.campaign_id}_{product.id}_{rslug}_{loc}.png"
                jobs.append((product, ratio, loc, c, png, findings, key))

    # 5. Optional Claude vision QA, run concurrently (network-bound, one call per creative)
    if opts.vision_qa and writer.enabled:
        log.info("Claude vision QA on %d creatives (%d in parallel)", len(jobs), opts.workers)
        with ThreadPoolExecutor(max_workers=opts.workers) as ex:
            reviews = list(ex.map(lambda j: writer.vision_review(j[4], brand, j[3]["message"]), jobs))
        for job, v in zip(jobs, reviews):
            if v is None:
                job[5].append(compliance.Finding("qa:claude_vision", "warn", "review unavailable"))
                continue
            ok = v.get("logo_visible") and v.get("headline_legible") and v.get("on_brand")
            job[5].append(compliance.Finding(
                "qa:claude_vision", "pass" if ok else "warn",
                f"score {v.get('score')}/10" + ("; " + "; ".join(v.get("issues", [])[:3]) if v.get("issues") else "")))

    for product, ratio, loc, c, png, findings, key in jobs:
        uri = storage.put(key, png)
        status = compliance.rollup(findings)
        log.info("%-5s %s", status.upper(), key)
        result.creatives.append({
            "product": product.id, "product_name": product.name, "ratio": ratio,
            "locale": loc, "path": key, "uri": uri, "status": status,
            "headline": c["message"], "copy_source": c["source"],
            "checks": [f.to_dict() for f in findings],
        })

    result.llm_calls = writer.calls
    result.seconds = round(time.time() - t0, 2)
    result.report_path = report.write(result, campaign_dir, storage, est_cost=provider.est_cost_per_image)
    log.info("Done in %.1fs: %d creatives, status %s. Report: %s",
             result.seconds, len(result.creatives), result.status.upper(), result.report_path)
    return result
