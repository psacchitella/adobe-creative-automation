"""Typed models for campaign briefs and brand guidelines.

Briefs are validated up front with Pydantic so a bad brief fails in milliseconds,
before any paid GenAI call is made.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

SUPPORTED_RATIOS = {
    # ratio label -> output pixel size (social-native sizes)
    "1:1": (1080, 1080),    # Instagram / Facebook feed
    "4:5": (1080, 1350),    # Instagram portrait feed
    "9:16": (1080, 1920),   # Stories, Reels, TikTok
    "16:9": (1920, 1080),   # YouTube, X, LinkedIn landscape
}

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class Product(BaseModel):
    id: str = Field(..., description="Stable slug, used for folder names and asset lookup")
    name: str
    category: str = Field("general", description="Drives category-specific legal rules, e.g. sunscreen")
    description: str = ""
    visual_notes: str = Field("", description="Art direction hints for the image model")
    hero_image: Optional[str] = Field(
        None, description="Optional explicit path to an existing hero asset"
    )

    @field_validator("id")
    @classmethod
    def _slug(cls, v: str) -> str:
        if not SLUG_RE.match(v):
            raise ValueError(f"product id '{v}' must be a lowercase-hyphen slug")
        return v


class CampaignBrief(BaseModel):
    campaign_id: str
    campaign_name: str = ""
    brand: str = Field("config/brand.yaml", description="Path to brand guideline file")
    products: List[Product] = Field(..., min_length=2)
    target_region: str
    target_market: str = Field("", description="Country / market code, e.g. US, MX")
    target_audience: str
    campaign_message: str
    cta: str = ""
    locales: List[str] = Field(default_factory=lambda: ["en-US"])
    localized_messages: Dict[str, Dict[str, str]] = Field(
        default_factory=dict,
        description="Optional human-approved copy per locale: {locale: {message, cta}}",
    )
    aspect_ratios: List[str] = Field(default_factory=lambda: ["1:1", "9:16", "16:9"])

    @field_validator("campaign_id")
    @classmethod
    def _slug(cls, v: str) -> str:
        if not SLUG_RE.match(v):
            raise ValueError(f"campaign_id '{v}' must be a lowercase-hyphen slug")
        return v

    @field_validator("aspect_ratios")
    @classmethod
    def _ratios(cls, v: List[str]) -> List[str]:
        bad = [r for r in v if r not in SUPPORTED_RATIOS]
        if bad:
            raise ValueError(f"unsupported aspect ratios {bad}; supported: {list(SUPPORTED_RATIOS)}")
        if len(set(v)) < 3:
            raise ValueError("at least three distinct aspect ratios are required")
        return v

    @model_validator(mode="after")
    def _unique_products(self) -> "CampaignBrief":
        ids = [p.id for p in self.products]
        if len(ids) != len(set(ids)):
            raise ValueError("product ids must be unique")
        return self


class BrandGuidelines(BaseModel):
    name: str
    voice: str = ""
    primary_colors: List[str] = Field(..., min_length=1, description="Hex colors")
    text_color: str = "#FFFFFF"
    logo: str = "assets/brand/logo.png"
    font: str = "assets/fonts/DejaVuSans-Bold.ttf"
    logo_position: str = "top-left"
    min_brand_color_ratio: float = Field(
        0.04, description="Min share of pixels near a brand color for the color check to pass"
    )
    min_text_contrast: float = Field(4.5, description="WCAG AA contrast ratio for overlay text")

    @field_validator("primary_colors")
    @classmethod
    def _hex(cls, v: List[str]) -> List[str]:
        for c in v:
            if not re.match(r"^#[0-9A-Fa-f]{6}$", c):
                raise ValueError(f"invalid hex color {c}")
        return v


def _load_any(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        return json.loads(text)
    return yaml.safe_load(text)


def load_brief(path: str | Path) -> CampaignBrief:
    return CampaignBrief.model_validate(_load_any(Path(path)))


def load_brand(path: str | Path) -> BrandGuidelines:
    return BrandGuidelines.model_validate(_load_any(Path(path)))
