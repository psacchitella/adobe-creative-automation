"""Claude as the "copy and judgment" layer of the pipeline.

Image models make pixels; Claude handles the text and review work around them:
  * prompt crafting   - turn a terse brief into a strong art-direction prompt
  * localization      - transcreate the message and CTA per locale in the brand voice
  * legal review      - second-pass review of claims, on top of the deterministic word list
  * vision QA         - look at the finished creative and report brand / legibility issues

Structured output: every call sends a JSON schema via the API's native structured
outputs (output_config.format), so Claude's reply is constrained to valid JSON. If a
model rejects that, the run switches once to JSON-in-text with a defensive parser.

Every call has a deterministic fallback, so the pipeline still runs with no key
(`--no-llm` or ANTHROPIC_API_KEY unset) or when a call fails.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
from typing import Any, Optional

from .models import BrandGuidelines, CampaignBrief, Product

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-sonnet-5-5"

# ---- JSON schemas for each structured call ----
PROMPT_SCHEMA = {
    "type": "object",
    "properties": {"prompt": {"type": "string", "description": "Image prompt, under 90 words"}},
    "required": ["prompt"],
    "additionalProperties": False,
}
COPY_SCHEMA = {
    "type": "object",
    "properties": {"message": {"type": "string"}, "cta": {"type": "string"}},
    "required": ["message", "cta"],
    "additionalProperties": False,
}
LEGAL_SCHEMA = {
    "type": "object",
    "properties": {
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "term": {"type": "string"},
                    "severity": {"type": "string", "enum": ["warn", "block"]},
                    "reason": {"type": "string"},
                },
                "required": ["term", "severity", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["issues"],
    "additionalProperties": False,
}
VISION_SCHEMA = {
    "type": "object",
    "properties": {
        "logo_visible": {"type": "boolean"},
        "headline_legible": {"type": "boolean"},
        "on_brand": {"type": "boolean"},
        "score": {"type": "integer", "description": "Overall quality, 1 to 10"},
        "issues": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["logo_visible", "headline_legible", "on_brand", "score", "issues"],
    "additionalProperties": False,
}


def _extract_json(text: str) -> Any:
    """Fallback: pull the first JSON object/array out of a free-text response."""
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1)
    start = min([i for i in (text.find("{"), text.find("[")) if i != -1], default=-1)
    if start == -1:
        raise ValueError("no JSON found in model response")
    return json.loads(text[start : max(text.rfind("}"), text.rfind("]")) + 1])


class Copywriter:
    def __init__(self, enabled: bool = True, model: Optional[str] = None):
        self.model = model or os.getenv("CLAUDE_MODEL", DEFAULT_MODEL)
        self.client = None
        self.calls = 0
        self._mode = "schema"  # "schema" = native structured outputs, "text" = JSON in prose
        if enabled and os.getenv("ANTHROPIC_API_KEY"):
            try:
                import anthropic

                self.client = anthropic.Anthropic()
                log.info("Claude enabled (%s)", self.model)
            except ImportError:
                log.warning("anthropic package not installed; LLM features disabled")
        else:
            log.info("Claude disabled; using deterministic fallbacks")

    @property
    def enabled(self) -> bool:
        return self.client is not None

    def _ask_json(self, prompt: str, schema: dict, image_png: bytes | None = None,
                  max_tokens: int = 2048) -> dict:
        """Ask Claude for a dict matching `schema`.

        Preferred: native structured outputs (output_config.format = json_schema), which
        constrains the reply itself and works with models that reason before answering.
        If a model rejects that, switch (once, for the whole run) to plain JSON-in-text
        with the schema in the prompt, parsed defensively.
        """
        content: list[dict] = []
        if image_png is not None:
            content.append({
                "type": "image",
                "source": {"type": "base64", "media_type": "image/png",
                           "data": base64.b64encode(image_png).decode()},
            })
        kwargs: dict = {"model": self.model, "max_tokens": max_tokens}
        if self._mode == "schema":
            content.append({"type": "text", "text": prompt})
            kwargs["extra_body"] = {"output_config": {"format": {"type": "json_schema", "schema": schema}}}
        else:
            content.append({"type": "text", "text": (
                f"{prompt}\n\nRespond with ONLY a JSON object (no prose, no code fence) matching "
                f"this JSON schema:\n{json.dumps(schema)}")})
        kwargs["messages"] = [{"role": "user", "content": content}]

        self.calls += 1
        try:
            msg = self.client.messages.create(**kwargs)
        except Exception as e:
            if self._mode == "schema" and getattr(e, "status_code", None) == 400:
                log.warning("Structured outputs not accepted by %s (%s); using JSON-in-text mode",
                            self.model, str(e)[:160])
                self._mode = "text"
                return self._ask_json(prompt, schema, image_png, max_tokens)
            raise

        text = "".join(getattr(b, "text", "") for b in msg.content if getattr(b, "type", "") == "text")
        stop = getattr(msg, "stop_reason", "?")
        try:
            return json.loads(text) if self._mode == "schema" else _extract_json(text)
        except Exception:
            try:
                return _extract_json(text)
            except Exception as e:
                raise ValueError(f"unparseable reply (stop_reason={stop}, text={text[:120]!r})") from e

    # ---------- prompt crafting ----------
    def image_prompt(self, brief: CampaignBrief, product: Product, brand: BrandGuidelines) -> str:
        fallback = (
            f"Professional advertising hero photograph of {product.name}. {product.description} "
            f"{product.visual_notes} Audience: {brief.target_audience}. Setting relevant to "
            f"{brief.target_region}. Brand palette {', '.join(brand.primary_colors)}. "
            "Product centered with generous empty space in the lower third for headline text. "
            "Clean, bright, high-end commercial lighting, no text, no logos, no watermarks."
        )
        if not self.enabled:
            return " ".join(fallback.split())
        try:
            return self._ask_json(
                "You are an art director writing a prompt for a text-to-image model.\n"
                f"Brand: {brand.name}. Voice: {brand.voice}\n"
                f"Product: {product.name}. {product.description}\nArt notes: {product.visual_notes}\n"
                f"Market: {brief.target_region}. Audience: {brief.target_audience}\n"
                f"Campaign message: {brief.campaign_message}\n"
                f"Brand colors: {', '.join(brand.primary_colors)}\n"
                "Constraints: square composition, product centered, keep the lower third calm "
                "for a text overlay, culturally appropriate for the market, photographic, "
                "NO text, letters, logos or watermarks in the image. Under 90 words.",
                PROMPT_SCHEMA,
            )["prompt"]
        except Exception as e:  # never let copy generation kill a run
            log.warning("Claude prompt crafting failed (%s); using template", e)
            return " ".join(fallback.split())

    # ---------- localization ----------
    def localize(self, brief: CampaignBrief, brand: BrandGuidelines, locale: str) -> dict:
        """Return {"message", "cta", "source"} for a locale.

        Priority: human-approved copy in the brief > Claude transcreation > English fallback.
        """
        if locale in brief.localized_messages:
            c = brief.localized_messages[locale]
            return {"message": c["message"], "cta": c.get("cta", brief.cta), "source": "brief"}
        if locale.lower().startswith("en"):
            return {"message": brief.campaign_message, "cta": brief.cta, "source": "brief"}
        if not self.enabled:
            log.warning("No copy for %s and Claude disabled; falling back to English", locale)
            return {"message": brief.campaign_message, "cta": brief.cta, "source": "fallback-en"}
        try:
            data = self._ask_json(
                f"Transcreate this social ad copy for locale {locale} ({brief.target_region}).\n"
                f"Brand voice: {brand.voice}\nAudience: {brief.target_audience}\n"
                f"Message: {brief.campaign_message}\nCTA: {brief.cta}\n"
                "Rules: the message is a single headline overlaid on an image, so return ONE "
                f"headline of at most {len(brief.campaign_message.split()) + 3} words with no added "
                f"sentences or ideas; the CTA is a button label of at most {len(brief.cta.split()) + 2} "
                "words. Natural for native speakers of that locale, no new product claims, keep "
                "brand and product names untranslated.",
                COPY_SCHEMA,
            )
            return {"message": data["message"], "cta": data.get("cta") or brief.cta, "source": "claude"}
        except Exception as e:
            log.warning("Claude localization failed for %s (%s); using English", locale, e)
            return {"message": brief.campaign_message, "cta": brief.cta, "source": "fallback-en"}

    # ---------- legal second pass ----------
    def legal_review(self, text: str, locale: str, category_hint: str) -> list[dict]:
        if not self.enabled:
            return []
        try:
            return self._ask_json(
                "You are an advertising compliance reviewer. Flag risky claims in this ad copy "
                f"(locale {locale}, product category: {category_hint}). Consider unsubstantiated "
                "superlatives, health or medical claims, guarantees, and category-specific "
                "regulated terms. Be conservative: only flag real issues; an empty list is fine.\n"
                f"Copy: {text}",
                LEGAL_SCHEMA,
            ).get("issues", [])
        except Exception as e:
            log.warning("Claude legal review failed (%s)", e)
            return []

    # ---------- vision QA ----------
    def vision_review(self, png: bytes, brand: BrandGuidelines, message: str) -> dict | None:
        if not self.enabled:
            return None
        try:
            return self._ask_json(
                "Review this social ad creative as a brand QA lead.\n"
                f"Brand: {brand.name}. Brand colors: {', '.join(brand.primary_colors)}.\n"
                f'Expected headline: "{message}"\n'
                "Check: is the brand logo visible; is the headline fully legible and spelled as "
                "expected; is any text cropped; does the image look on-brand and professional; "
                "any artifacts (garbled text, distorted product). Keep each issue under 15 words.\n"
                "Intentional layout choices, do not flag them: the solid brand-color band or panel "
                "holding the headline; in 9:16, empty space in the top and bottom ~13% (reserved "
                "for Stories/Reels UI); product packaging without a printed brand name (the "
                "generated hero is a placeholder for packshot photography).",
                VISION_SCHEMA,
                image_png=png,
            )
        except Exception as e:
            log.warning("Claude vision review failed (%s)", e)
            return None
