# Video presentation script (full version about 5:00; cut notes at the end)

About 700 words of narration at a natural pace. **Bold** = what you say. Indented notes = what is on screen.

---

## Before you hit record

- **Hide secrets.** Never open `.env` on camera. Close any terminal tab where keys were pasted.
- **Warm the cache.** Run the Canada brief once with vision QA so the sunscreen hero is cached (no waiting on image generation in the video):
  ```bash
  cd ~/Dev/AdobeTakeHome && source .venv/bin/activate
  python -m creative_pipeline run briefs/summer_glow_ca.json --vision-qa
  ```
- **Have these open in tabs/windows:**
  1. Terminal, font at 18pt+, prompt in `~/Dev/AdobeTakeHome`
  2. VS Code (or Finder) on `briefs/summer_glow_ca.json` and `assets/products/`
  3. Browser tab: GitHub repo page open on `docs/C4_MODEL.md` (check all four diagrams render)
- **Recording:** QuickTime (File > New Screen Recording) or Loom, with a mic. Webcam bubble is a nice touch for a presentation.
- **Edit:** the live run takes about 40 seconds; trim or speed up the waiting in editing. Do not fake output.

---

## 0:00 to 0:25 | Intro

> Webcam or GitHub README with the sample image.

**Hi, I'm Phil Sacchitella. This is my creative automation pipeline for the Forward Deployed Engineer take-home. The problem: a global brand needs hundreds of localized social ads a month, and today that's manual resizing, translating and legal review. This pipeline takes one campaign brief and produces on-brand, localized creatives for every product, aspect ratio and market, with legal and brand checks built in.**

## 0:25 to 0:45 | The input

> Show `briefs/summer_glow_ca.json`, then `assets/products/`.

**Here's a brief for a Canadian summer campaign: two products, Toronto and Montreal, the audience, one campaign message, English and French Canadian, four aspect ratios. The citrus water already has an approved product photo in the asset library. The sunscreen doesn't, so the pipeline will have to create it.**

## 0:45 to 1:25 | The run

> Terminal. Type and run:
> `python -m creative_pipeline run briefs/summer_glow_ca.json --vision-qa`
> Point at log lines as they appear.

**One command. First, Claude transcreates the copy into French Canadian in the brand voice. Then a legal check runs before any image is generated. Next it resolves assets: the citrus photo is reused, and the sunscreen hero comes from the generated-asset cache, so this rerun costs nothing. On a first run, Claude writes the art direction and GPT Image generates it. Then it composes every size, checks the pixels, and Claude reviews each finished ad with vision, in parallel.**

> Pause on: `Done in ...s: 16 creatives, status PASS`.

**Sixteen creatives in under a minute.**

## 1:25 to 2:20 | The output

> `open output/summer-glow-ca-2027/report.html`. Scroll slowly.

**The report is what a reviewer actually looks at. Each format gets its own layout, not just a crop. Square and vertical keep the text band off the product. Vertical keeps text out of the zones where Stories and Reels put their buttons. Widescreen splits into a brand panel and the full product. Every card shows its checks: logo present, brand colors, WCAG text contrast, safe zone, and Claude's vision score with specific feedback.**

> Point at a fr-CA card.

**One honest finding: on an early run, Claude's French translation added a whole sentence nobody approved. The report made it easy to catch, and the fix was a hard rule in code: a word limit in the prompt plus a length check that flags long machine copy for human review. AI drafts, deterministic rules decide what ships.**

## 2:20 to 2:40 | The legal gate

> Terminal:
> `python -m creative_pipeline run briefs/bad_claims_example.yaml; echo "exit $?"`

**This brief says "waterproof sunblock." The FDA prohibits both terms on sunscreen. The run stops with exit code 2 before a single image is paid for. Legal owns these rules in a YAML file, so they can change them without touching code.**

## 2:40 to 4:30 | Architecture: the C4 model

> Browser: GitHub repo, open `docs/C4_MODEL.md`. Scroll to each diagram as you name it.

> **Level 1, System Context** diagram.

**Here's the architecture as a C4 model. At the context level there are two human roles with clear ownership. Marketers own the briefs and approve the output. Legal and brand teams own the rules, kept in YAML they can change without a developer. The pipeline depends on three outside systems: Claude for copy and review, an image service for generation, and storage. Every one of them is optional at runtime, so the system still runs with no keys at all.**

> **Level 2, Containers** diagram.

**One level down, the proof of concept is a single Python CLI plus file-based stores: briefs, configuration, the asset library and the output store. The output store holds the generated-asset cache, keyed by provider and prompt, which is where the cost savings come from. Because a run is a pure function of brief and config, scaling up means putting the same code behind a queue with stateless workers.**

> **Level 3, Components** diagram. Point at `ImageProvider` and `Storage`, then at Compliance and Copywriter.

**Inside the CLI there are ten components. Three decisions show up here. One: reuse before generate. The asset resolver checks the library, then the cache, then generates one master image per product, so the product looks identical across formats and costs a third as much. Two: only two interfaces touch vendors, ImageProvider and Storage. OpenAI, Gemini, an offline mock and a Firefly Services adapter all plug in with one setting. Three: deterministic checks always run before the model's judgment. Legal rules run before Claude's legal review, and pixel checks run before Claude's vision review.**

> **Dynamic view** sequence diagram. Point at the legal gate box, then the cache branches.

**The dynamic view shows that order for a single run: copy, the legal gate that can stop everything, cache-aware asset resolution, composition and QA, then the report.**

## 4:30 to 4:55 | Close

> Back to webcam or the README.

**For production, I'd put this behind a queue, use Firefly and the customer's DAM, add an approval UI, and feed platform performance data back into the briefs. The repo has the README, the C4 model and twenty-four tests, and it runs with zero API keys. Thanks for watching. I'm looking forward to walking through the code with you.**

---

## If you need to cut time

- **To about 4:00:** drop the Level 2 paragraph and the dynamic-view line; keep Context and Components.
- **To about 3:00:** also drop the French-copy paragraph in The output, and shorten Context to its first two sentences.
- **To about 2:30:** also keep only decisions one and three in Components.

## Likely follow-up questions to prepare for

- Why one master image instead of generating natively at each aspect ratio? (Cost and cross-format consistency; native per-ratio is a config option worth adding if composition suffers.)
- How would you scale to hundreds of campaigns a month? (Queue plus stateless workers; `run()` is already a pure function of brief and config.)
- How do you know the brand checks work? (They measure pixels, tests prove they fail when the logo is covered, and they can audit agency-supplied creatives too.)
- What happens when a model name changes or an API fails? (Model auto-discovery, retry on 429/5xx, fail fast on 4xx with exit code 4, deterministic fallbacks for every Claude call.)
- Why not Firefly? (Enterprise-only API access; adapter built to the documented v3 API behind the same interface.)
