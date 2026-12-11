"""Claude layer tested with a fake client: verifies prompt plumbing and JSON parsing
without network calls."""
import json
from types import SimpleNamespace

from creative_pipeline.llm import Copywriter, _extract_json
from creative_pipeline.models import load_brand, load_brief
from creative_pipeline.pipeline import ROOT


class FakeMessages:
    def __init__(self, reply):
        self.reply, self.seen = reply, []

    def create(self, **kw):
        self.seen.append(kw)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self.reply)], stop_reason="end_turn")


def _writer(reply):
    w = Copywriter(enabled=False)
    w.client = SimpleNamespace(messages=FakeMessages(reply))
    return w


def test_extract_json_handles_fences_and_prose():
    assert _extract_json('Sure!\n```json\n{"a": 1}\n```') == {"a": 1}
    assert _extract_json('Here you go: {"b": [1, 2]} thanks') == {"b": [1, 2]}


def test_localize_uses_claude_for_missing_locale():
    brief = load_brief(ROOT / "briefs" / "summer_glow_ca.json")
    brand = load_brand(ROOT / "config" / "brand.yaml")
    w = _writer('{"message": "Les beaux jours commencent ici", "cta": "Magasinez"}')
    out = w.localize(brief, brand, "fr-CA")
    assert out == {"message": "Les beaux jours commencent ici", "cta": "Magasinez", "source": "claude"}


def test_brief_copy_wins_over_claude():
    brief = load_brief(ROOT / "briefs" / "summer_glow_us.yaml")
    brand = load_brand(ROOT / "config" / "brand.yaml")
    w = _writer('{"message": "SHOULD NOT BE USED"}')
    assert w.localize(brief, brand, "es-US")["source"] == "brief"
    assert w.calls == 0


def test_bad_llm_output_falls_back():
    brief = load_brief(ROOT / "briefs" / "summer_glow_ca.json")
    brand = load_brand(ROOT / "config" / "brand.yaml")
    w = _writer("I cannot help with that")
    assert w.localize(brief, brand, "fr-CA")["source"] == "fallback-en"


def test_vision_review_sends_image():
    brand = load_brand(ROOT / "config" / "brand.yaml")
    w = _writer('{"logo_visible": true, "headline_legible": true, "on_brand": true, "score": 9, "issues": []}')
    v = w.vision_review(b"\x89PNG fake", brand, "Hello")
    assert v["score"] == 9
    block = w.client.messages.seen[0]["messages"][0]["content"][0]
    assert block["type"] == "image"


def test_structured_call_sends_json_schema():
    brief = load_brief(ROOT / "briefs" / "summer_glow_ca.json")
    brand = load_brand(ROOT / "config" / "brand.yaml")
    w = _writer('{"message": "Bonjour", "cta": "Go"}')
    w.localize(brief, brand, "fr-CA")
    fmt = w.client.messages.seen[0]["extra_body"]["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert fmt["schema"]["required"] == ["message", "cta"]
    assert "tool_choice" not in w.client.messages.seen[0]


def test_falls_back_to_text_mode_when_schema_rejected():
    class Rejecting(FakeMessages):
        def create(self, **kw):
            self.seen.append(kw)
            if "extra_body" in kw:
                err = Exception("output_config not supported")
                err.status_code = 400
                raise err
            return super().create(**kw)

    brief = load_brief(ROOT / "briefs" / "summer_glow_ca.json")
    brand = load_brand(ROOT / "config" / "brand.yaml")
    w = Copywriter(enabled=False)
    w.client = SimpleNamespace(messages=Rejecting('Sure: {"message": "Bonjour", "cta": "Go"}'))
    assert w.localize(brief, brand, "fr-CA")["message"] == "Bonjour"
    assert w._mode == "text"
    w.localize(brief, brand, "fr-CA")  # later calls skip the rejected mode
    assert "extra_body" not in w.client.messages.seen[-1]


def test_text_json_fallback_still_parses():
    class TextOnly(FakeMessages):
        def create(self, **kw):
            self.seen.append(kw)
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=self.reply)], stop_reason="end_turn")

    brand = load_brand(ROOT / "config" / "brand.yaml")
    w = Copywriter(enabled=False)
    w.client = SimpleNamespace(messages=TextOnly('Here: {"logo_visible": true, "headline_legible": true, "on_brand": true, "score": 8, "issues": []}'))
    assert w.vision_review(b"x", brand, "Hi")["score"] == 8


def test_vision_qa_in_pipeline(tmp_path):
    from creative_pipeline.pipeline import RunOptions, run
    import creative_pipeline.pipeline as pl

    class W(Copywriter):
        def __init__(self, enabled=True, model=None):
            super().__init__(enabled=False)
            self.client = SimpleNamespace(messages=FakeMessages(
                '{"logo_visible": true, "headline_legible": true, "on_brand": true, "score": 9, "issues": []}'))

        def localize(self, brief, brand, locale):
            return {"message": brief.campaign_message, "cta": brief.cta, "source": "brief"}

        def legal_review(self, *a):
            return []

        def image_prompt(self, brief, product, brand):
            return "bottle"

    orig = pl.Copywriter
    pl.Copywriter = W
    try:
        res = run(ROOT / "briefs" / "summer_glow_us.yaml",
                  RunOptions(provider="mock", vision_qa=True, output_dir=tmp_path))
    finally:
        pl.Copywriter = orig
    for c in res.creatives:
        v = [k for k in c["checks"] if k["check"] == "qa:claude_vision"]
        assert v and v[0]["status"] == "pass" and "9/10" in v[0]["detail"]
