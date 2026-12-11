# C4 Model: Creative Automation Pipeline

The architecture described at the four C4 levels that matter for this solution: **System Context**, **Containers**, **Components**, and a **Dynamic** view of one run. Level 4 (code) is the source itself; the module table in the [README](../README.md#how-it-works) maps components to files.

The diagrams below are Mermaid, so GitHub renders them in place. The same views are kept as C4-PlantUML sources in [`docs/c4/`](c4/) for teams that standardize on PlantUML:

```bash
plantuml -tsvg docs/c4/*.puml     # uses the C4 library bundled with PlantUML (no network needed)
```

**Legend:** dark blue = person, blue = this system / its parts, gray = external system, cylinder = data store, dashed box = system or container boundary.

---

## Level 1: System Context

Who uses the pipeline and which outside systems it depends on.

```mermaid
flowchart TB
    marketer["<b>Campaign marketer</b><br/>[Person]<br/>Writes briefs per market,<br/>reviews and approves creatives"]
    legal["<b>Legal / brand reviewer</b><br/>[Person]<br/>Owns legal rules and<br/>brand guidelines"]

    pipeline["<b>Creative Automation Pipeline</b><br/>[Software System]<br/>Brief in, localized on-brand creatives out<br/>for every product, aspect ratio and locale,<br/>with legal and brand QA"]

    claude["<b>Anthropic Claude API</b><br/>[External System]<br/>Prompt writing, transcreation,<br/>legal second pass, vision QA"]
    imagegen["<b>GenAI image service</b><br/>[External System]<br/>Adobe Firefly Services,<br/>OpenAI GPT Image or Google Imagen"]
    storage[("<b>Asset storage</b><br/>[External System]<br/>Local disk or Amazon S3")]
    social["<b>Social ad platforms</b><br/>[External System]<br/>Meta, TikTok, YouTube<br/>(future integration)"]

    marketer -->|"Edits brief, runs campaigns,<br/>approves creatives (Studio UI or CLI)"| pipeline
    legal -->|"Maintains legal_rules.yaml<br/>and brand.yaml"| pipeline
    pipeline -->|"Copy and review requests<br/>[HTTPS, JSON schema output]"| claude
    pipeline -->|"Generates missing heroes<br/>[HTTPS]"| imagegen
    pipeline -->|"Reads assets,<br/>writes creatives and reports"| storage
    storage -.->|"Approved creatives uploaded<br/>(manual today)"| social

    classDef person fill:#08427b,stroke:#052e56,color:#fff
    classDef system fill:#1168bd,stroke:#0b4884,color:#fff
    classDef ext fill:#999999,stroke:#6b6b6b,color:#fff
    class marketer,legal person
    class pipeline system
    class claude,imagegen,storage,social ext
```

**Key points**
- The system has two human roles with different ownership: marketers own briefs and approvals, legal/brand owns the rule files. Rules live in YAML so they can be reviewed and versioned without touching code.
- Every external dependency is optional at runtime: no Claude key means template fallbacks; no image key means the offline mock provider.

---

## Level 2: Containers

The deployable and data pieces inside the system boundary. There are two runtime containers, a Streamlit web UI and a CLI, and both run the same `creative_pipeline` engine; the rest are file-based data stores.

```mermaid
flowchart LR
    marketer["<b>Campaign marketer</b><br/>[Person]"]
    legal["<b>Legal / brand reviewer</b><br/>[Person]"]

    subgraph sys["Creative Automation Pipeline"]
        direction TB
        ui["<b>Studio UI</b><br/>[Container: Streamlit web app]<br/>Brief form, live run log,<br/>review queue, ZIP export"]
        cli["<b>Pipeline CLI</b><br/>[Container: Python 3.10+]<br/>Validates briefs, runs campaigns,<br/>CI-friendly exit codes 0-4"]
        briefs[("<b>Campaign briefs</b><br/>[YAML / JSON]<br/>Products, market, audience,<br/>message, locales, ratios")]
        config[("<b>Configuration</b><br/>[YAML]<br/>brand.yaml, legal_rules.yaml")]
        library[("<b>Asset library</b><br/>[Local folder]<br/>Uploaded heroes, logo, fonts")]
        outputs[("<b>Output store</b><br/>[Local folder or S3]<br/>Creatives by product/ratio, asset cache,<br/>reports, approvals, log")]
    end

    claude["<b>Anthropic Claude API</b><br/>[External System]"]
    imagegen["<b>GenAI image service</b><br/>[External System]<br/>Firefly / OpenAI / Imagen"]

    marketer -->|"Authors"| briefs
    marketer -->|"Edits brief, runs, approves<br/>[browser]"| ui
    marketer -.->|"Automation<br/>[terminal or CI]"| cli
    ui -->|"Reads"| briefs
    ui -->|"Reads"| config
    ui -->|"Reuses existing assets"| library
    ui -->|"Writes creatives, cache,<br/>reports, approvals"| outputs
    ui -->|"Claude + image calls<br/>[HTTPS]"| claude
    ui -->|"[HTTPS]"| imagegen
    legal -->|"Maintains"| config
    cli -->|"Reads"| briefs
    cli -->|"Reads"| config
    cli -->|"Reuses existing assets"| library
    cli -->|"Writes creatives,<br/>cache, reports"| outputs
    cli -->|"Prompts, transcreation,<br/>legal + vision review [HTTPS]"| claude
    cli -->|"Generates missing heroes<br/>[HTTPS]"| imagegen

    classDef person fill:#08427b,stroke:#052e56,color:#fff
    classDef container fill:#438dd5,stroke:#2e6295,color:#fff
    classDef ext fill:#999999,stroke:#6b6b6b,color:#fff
    class marketer,legal person
    class ui,cli,briefs,config,library,outputs container
    class claude,imagegen ext
    style sys fill:none,stroke:#444,stroke-dasharray:5 5
```

**Key points**
- **Same engine, two front ends:** the Studio and the CLI both call `pipeline.run()`. The UI adds input forms and approvals; it holds no pipeline logic, so CI runs and UI runs produce identical output.
- **Scaling path:** `run()` is a pure function of brief + config. In production it moves behind a queue (SQS / Pub/Sub) with stateless workers; the output store is already abstracted for S3.
- **Cost control lives in the data layer:** the generated-asset cache in the output store is keyed by provider + the brief inputs that shape the image (not the LLM-written prompt, which varies run to run), so reruns and extra locales reuse heroes instead of paying again.

---

## Level 3: Components (the engine inside both containers)

The modules of the `creative_pipeline` package and the two entry points that use it.

```mermaid
flowchart TB
    subgraph pkg["creative_pipeline package, plus entry points"]
        direction TB
        app["<b>Studio UI</b><br/>[app.py, Streamlit]<br/>Forms, live log, gallery,<br/>approve / reject, export"]
        cli["<b>CLI</b><br/>[cli.py]<br/>run / validate,<br/>exit codes 0-4"]
        rev["<b>Review and export</b><br/>[review.py]<br/>approvals.json,<br/>ZIP + manifest"]
        orch["<b>Orchestrator</b><br/>[pipeline.py]<br/>Copy, legal gate, heroes,<br/>compose, QA, report"]
        models["<b>Brief and brand models</b><br/>[models.py, Pydantic]<br/>Schema validation"]
        llm["<b>Copywriter</b><br/>[llm.py]<br/>Claude with JSON-schema output,<br/>deterministic fallbacks"]
        compliance["<b>Compliance checks</b><br/>[compliance.py]<br/>Legal rules pre-generation;<br/>logo, palette, contrast, safe zone"]
        assets["<b>Asset resolver</b><br/>[assets.py]<br/>Reuse, cache, then generate;<br/>retry and fail fast"]
        providers["<b>Image providers</b><br/>[providers/*]<br/>Firefly, OpenAI, Gemini, Mock;<br/>model auto-discovery"]
        compose["<b>Compositor</b><br/>[compose.py, Pillow]<br/>Stack / split layouts,<br/>headline auto-fit, logo, CTA"]
        storage["<b>Storage</b><br/>[storage.py]<br/>LocalStorage, S3Storage"]
        report["<b>Reporter</b><br/>[report.py]<br/>report.json, report.html, run.log"]
    end

    briefs[("Campaign briefs")]
    config[("Configuration")]
    library[("Asset library")]
    outputs[("Output store")]
    claude["<b>Claude API</b><br/>[External]"]
    imagegen["<b>GenAI image service</b><br/>[External]"]

    cli -->|"run(brief, options)"| orch
    app -->|"run(brief, options)"| orch
    app -->|"Approve, reject,<br/>export"| rev
    rev -->|"Reads reports,<br/>writes approvals"| outputs
    orch -->|"Load + validate"| models
    models --> briefs
    models -->|"brand.yaml"| config
    orch -->|"Prompt, localize,<br/>legal + vision review"| llm
    llm -->|"Messages API"| claude
    orch -->|"Legal gate,<br/>brand checks"| compliance
    compliance -->|"legal_rules.yaml"| config
    orch -->|"Resolve hero<br/>per product"| assets
    assets -->|"Look up"| library
    assets -->|"Generate if missing"| providers
    providers -->|"Image API"| imagegen
    assets -->|"Cache by brief inputs"| storage
    orch -->|"Hero x ratio x locale"| compose
    orch -->|"Write creatives"| storage
    orch --> report
    report -->|"Write reports"| storage
    storage --> outputs

    classDef component fill:#85bbf0,stroke:#5d82a8,color:#000
    classDef ext fill:#999999,stroke:#6b6b6b,color:#fff
    classDef store fill:#438dd5,stroke:#2e6295,color:#fff
    class app,cli,rev,orch,models,llm,compliance,assets,providers,compose,storage,report component
    class claude,imagegen ext
    class briefs,config,library,outputs store
    style pkg fill:none,stroke:#444,stroke-dasharray:5 5
```

**Key points**
- **Two seams for vendor change:** `ImageProvider` and `Storage` are the only interfaces that touch vendors. Adding Firefly in production, or Azure Blob instead of S3, is one new class plus config.
- **Deterministic before probabilistic:** compliance rules run locally before Claude's review, and pixel checks run before Claude's vision QA. The LLM adds judgment on top of auditable checks; it is never the only gate.
- **Every Claude call degrades gracefully:** structured-output request first, JSON-in-text fallback second, deterministic template third.

---

## Dynamic view: one campaign run

```mermaid
sequenceDiagram
    autonumber
    actor M as Campaign marketer
    participant CLI as Studio UI or CLI
    participant C as Claude API
    participant L as Asset library
    participant O as Output store
    participant G as GenAI image service

    M->>CLI: Validate brief and click Run (or: python -m creative_pipeline run brief.yaml)
    CLI->>CLI: Validate brief + brand (Pydantic)
    CLI->>C: Transcreate copy for locales without approved copy
    CLI->>CLI: Legal rules (local, deterministic)
    CLI->>C: Legal second pass
    alt blocking legal finding
        CLI-->>M: Stop, exit 2, nothing generated
    end
    loop each product (parallel)
        CLI->>L: Existing hero?
        alt not in library
            CLI->>O: Cached generated hero?
            alt cache miss
                CLI->>C: Write art-direction prompt
                CLI->>G: Generate one square master hero
                CLI->>O: Cache hero by brief inputs
            end
        end
    end
    loop each product x ratio x locale
        CLI->>CLI: Compose layout, run pixel brand checks
    end
    opt --vision-qa
        CLI->>C: Review each creative (parallel)
    end
    CLI->>O: Creatives, report.json, report.html, run.log
    M->>CLI: Review gallery, approve or reject each creative
    CLI->>O: approvals.json
    M->>CLI: Export approved creatives as ZIP + manifest
```

---

## Deployment notes (beyond the POC)

| Concern | POC today | Production direction |
|---|---|---|
| Runtime | Local Streamlit Studio and CLI | Web app plus queue workers; CLI kept for CI and batch jobs |
| Trigger | Manual command | Brief upload event (S3 / DAM webhook) or campaign tool API |
| Storage | Local folder, optional S3 | S3 or Adobe Experience Manager Assets as the DAM |
| Secrets | `.env` file | Secrets manager (AWS Secrets Manager, Vault) |
| Image generation | OpenAI / Gemini, Firefly adapter ready | Firefly Services under the customer's enterprise agreement |
| Review | Single-user Studio review queue (`approvals.json`) | Multi-user approvals with roles, comments and regional sign-off |
| Publishing | Manual upload | Meta / TikTok marketing APIs; performance data fed back for A/B selection |
