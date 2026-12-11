"""Hermetic tests: mock provider, no LLM, temp output folder."""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from creative_pipeline import compliance
from creative_pipeline.compose import compose, cover_crop
from creative_pipeline.models import SUPPORTED_RATIOS, CampaignBrief, load_brand, load_brief
from creative_pipeline.pipeline import ROOT, LegalBlock, RunOptions, run
from creative_pipeline.providers.mock import MockProvider

BRIEF = ROOT / "briefs" / "summer_glow_us.yaml"


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "FIREFLY_CLIENT_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("STORAGE_BACKEND", "local")


def test_brief_requires_two_products():
    data = load_brief(BRIEF).model_dump()
    data["products"] = data["products"][:1]
    with pytest.raises(ValidationError):
        CampaignBrief.model_validate(data)


def test_brief_requires_three_ratios():
    data = load_brief(BRIEF).model_dump()
    data["aspect_ratios"] = ["1:1", "16:9"]
    with pytest.raises(ValidationError):
        CampaignBrief.model_validate(data)


def test_json_brief_loads():
    b = load_brief(ROOT / "briefs" / "summer_glow_ca.json")
    assert b.locales == ["en-CA", "fr-CA"]


def test_cover_crop_exact_size():
    img = Image.new("RGB", (1024, 1024))
    for size in SUPPORTED_RATIOS.values():
        assert cover_crop(img, size).size == size


@pytest.mark.parametrize("ratio", list(SUPPORTED_RATIOS))
def test_compose_passes_brand_checks(ratio):
    brand = load_brand(ROOT / "config" / "brand.yaml")
    hero = MockProvider(brand.primary_colors).generate("sunscreen tube on sand")
    png, layout = compose(hero, ratio, "Bright days start here", "Shop now", brand, ROOT)
    assert Image.open(io.BytesIO(png)).size == SUPPORTED_RATIOS[ratio]
    findings = compliance.brand_checks(png, layout, brand, ROOT)
    assert compliance.rollup(findings) == "pass", [f.to_dict() for f in findings]


def test_long_headline_shrinks_to_fit():
    brand = load_brand(ROOT / "config" / "brand.yaml")
    hero = MockProvider().generate("bottle")
    msg = "A much longer campaign headline that a regional marketer might write for a local market"
    _, layout = compose(hero, "9:16", msg, "Shop", brand, ROOT)
    assert len(layout.headline_lines) <= 3


def test_logo_check_detects_missing_logo():
    brand = load_brand(ROOT / "config" / "brand.yaml")
    png, layout = compose(MockProvider().generate("x"), "1:1", "Hi", "", brand, ROOT)
    img = Image.open(io.BytesIO(png)).convert("RGB")
    x0, y0, x1, y1 = layout.logo_box
    img.paste((255, 0, 255), (x0, y0, x1, y1))  # cover the logo
    assert compliance.check_logo(img, layout, ROOT / brand.logo).status == "fail"


def test_legal_rules_category_and_accents():
    rules = compliance.load_legal_rules(ROOT / "config" / "legal_rules.yaml")
    hits = compliance.legal_check("Waterproof SUNBLOCK", "en-US", "sunscreen", rules)
    assert {f.status for f in hits} == {"fail"}
    assert compliance.legal_check("Waterproof speaker", "en-US", "beverage", rules) == []
    assert compliance.legal_check("Resultado GARANTIZADO", "es-US", "general", rules)[0].status == "warn"
    assert compliance.legal_check("Not a cure-all", "en-US", "general", rules)  # 'cure' as a word


def test_full_run_offline(tmp_path):
    res = run(BRIEF, RunOptions(provider="mock", use_llm=False, output_dir=tmp_path))
    b = res.brief
    assert len(res.creatives) == len(b.products) * len(b.aspect_ratios) * len(b.locales)
    sources = {a["product"]: a["source"] for a in res.assets}
    assert sources["citrus-sparkling-water"] == "input:library"  # reused
    assert sources["daily-spf50-sunscreen"] == "generated"       # created
    for c in res.creatives:
        assert (tmp_path / c["path"]).exists()
        assert c["status"] == "pass"
    # organized by product / ratio
    assert (tmp_path / b.campaign_id / "daily-spf50-sunscreen" / "9x16").is_dir()
    report = json.loads((tmp_path / b.campaign_id / "report.json").read_text())
    assert report["summary"]["creatives"] == len(res.creatives)
    assert (tmp_path / b.campaign_id / "report.html").exists()

    # second run hits the generated-asset cache instead of paying again
    res2 = run(BRIEF, RunOptions(provider="mock", use_llm=False, output_dir=tmp_path))
    assert {a["product"]: a["source"] for a in res2.assets}["daily-spf50-sunscreen"] == "cache"


def test_legal_gate_blocks_before_generation(tmp_path):
    with pytest.raises(LegalBlock):
        run(ROOT / "briefs" / "bad_claims_example.yaml",
            RunOptions(provider="mock", use_llm=False, output_dir=tmp_path))
    assert not (tmp_path / "_asset_cache").exists()  # nothing was generated


def test_model_discovery_picks_newest():
    from creative_pipeline.providers.gemini_provider import pick_imagen_model
    from creative_pipeline.providers.openai_provider import pick_image_model

    ids = ["gpt-4o", "gpt-image-1", "gpt-image-1-mini", "gpt-image-2", "gpt-image-2.5-flare", "gpt-image-2.5-sunburst"]
    assert pick_image_model(ids) == "gpt-image-2.5-sunburst"
    assert pick_image_model(["gpt-4o", "chatgpt-image-latest"]) == "chatgpt-image-latest"
    assert pick_image_model(["gpt-4o"]) is None
    names = ["models/gemini-2.5-flash", "models/imagen-3.0-generate-002",
             "models/imagen-4.0-fast-generate-001", "models/imagen-4.0-generate-001"]
    assert pick_imagen_model(names) == "imagen-4.0-generate-001"


def test_bad_model_fails_fast_without_retry():
    from creative_pipeline.assets import GenerationError, generate_with_retry

    class BadModel(Exception):
        status_code = 400

    class P:
        name, calls = "fake", 0

        def generate(self, prompt):
            P.calls += 1
            raise BadModel("model does not exist")

    with pytest.raises(GenerationError):
        generate_with_retry(P(), "x")
    assert P.calls == 1


def test_cache_hits_even_when_llm_prompt_varies(tmp_path):
    """Cache is keyed on brief inputs, not the (non-deterministic) LLM prompt, and is
    checked before asking for a prompt at all."""
    from creative_pipeline.assets import resolve_hero
    from creative_pipeline.storage import LocalStorage

    brief = load_brief(BRIEF)
    product = brief.products[1]  # no library asset
    storage = LocalStorage(tmp_path)
    provider = MockProvider()
    calls = []

    def varying_prompt(p):
        calls.append(1)
        return f"tube on sand, variation {len(calls)}"

    first = resolve_hero(product, ROOT, tmp_path / "empty_lib", storage, provider, varying_prompt, "basis-A")
    second = resolve_hero(product, ROOT, tmp_path / "empty_lib", storage, provider, varying_prompt, "basis-A")
    assert first.source == "generated" and second.source == "cache"
    assert len(calls) == 1                      # no prompt (LLM) call on a cache hit
    assert second.prompt == first.prompt        # original prompt kept for the report
    other = resolve_hero(product, ROOT, tmp_path / "empty_lib", storage, provider, varying_prompt, "basis-B")
    assert other.source == "generated"          # different market/brief -> new image
