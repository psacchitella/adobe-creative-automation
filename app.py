"""Creative Automation Studio: a thin Streamlit UI over the same pipeline the CLI runs.

    streamlit run app.py

Four steps, one tab each: Brief -> Run -> Review -> Export. Everything heavy happens in
creative_pipeline; this file only collects input, shows progress and records decisions.
"""
from __future__ import annotations

import logging
import os
import queue
import threading
import time
from pathlib import Path

import pandas as pd
import streamlit as st
import yaml
from pydantic import ValidationError

from creative_pipeline import review
from creative_pipeline.assets import GenerationError
from creative_pipeline.models import SUPPORTED_RATIOS, CampaignBrief
from creative_pipeline.pipeline import ROOT, LegalBlock, RunOptions, run
from creative_pipeline.report import setup_console_logging

OUTPUT = ROOT / "output"
BRIEFS = ROOT / "briefs"
STATUS_COLOR = {"pass": "green", "warn": "orange", "fail": "red"}

st.set_page_config(page_title="Creative Automation Studio", page_icon=":art:", layout="wide")


@st.cache_resource
def _init_once() -> bool:
    """Load .env and configure logging once per server process, not on every rerun."""
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    setup_console_logging()
    logging.getLogger().setLevel(logging.INFO)
    return True


_init_once()
ss = st.session_state
ss.setdefault("brief", None)        # validated CampaignBrief
ss.setdefault("campaign", None)     # campaign_id of the run to review/export
ss.setdefault("last_run", None)     # summary of the most recent run in this session


def keys_available() -> dict[str, bool]:
    return {
        "Claude": bool(os.getenv("ANTHROPIC_API_KEY")),
        "OpenAI": bool(os.getenv("OPENAI_API_KEY")),
        "Gemini": bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")),
        "Firefly": bool(os.getenv("FIREFLY_CLIENT_ID") and os.getenv("FIREFLY_CLIENT_SECRET")),
    }


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.image(str(ROOT / "assets/brand/logo.png"), width=220)
    st.markdown("### Creative Automation Studio")
    st.caption("Brief in, localized on-brand social creatives out. Same engine as the CLI.")
    st.markdown("**Connected services**")
    for name, ok in keys_available().items():
        st.markdown(f"{':white_check_mark:' if ok else ':heavy_minus_sign:'} {name}")
    st.caption("Keys come from .env and are never displayed. With no keys the mock provider runs offline.")
    if ss.brief:
        st.divider()
        st.markdown(f"**Brief:** `{ss.brief.campaign_id}`")
    if ss.campaign:
        st.markdown(f"**Reviewing:** `{ss.campaign}`")

tab_brief, tab_run, tab_review, tab_export = st.tabs(["1. Brief", "2. Run", "3. Review", "4. Export"])


# ---------------------------------------------------------------- 1. brief
def _load_raw(source: str, upload) -> dict | None:
    if source == "upload":
        if upload is None:
            return None
        return yaml.safe_load(upload.getvalue().decode("utf-8"))  # YAML is a superset of JSON
    return yaml.safe_load((BRIEFS / source).read_text(encoding="utf-8"))


