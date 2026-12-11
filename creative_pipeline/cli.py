"""Command line entry point.

  python -m creative_pipeline run briefs/summer_glow_us.yaml
  python -m creative_pipeline run briefs/summer_glow_us.yaml --provider openai --vision-qa
  python -m creative_pipeline validate briefs/summer_glow_us.yaml
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from pydantic import ValidationError

from .assets import GenerationError
from .pipeline import ROOT, LegalBlock, RunOptions, run
from .providers import PROVIDERS
from .report import setup_console_logging

log = logging.getLogger("creative_pipeline")

EXIT_OK, EXIT_QA_FAIL, EXIT_LEGAL_BLOCK, EXIT_BAD_BRIEF, EXIT_PROVIDER = 0, 1, 2, 3, 4


def _load_env():
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:
        pass


def main(argv: list[str] | None = None) -> int:
    _load_env()
    ap = argparse.ArgumentParser(prog="creative_pipeline", description="GenAI creative automation for social campaigns")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="generate creatives for a campaign brief")
    r.add_argument("brief", type=Path)
    r.add_argument("--provider", choices=PROVIDERS, default=None, help="image provider (default: auto from env)")
    r.add_argument("--no-llm", action="store_true", help="disable Claude (prompting, localization, review)")
    r.add_argument("--vision-qa", action="store_true", help="have Claude review every finished creative")
    r.add_argument("--out", type=Path, default=ROOT / "output", help="output root folder")
    r.add_argument("--allow-legal-flags", action="store_true", help="continue even if copy hits a blocking legal rule")
    r.add_argument("--strict", action="store_true", help="exit non-zero if any creative fails QA")
    r.add_argument("-v", "--verbose", action="store_true")

    v = sub.add_parser("validate", help="validate a brief without generating anything")
    v.add_argument("brief", type=Path)

    a = ap.parse_args(argv)
    setup_console_logging(getattr(a, "verbose", False))

    if a.cmd == "validate":
        from .models import load_brand, load_brief

        try:
            b = load_brief(a.brief)
            load_brand(ROOT / b.brand)
        except (ValidationError, FileNotFoundError) as e:
            print(f"INVALID: {e}")
            return EXIT_BAD_BRIEF
        print(f"OK: {b.campaign_id} | {len(b.products)} products | ratios {b.aspect_ratios} | locales {b.locales}")
        return EXIT_OK

    try:
        res = run(a.brief, RunOptions(
            provider=a.provider, use_llm=not a.no_llm, vision_qa=a.vision_qa,
            output_dir=a.out, allow_legal_flags=a.allow_legal_flags,
        ))
    except ValidationError as e:
        log.error("Brief failed validation:\n%s", e)
        return EXIT_BAD_BRIEF
    except LegalBlock as e:
        log.error("Run stopped by legal gate before any image was generated: %s", e)
        log.error("Fix the copy, or rerun with --allow-legal-flags to override.")
        return EXIT_LEGAL_BLOCK
    except GenerationError as e:
        log.error("Image generation failed: %s", e)
        log.error("Check the key and model in .env, try another --provider, or use --provider mock.")
        return EXIT_PROVIDER

    print(f"\nReport: {res.report_path}")
    if a.strict and res.status == "fail":
        return EXIT_QA_FAIL
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
