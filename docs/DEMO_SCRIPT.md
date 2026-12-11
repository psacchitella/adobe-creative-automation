# Demo video script (target 2:30)

Screen: terminal on the left, browser on the right. Have `.env` with real keys ready, but start offline.

**0:00 to 0:15. What it is**
"This is a creative automation pipeline. One campaign brief in, localized on-brand social creatives out, for every product, aspect ratio and market, with legal and brand checks built in. It runs locally with zero API keys."

**0:15 to 0:40. Setup**
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```
Show `briefs/summer_glow_us.yaml`: two products, US market, audience, message, English plus approved Spanish copy. Point out the citrus water has an uploaded asset in `assets/products/`, the sunscreen does not.

**0:40 to 1:10. Offline run**
```bash
python -m creative_pipeline run briefs/summer_glow_us.yaml
```
Call out in the log: citrus asset reused, sunscreen generated, 12 creatives, all PASS, 5 seconds.

**1:10 to 1:40. Output and report**
Show the folder tree (`product/ratio/`), then open `report.html`: the 1:1, 9:16 and 16:9 layouts, Spanish versions, per-creative checks (logo, brand color, contrast, safe zone).

**1:40 to 2:05. Legal gate**
```bash
python -m creative_pipeline run briefs/bad_claims_example.yaml; echo $?
```
"Waterproof and sunblock are FDA-prohibited on sunscreen. The run stops with exit code 2 before a single image is paid for."

**2:05 to 2:30. Real GenAI + Claude**
```bash
python -m creative_pipeline run briefs/summer_glow_ca.json --provider openai --vision-qa
```
Show the generated hero, French Canadian copy transcreated by Claude, and the Claude vision score in the report. Close: "Providers and storage are pluggable, Firefly adapter included; details and trade-offs are in the README."