with tab_brief:
    st.subheader("Campaign brief")
    files = sorted(p.name for p in BRIEFS.glob("*") if p.suffix in (".yaml", ".yml", ".json"))
    c1, c2 = st.columns([2, 3])
    default = files.index("summer_glow_us.yaml") if "summer_glow_us.yaml" in files else 0
    choice = c1.selectbox("Start from", files + ["upload"], index=default,
                          format_func=lambda f: "Upload a brief file..." if f == "upload" else f)
    upload = c2.file_uploader("Brief file (YAML or JSON)", type=["yaml", "yml", "json"]) if choice == "upload" else None
    raw = _load_raw(choice, upload)

    if raw is None:
        st.info("Upload a brief to continue.")
    else:
        form_key = f"{choice}:{upload.name if upload else ''}"
        with st.form(f"brief_form_{form_key}"):
            a, b = st.columns(2)
            campaign_id = a.text_input("Campaign ID (slug)", raw.get("campaign_id", ""))
            campaign_name = b.text_input("Campaign name", raw.get("campaign_name", ""))
            target_region = a.text_input("Target region", raw.get("target_region", ""))
            target_market = b.text_input("Market code", raw.get("target_market", ""))
            target_audience = st.text_input("Target audience", raw.get("target_audience", ""))
            a, b = st.columns([3, 2])
            message = a.text_input("Campaign message (headline)", raw.get("campaign_message", ""))
            cta = b.text_input("Call to action", raw.get("cta", ""))
            a, b = st.columns(2)
            locales_txt = a.text_input("Locales (comma separated, English first)",
                                       ", ".join(raw.get("locales", ["en-US"])))
            ratios = b.multiselect("Aspect ratios (3 or more)", list(SUPPORTED_RATIOS),
                                   default=raw.get("aspect_ratios", ["1:1", "9:16", "16:9"]))

            st.markdown("**Products** (2 or more). Add rows at the bottom.")
            products_df = st.data_editor(
                pd.DataFrame(raw.get("products", []),
                             columns=["id", "name", "category", "description", "visual_notes", "hero_image"]
                             ).fillna("").astype(str),
                num_rows="dynamic", width="stretch", key=f"products_{form_key}",
                column_config={"hero_image": st.column_config.TextColumn("hero_image (optional path)")},
            )

            locales = [l.strip() for l in locales_txt.split(",") if l.strip()]
            approved = raw.get("localized_messages", {})
            st.markdown("**Approved local copy** (leave blank to have Claude transcreate it)")
            local_inputs = {}
            for loc in [l for l in locales if not l.lower().startswith("en")]:
                a, b = st.columns([3, 2])
                local_inputs[loc] = (
                    a.text_input(f"{loc} message", approved.get(loc, {}).get("message", "")),
                    b.text_input(f"{loc} CTA", approved.get(loc, {}).get("cta", "")),
                )
            if not local_inputs:
                st.caption("Only English locales: nothing to translate.")
            submitted = st.form_submit_button("Validate brief", type="primary")

        if submitted:
            products = []
            for row in products_df.to_dict("records"):
                row = {k: v for k, v in row.items() if isinstance(v, str) and v.strip()}
                if row:
                    products.append(row)
            data = {
                "campaign_id": campaign_id.strip(), "campaign_name": campaign_name,
                "brand": raw.get("brand", "config/brand.yaml"),
                "target_region": target_region, "target_market": target_market,
                "target_audience": target_audience, "campaign_message": message, "cta": cta,
                "locales": locales, "aspect_ratios": ratios, "products": products,
                "localized_messages": {loc: {"message": m, "cta": c or cta}
                                       for loc, (m, c) in local_inputs.items() if m.strip()},
            }
            try:
                ss.brief = CampaignBrief.model_validate(data)
                st.success(f"Brief is valid: {len(ss.brief.products)} products x "
                           f"{len(ss.brief.aspect_ratios)} ratios x {len(ss.brief.locales)} locales = "
                           f"{len(ss.brief.products) * len(ss.brief.aspect_ratios) * len(ss.brief.locales)} creatives. "
                           "Go to **2. Run**.")
            except ValidationError as e:
                ss.brief = None
                st.error("The brief has problems:")
                for err in e.errors():
                    st.markdown(f"- `{'.'.join(str(x) for x in err['loc']) or 'brief'}`: {err['msg']}")

        if ss.brief:
            st.download_button("Download brief as YAML",
                               yaml.safe_dump(ss.brief.model_dump(exclude_none=True), sort_keys=False, allow_unicode=True),
                               file_name=f"{ss.brief.campaign_id}.yaml")


# ---------------------------------------------------------------- 2. run
class _QueueHandler(logging.Handler):
    """Collects log lines from the pipeline (and its worker threads) for the live view."""

    def __init__(self, q: queue.Queue):
        super().__init__(logging.INFO)
        self.q = q
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S"))

    def emit(self, record):
        if record.name.startswith(("creative_pipeline",)):
            self.q.put(self.format(record))


def _run_in_background(brief: CampaignBrief, opts: RunOptions, log_box, status) -> dict:
    """Run the pipeline in a worker thread so the page can stream its log."""
    q: queue.Queue = queue.Queue()
    handler = _QueueHandler(q)
    logging.getLogger().addHandler(handler)
    outcome: dict = {}

    def work():
        try:
            outcome["result"] = run(brief, opts)
        except Exception as e:  # surfaced in the UI below
            outcome["error"] = e

    t = threading.Thread(target=work, daemon=True)
    t.start()
    lines: list[str] = []
    while t.is_alive() or not q.empty():
        while not q.empty():
            lines.append(q.get())
        log_box.code("\n".join(lines[-18:]) or "starting...", language=None)
        if lines:
            status.update(label=lines[-1].split(" ", 2)[-1][:110])
        time.sleep(0.3)
    logging.getLogger().removeHandler(handler)
    outcome["log"] = lines
    return outcome


