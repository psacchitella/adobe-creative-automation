"""Hero asset resolution: reuse before generate.

Lookup order for each product:
  1. explicit `hero_image` path in the brief
  2. the asset library: assets/products/<product_id>/hero.* (or any image there)
  3. the generated-asset cache, keyed by provider + prompt hash (reruns cost nothing)
  4. generate with the configured GenAI provider, then cache it

Every resolution records its source so the run report shows reuse vs. spend.
"""
from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass
from pathlib import Path

from .providers.base import ImageProvider, normalize_png
from .storage import Storage

log = logging.getLogger(__name__)
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")


@dataclass
class ResolvedAsset:
    product_id: str
    png: bytes
    source: str  # input:explicit | input:library | cache | generated
    location: str
    prompt: str | None = None
    seconds: float = 0.0


def _library_hit(library: Path, product_id: str) -> Path | None:
    folder = library / product_id
    if not folder.is_dir():
        return None
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in IMAGE_EXTS)
    heroes = [p for p in files if p.stem.lower().startswith("hero")]
    return (heroes or files or [None])[0]


class GenerationError(RuntimeError):
    """Image generation failed in a way retrying will not fix (or retries ran out)."""


def _is_retryable(e: Exception) -> bool:
    """Retry rate limits, timeouts and 5xx; fail fast on 4xx like a bad model name or key."""
    status = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
    if isinstance(status, int):
        return status == 429 or status >= 500
    return True  # network errors and unknown failures: worth another try


def generate_with_retry(provider: ImageProvider, prompt: str, attempts: int = 3) -> bytes:
    delay = 2.0
    for i in range(1, attempts + 1):
        try:
            return provider.generate(prompt)
        except Exception as e:
            if i == attempts or not _is_retryable(e):
                raise GenerationError(f"{provider.name}: {e}") from e
            log.warning("generation attempt %d/%d failed (%s); retrying in %.0fs", i, attempts, e, delay)
            time.sleep(delay)
            delay *= 2
    raise RuntimeError("unreachable")


def resolve_hero(
    product,
    root: Path,
    library: Path,
    storage: Storage,
    provider: ImageProvider,
    prompt_fn,
) -> ResolvedAsset:
    t0 = time.time()
    if product.hero_image:
        p = (root / product.hero_image)
        if p.exists():
            log.info("[%s] reusing explicit asset %s", product.id, p)
            return ResolvedAsset(product.id, normalize_png(p.read_bytes()), "input:explicit", str(p))
        log.warning("[%s] hero_image %s not found; falling back", product.id, p)

    hit = _library_hit(library, product.id)
    if hit:
        log.info("[%s] reusing library asset %s", product.id, hit)
        return ResolvedAsset(product.id, normalize_png(hit.read_bytes()), "input:library", str(hit))

    prompt = prompt_fn(product)
    key = f"_asset_cache/{product.id}/{provider.name}_{hashlib.sha256(prompt.encode()).hexdigest()[:12]}.png"
    if storage.exists(key):
        log.info("[%s] cache hit %s", product.id, key)
        return ResolvedAsset(product.id, storage.get(key), "cache", storage.uri(key), prompt)

    log.info("[%s] no asset found; generating with %s", product.id, provider.name)
    png = generate_with_retry(provider, prompt)
    loc = storage.put(key, png)
    return ResolvedAsset(product.id, png, "generated", loc, prompt, time.time() - t0)
