"""Approval workflow and export."""
import io
import json
import zipfile

import pytest

from creative_pipeline import review
from creative_pipeline.pipeline import ROOT, RunOptions, run


@pytest.fixture
def done_run(tmp_path, monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "FIREFLY_CLIENT_ID"):
        monkeypatch.delenv(k, raising=False)
    res = run(ROOT / "briefs" / "summer_glow_us.yaml", RunOptions(provider="mock", use_llm=False, output_dir=tmp_path))
    return tmp_path, res.brief.campaign_id, res.creatives


def test_decisions_persist_and_clear(done_run):
    out, cid, creatives = done_run
    p = creatives[0]["path"]
    review.set_decision(out, cid, p, "approved")
    assert review.load_decisions(out, cid)[p]["decision"] == "approved"
    review.set_decision(out, cid, p, "rejected")
    assert review.load_decisions(out, cid)[p]["decision"] == "rejected"
    review.set_decision(out, cid, p, None)
    assert p not in review.load_decisions(out, cid)
    with pytest.raises(ValueError):
        review.set_decision(out, cid, p, "maybe")


def test_export_only_approved_with_manifest(done_run):
    out, cid, creatives = done_run
    for c in creatives[:3]:
        review.set_decision(out, cid, c["path"], "approved")
    review.set_decision(out, cid, creatives[3]["path"], "rejected")
    data, n = review.build_export_zip(out, cid, only_approved=True)
    assert n == 3
    z = zipfile.ZipFile(io.BytesIO(data))
    manifest = json.loads(z.read("manifest.json"))
    assert {c["decision"] for c in manifest["creatives"]} == {"approved"}
    for c in manifest["creatives"]:
        assert c["file"] in z.namelist()
        assert c["file"].startswith(f"{c['product']}/{c['ratio'].replace(':', 'x')}/")  # product/ratio folders


def test_export_all_and_campaign_listing(done_run):
    out, cid, creatives = done_run
    _, n = review.build_export_zip(out, cid, only_approved=False)
    assert n == len(creatives)
    assert review.list_campaigns(out) == [cid]