with tab_run:
    st.subheader("Generate creatives")
    if not ss.brief:
        st.info("Validate a brief in **1. Brief** first.")
    else:
        keys = keys_available()
        b = ss.brief
        st.markdown(f"**{b.campaign_name or b.campaign_id}**: {len(b.products)} products, "
                    f"ratios {', '.join(b.aspect_ratios)}, locales {', '.join(b.locales)}")
        a, c, d = st.columns(3)
        provider = a.selectbox("Image provider", ["auto", "mock", "openai", "gemini", "firefly"],
                               help="auto = Firefly, then OpenAI, then Gemini, then offline mock, based on available keys")
        use_llm = c.toggle("Use Claude (copy, prompts, legal review)", value=keys["Claude"], disabled=not keys["Claude"])
        vision = d.toggle("Claude vision QA on every creative", value=False, disabled=not (keys["Claude"] and use_llm))
        allow_flags = st.checkbox("Continue even if copy hits a blocking legal rule", value=False)

        if st.button("Run pipeline", type="primary"):
            opts = RunOptions(provider=provider, use_llm=use_llm, vision_qa=vision,
                              output_dir=OUTPUT, allow_legal_flags=allow_flags)
            with st.status("Running...", expanded=True) as status:
                log_box = st.empty()
                outcome = _run_in_background(b, opts, log_box, status)
                err = outcome.get("error")
                if isinstance(err, LegalBlock):
                    status.update(label="Stopped by the legal gate. No images were generated.", state="error")
                elif err is not None:
                    status.update(label=f"Run failed: {err}", state="error")
                else:
                    status.update(label="Run complete", state="complete", expanded=False)

            if isinstance(err, LegalBlock):
                st.error("**Legal gate:** the copy contains blocking terms. Fix the brief, or tick the override above.")
                for f in err.findings:
                    st.markdown(f"- {f.detail}")
            elif isinstance(err, GenerationError):
                st.error(f"Image generation failed: {err}. Check keys/model, or choose the mock provider.")
            elif err is not None:
                st.exception(err)
            else:
                ss.campaign = b.campaign_id
                ss.last_run = review.load_report(OUTPUT, b.campaign_id)["summary"]

        if ss.last_run and ss.campaign == b.campaign_id:
            s = ss.last_run
            m = st.columns(5)
            m[0].metric("Creatives", s["creatives"])
            m[1].metric("Passed QA", s["status_counts"].get("pass", 0))
            m[2].metric("Reused / generated heroes",
                        f"{s['asset_sources'].get('input:library', 0) + s['asset_sources'].get('input:explicit', 0) + s['asset_sources'].get('cache', 0)}"
                        f" / {s['images_generated']}")
            m[3].metric("Est. GenAI cost", f"${s['est_generation_cost_usd']:.2f}")
            m[4].metric("Run time", f"{s['runtime_seconds']:.0f}s")
            st.success("Open **3. Review** to approve creatives.")


# ---------------------------------------------------------------- 3. review
def _decide(campaign: str, path: str, decision: str | None):
    review.set_decision(OUTPUT, campaign, path, decision)


