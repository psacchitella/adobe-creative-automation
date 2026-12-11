# Creative Automation Pipeline for Social Ad Campaigns

A local proof of concept that turns a campaign brief into localized, on-brand social ad creatives across multiple aspect ratios, reusing existing assets where they exist and generating new ones with GenAI where they don't. Every creative is checked for legal and brand compliance and lands in a reviewable report.

![Sample outputs](docs/sample_outputs.png)
*Offline run: 1:1 and 9:16 from a reused uploaded asset, 16:9 and 9:16 from a generated hero, English and Spanish copy.*

**Docs:** [Architecture (C4 model)](docs/C4_MODEL.md) &middot; [Demo script](docs/DEMO_SCRIPT.md) &middot; [Design decisions](#key-design-decisions) &middot; [Limitations](#assumptions-and-limitations)

---

## Quick start (2 minutes, no API keys)

```bash
git clone <this repo> && cd AdobeTakeHome
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Option A: the Studio web UI (opens in your browser)
streamlit run app.py

# Option B: the CLI (same engine; for CI and automation)
python -m creative_pipeline run briefs/summer_glow_us.yaml
open output/summer-glow-us-2027/report.html      # macOS; use xdg-open on Linux
```

With no keys configured the pipeline runs fully offline: a deterministic mock image provider stands in for GenAI and Claude features fall back to templates. Everything else (asset reuse, cropping, text overlay, localization from approved copy, compliance checks, reporting) is the real code path.

### The Studio UI

![Studio review screen](docs/studio_review.png)

`streamlit run app.py` opens a four-step workflow in the browser. It calls the same `run()` function as the CLI, so both front ends produce identical output.

| Step | What it does |
|---|---|
| **1. Brief** | Pick an example or upload a brief; edit message, CTA, locales, ratios, products and approved local copy in a form. Validation uses the same Pydantic models and shows problems inline |
| **2. Run** | Choose the image provider and Claude options; the pipeline log streams live. A legal-gate stop is shown with each flagged term and why |
| **3. Review** | Gallery filtered by product, ratio, locale, QA status and decision. Each card shows its checks and Claude's vision score, with Approve / Reject / Clear and "Approve all passing" |
| **4. Export** | ZIP of approved (or all) creatives in `<product>/<ratio>/` folders with a `manifest.json` of QA results and decisions |

Decisions are stored in `output/<campaign>/approvals.json`, separate from `report.json`, so rerunning a campaign never wipes a reviewer's work.

### Running with real GenAI

```bash
cp .env.example .env    # then fill in keys
```

| Variable | Enables |
|---|---|
| `OPENAI_API_KEY` | Hero generation with the newest GPT Image model on your account |
| `GEMINI_API_KEY` | Hero generation with Imagen (free tier via Google AI Studio) |
| `FIREFLY_CLIENT_ID` / `FIREFLY_CLIENT_SECRET` | Hero generation with Adobe Firefly Services (enterprise credentials) |
| `ANTHROPIC_API_KEY` | Claude: prompt crafting, transcreation, legal second pass, vision QA |
| `STORAGE_BACKEND=s3` + `S3_BUCKET` | Write outputs to S3 (mirrored locally for the report) |

Image model names change often, so the OpenAI and Gemini adapters ask the API which image models your key can use and pick the newest one. Set `OPENAI_IMAGE_MODEL` or `GEMINI_IMAGE_MODEL` to pin one.

`IMAGE_PROVIDER=auto` (default) picks Firefly, then OpenAI, then Gemini, then mock, based on which credentials exist. Override per run with `--provider`.

```bash
python -m creative_pipeline run briefs/summer_glow_ca.json --provider openai --vision-qa
```

### Commands

```
python -m creative_pipeline run <brief> [--provider auto|mock|openai|gemini|firefly]
                                        [--no-llm] [--vision-qa] [--out DIR]
                                        [--allow-legal-flags] [--strict] [-v]
python -m creative_pipeline validate <brief>
pytest -q
```

| Exit code | Meaning |
|---|---|
| 0 | Success |
| 1 | `--strict` and at least one creative failed QA |
| 2 | Legal gate blocked the run (before any image was generated) |
| 3 | Brief failed validation |
| 4 | Image provider failed (bad key or model, or retries exhausted) |

Exit codes make the CLI drop straight into CI or an orchestrator (Airflow, Step Functions, GitHub Actions) without parsing logs.

---

## Example input

`briefs/summer_glow_us.yaml` (YAML or JSON both work):

```yaml
campaign_id: summer-glow-us-2027
campaign_name: Brightwell Summer Glow (US)
brand: config/brand.yaml
target_region: United States, Sun Belt metros
target_market: US
target_audience: Active adults 25-40 who spend weekends outdoors
campaign_message: Bright days start here
cta: Shop the summer kit
locales: [en-US, es-US]
localized_messages:            # optional human-approved copy per locale
  es-US:
    message: Los días brillantes empiezan aquí
    cta: Compra el kit de verano
aspect_ratios: ["1:1", "9:16", "16:9"]
products:
  - id: citrus-sparkling-water        # has an uploaded hero -> reused
    name: Brightwell Citrus Sparkling Water
    category: beverage
    description: Lightly sparkling water with real lemon and orange, zero sugar.
  - id: daily-spf50-sunscreen         # no asset -> generated
    name: Brightwell Daily SPF 50 Sunscreen
    category: sunscreen
    description: Lightweight, reef-conscious mineral sunscreen lotion in a squeeze tube.
```

Included briefs:

| Brief | Shows |
|---|---|
| `briefs/summer_glow_us.yaml` | Reuse vs. generate, 3 ratios, human-approved Spanish copy (fully localized offline) |
| `briefs/summer_glow_ca.json` | JSON input, 4 ratios incl. 4:5, `fr-CA` transcreated by Claude when a key is present |
| `briefs/bad_claims_example.yaml` | Legal gate: FDA-prohibited sunscreen terms stop the run with exit code 2 |

Input assets live in `assets/products/<product_id>/` (a file named `hero.*` is preferred). Brand rules are in `config/brand.yaml`; legal rules in `config/legal_rules.yaml`.

## Example output

```
output/
├── _asset_cache/                       # generated heroes + their prompts, keyed by provider + brief inputs
│   └── daily-spf50-sunscreen/mock_3f9c1e2a7b4d.png
└── summer-glow-us-2027/
    ├── report.html                     # visual contact sheet with per-creative checks
    ├── report.json                     # machine-readable results (analytics hook)
    ├── run.log
    ├── citrus-sparkling-water/
    │   ├── 1x1/summer-glow-us-2027_citrus-sparkling-water_1x1_en-US.png
    │   ├── 1x1/summer-glow-us-2027_citrus-sparkling-water_1x1_es-US.png
    │   ├── 9x16/...
    │   └── 16x9/...
    └── daily-spf50-sunscreen/
        ├── 1x1/  9x16/  16x9/
```

Organized by product, then aspect ratio, as required. Filenames are self-describing (campaign, product, ratio, locale) so a file is identifiable even after it is downloaded or uploaded to an ad platform.

`report.json` summary from the offline run:

```json
"summary": {
  "creatives": 12,
  "status_counts": {"pass": 12},
  "asset_sources": {"input:library": 1, "generated": 1},
  "images_generated": 1,
  "est_generation_cost_usd": 0.0,
  "runtime_seconds": 5.05,
  "est_manual_hours_avoided": 4.0
}
```

---

## How it works

Full architecture at the C4 levels (context, containers, components, run sequence) is in [docs/C4_MODEL.md](docs/C4_MODEL.md), with C4-PlantUML sources in [docs/c4/](docs/c4/).

```
brief.yaml ─► validate ─► copy per locale ─► LEGAL GATE ─► resolve heroes ─► compose ─► brand QA ─► storage + report
               (Pydantic)   (approved copy >    (rules +       (reuse > cache      (per ratio   (pixel checks
                             Claude > EN)        Claude)        > generate)          x locale)    + Claude vision)
```

| Module | Responsibility |
|---|---|
| `models.py` | Brief and brand schemas. Enforces 2+ products, 3+ distinct supported ratios, slug IDs |
| `llm.py` | Claude layer: image prompt crafting, transcreation, legal second pass, vision QA. Each has a deterministic fallback |
| `compliance.py` | Legal rules (pre-generation) and brand checks on rendered pixels (post-composition) |
| `assets.py` | Reuse-before-generate resolver with cache and retry/backoff |
| `providers/` | `ImageProvider` interface with mock, OpenAI, Gemini, and Firefly adapters |
| `compose.py` | Crop and layout per ratio, headline auto-fit, logo, CTA |
| `storage.py` | `Storage` interface with local and S3 backends |
| `report.py` | JSON + HTML report, logging |
| `review.py` | Approval decisions and ZIP export with manifest |
| `pipeline.py` / `cli.py` | Orchestration and CLI |
| `app.py` | Streamlit Studio UI: a thin front end over `pipeline.run()` and `review.py` |

## Key design decisions

**1. Reuse before generate, and cache what you generate.** Resolution order is explicit brief path, then the asset library, then a cache keyed on the provider and the brief inputs that shape the image (product, market, audience, message, brand palette). It is deliberately not keyed on the final prompt: Claude writes a slightly different prompt each run, which would never hit. The cache is checked before Claude is asked for a prompt, so a hit costs neither an image nor an LLM call, then generation. Reruns and extra locales for the same market cost nothing. This maps directly to the ROI goal: spend GenAI budget only where an asset is truly missing, and the report shows reused vs. generated counts.

**2. One master hero per product, every ratio derived from it.** One generation call per product instead of one per ratio cuts cost roughly 3x and, more importantly, keeps the product looking identical across formats, which is a brand consistency requirement image models struggle with across separate calls.

**3. Layout per format, not just a crop.** Square and vertical use a "stack" layout where the hero fills the area above a brand-color copy band, so text never covers the product. 9:16 keeps copy out of the top and bottom 13% where Stories/Reels UI sits. 16:9 uses a "split" layout (copy panel left, full-height hero right) because cropping a square hero to 16:9 would cut off the product. Headlines auto-size to fit in at most 3 lines, so longer translated copy (German, French) still fits.

**4. Legal checks run before generation (shift left).** Copy is checked against a deterministic rule list (category- and locale-aware, accent-insensitive) and, when enabled, a Claude second pass. Blocking findings stop the run before any image is paid for. Deterministic rules are the auditable baseline that legal teams can own in YAML; the LLM catches phrasing the list misses but is never the only line of defense.

**5. Brand checks verify pixels, not intentions.** After composition, the checks measure the actual image: logo pixels match the brand logo in the expected box, share of brand-palette pixels, WCAG AA contrast of headline vs. its background, safe-zone placement, headline fit. They catch regressions, and the same functions can audit agency-supplied creatives.

**6. Claude is the copy and judgment layer; the image model makes pixels.** Claude writes art-direction prompts, transcreates (not just translates) copy in brand voice, reviews claims, and optionally inspects each finished creative with vision. Human-approved copy in the brief always wins over Claude, which reflects how regulated brands actually work: AI drafts, markets approve, the pipeline reuses approved copy.

**7. Everything pluggable, nothing required.** Providers and storage sit behind small interfaces, chosen by config. The mock provider makes the demo and the test suite run with zero credentials, which matters for a customer pilot: the pipeline can be evaluated before procurement finishes.

**8. Built for scale-out, sized for a POC.** Hero resolution runs in a thread pool (I/O-bound API calls), provider calls retry with exponential backoff, and outputs are content-addressed. Rate limits and server errors retry with backoff; errors that cannot succeed (bad key, unknown model) fail fast with a clear message and exit code 4. Going to hundreds of campaigns a month means putting the same `run()` behind a queue (SQS, Pub/Sub) with workers, not rewriting it.

## How this maps to the business goals

| Goal / pain point | What the pipeline does |
|---|---|
| Campaign velocity, manual overload | One brief produces products x ratios x locales creatives in seconds |
| Brand consistency, inconsistent quality | Brand file drives layout, palette, logo, font; pixel-level checks on every output |
| Relevance and personalization | Per-market audience in prompts, per-locale transcreation, approved local copy |
| Marketing ROI | Asset reuse, generation cache, one hero per product, cost estimate per run |
| Slow approvals | Legal gate pre-generation; Studio review queue with filters, per-creative checks and one-click approve, then export of approved creatives only |
| Insights at scale | `report.json` with stable creative IDs, ready to join with platform CTR/conversion data |

## Assumptions and limitations

- **Firefly API access.** Adobe provisions Firefly Services to enterprise organizations through the Developer Console. The Firefly adapter follows the documented OAuth server-to-server flow and v3 generate endpoint but was not exercised end to end without enterprise credentials. OpenAI and Gemini adapters are the runnable alternatives.
- **Sample brand and assets are synthetic.** "Brightwell" is a fictional brand; the logo and the uploaded can photo are generated by `tools/make_sample_assets.py`.
- **Localization fallback.** With no Claude key and no approved copy for a locale, the pipeline uses English and logs a warning rather than shipping a bad machine translation. The bundled font (DejaVu Sans) covers Latin, Greek and Cyrillic; CJK, Arabic, Hebrew and Thai need a per-locale font mapping and RTL layout, which is not implemented.
- **Smart cropping is center-weighted.** The generation prompt asks for a centered product with clear space, and layouts avoid covering the product. A production version would use saliency or object detection (or Photoshop API smart crop) to find the focal point in arbitrary uploaded assets.
- **Brand checks are heuristics.** Color presence uses an RGB distance threshold, not a perceptual color space. Logo verification confirms the logo we placed is intact; detecting logos inside arbitrary third-party images would need template matching or a vision model (the `--vision-qa` option covers this with Claude).
- **Legal rules are examples, not legal advice.** The sunscreen terms reflect the US FDA sunscreen labeling rule; a real deployment would have legal own the rule file per market.
- **Effort-saved estimate is illustrative**, assuming 20 minutes of manual work per resized/localized variant.
- **Single-user review, no publishing.** The Studio is a local tool for one reviewer: no accounts, roles, comments or multi-stage (regional then global) sign-off. Next steps would be those, publishing via Meta/TikTok marketing APIs, and A/B variant generation feeding performance data back into prompt selection.
- **The Studio runs a campaign in the request.** A run blocks that browser session until it finishes (about 5 seconds offline, under a minute with real GenAI). A multi-user deployment would hand runs to a queue and poll for status.
- `CLAUDE_MODEL`, `OPENAI_IMAGE_MODEL` and `GEMINI_IMAGE_MODEL` are environment-configurable because model names change frequently.

## Project layout

```
app.py                  Streamlit Studio UI
creative_pipeline/      pipeline package (see module table above)
  providers/            mock, openai, gemini, firefly
config/                 brand.yaml, legal_rules.yaml
briefs/                 example campaign briefs (YAML and JSON)
assets/                 brand logo, fonts, product asset library
tests/                  hermetic pytest suite (mock provider, fake Claude client)
tools/                  sample asset generator
docs/                   C4 architecture model, README images, demo script
```