def _review_tab():
    st.subheader("Review and approve")
    campaigns = review.list_campaigns(OUTPUT)
    if not campaigns:
        st.info("No runs yet. Generate creatives in **2. Run**.")
        return
    idx = campaigns.index(ss.campaign) if ss.campaign in campaigns else 0
    campaign = st.selectbox("Campaign run", campaigns, index=idx, key="review_campaign")
    ss.campaign = campaign
    rep = review.load_report(OUTPUT, campaign)
    decisions = review.load_decisions(OUTPUT, campaign)
    creatives = rep["creatives"]

    n_app = sum(1 for c in creatives if decisions.get(c["path"], {}).get("decision") == "approved")
    n_rej = sum(1 for c in creatives if decisions.get(c["path"], {}).get("decision") == "rejected")
    m = st.columns(4)
    m[0].metric("Creatives", len(creatives))
    m[1].metric("Approved", n_app)
    m[2].metric("Rejected", n_rej)
    m[3].metric("Awaiting review", len(creatives) - n_app - n_rej)

    with st.expander("Copy, legal findings and hero sources"):
        st.markdown("**Copy per locale**")
        st.dataframe(pd.DataFrame([{"locale": k, **v} for k, v in rep["copy"].items()]), hide_index=True, width="stretch")
        st.markdown("**Legal findings**")
        if rep["legal_findings"]:
            for f in rep["legal_findings"]:
                st.markdown(f"- :{STATUS_COLOR[f['status']]}[{f['status']}] {f['detail']}")
        else:
            st.markdown("No legal flags.")
        st.markdown("**Hero assets**")
        if rep["assets"]:
            st.dataframe(pd.DataFrame(rep["assets"])[["product", "source", "location"]], hide_index=True, width="stretch")
        else:
            st.markdown("None resolved.")

    if not creatives:
        st.warning("This run produced no creatives: it was stopped by the legal gate before any image "
                   "was generated. Fix the copy in **1. Brief** and run again.")
        return

    f = st.columns(5)
    products = f[0].multiselect("Product", sorted({c["product"] for c in creatives}))
    ratios_f = f[1].multiselect("Ratio", list(dict.fromkeys(c["ratio"] for c in creatives)))
    locales_f = f[2].multiselect("Locale", list(dict.fromkeys(c["locale"] for c in creatives)))
    qa_f = f[3].multiselect("QA status", ["pass", "warn", "fail"])
    dec_f = f[4].selectbox("Decision", ["all", "awaiting", "approved", "rejected"])

    def keep(c):
        d = decisions.get(c["path"], {}).get("decision")
        return ((not products or c["product"] in products) and (not ratios_f or c["ratio"] in ratios_f)
                and (not locales_f or c["locale"] in locales_f) and (not qa_f or c["status"] in qa_f)
                and (dec_f == "all" or (dec_f == "awaiting" and d is None) or d == dec_f))

    shown = [c for c in creatives if keep(c)]
    a, b = st.columns([1, 4])
    if a.button(f"Approve all passing ({sum(1 for c in shown if c['status'] == 'pass')})"):
        for c in shown:
            if c["status"] == "pass":
                review.set_decision(OUTPUT, campaign, c["path"], "approved")
        st.rerun()

    cols = st.columns(3)
    for i, c in enumerate(shown):
        d = decisions.get(c["path"], {}).get("decision")
        with cols[i % 3].container(border=True):
            st.image(str(OUTPUT / c["path"]), width="stretch")
            st.markdown(f"**{c['product_name']}** &middot; {c['ratio']} &middot; {c['locale']}")
            tags = st.columns([1, 1, 2])
            tags[0].badge(c["status"].upper(), color=STATUS_COLOR[c["status"]])
            if d:
                tags[1].badge(d, color="green" if d == "approved" else "red")
            vision_chk = next((k for k in c["checks"] if k["check"] == "qa:claude_vision"), None)
            if vision_chk:
                tags[2].caption(f"Claude: {vision_chk['detail'].split(';')[0]}")
            with st.expander("Checks"):
                for k in c["checks"]:
                    st.markdown(f"- :{STATUS_COLOR[k['status']]}[{k['status']}] **{k['check']}**: {k['detail']}")
                st.caption(f"Copy source: {c['copy_source']}")
            bcols = st.columns(3)
            bcols[0].button("Approve", key=f"a_{c['path']}", on_click=_decide,
                            args=(campaign, c["path"], "approved"), disabled=d == "approved", type="primary")
            bcols[1].button("Reject", key=f"r_{c['path']}", on_click=_decide,
                            args=(campaign, c["path"], "rejected"), disabled=d == "rejected")
            bcols[2].button("Clear", key=f"c_{c['path']}", on_click=_decide,
                            args=(campaign, c["path"], None), disabled=d is None, type="tertiary")
    if not shown:
        st.caption("No creatives match these filters.")


with tab_review:
    _review_tab()


# ---------------------------------------------------------------- 4. export
def _export_tab():
    st.subheader("Export")
    campaigns = review.list_campaigns(OUTPUT)
    if not campaigns:
        st.info("No runs to export yet.")
        return
    idx = campaigns.index(ss.campaign) if ss.campaign in campaigns else 0
    campaign = st.selectbox("Campaign run", campaigns, index=idx, key="export_campaign")
    which = st.radio("What to export", ["Approved only", "All creatives"], horizontal=True)
    only_approved = which == "Approved only"
    n_total = len(review.load_report(OUTPUT, campaign)["creatives"])
    if n_total == 0:
        st.warning("This run has no creatives (stopped by the legal gate).")
        return
    n_app = sum(1 for d in review.load_decisions(OUTPUT, campaign).values() if d["decision"] == "approved")
    n = n_app if only_approved else n_total
    st.markdown(f"**{n}** creatives, in `<product>/<ratio>/` folders, plus `manifest.json` "
                "with QA results and review decisions.")
    if n == 0:
        st.warning("Nothing approved yet. Approve creatives in **3. Review**, or export all.")
    else:
        data, count = review.build_export_zip(OUTPUT, campaign, only_approved)
        st.download_button(f"Download ZIP ({count} creatives)", data,
                           file_name=f"{campaign}_{'approved' if only_approved else 'all'}.zip",
                           mime="application/zip", type="primary")


with tab_export:
    _export_tab()
