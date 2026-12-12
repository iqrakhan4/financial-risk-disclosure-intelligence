"""LLM extractor for greenhouse-gas disclosures (Anthropic Claude API).

It produces the SAME output as the rule-based parser (a list of Disclosure records), and every value
goes through the SAME citation check afterwards, so the two can be scored side by side.

How it works
  1. Pick the 4 pages most likely to hold the emissions table (same page ranking as the parser).
  2. Send only those pages, numbered, with strict instructions: return JSON, copy a verbatim quote and
     the page number for every value, leave out anything not written as a number, never guess.
  3. Validate the reply: known metric names, plausible years, positive numbers, page must be one of
     the pages that were sent. Anything else is dropped and counted.
  4. Back in run_esg.py, verify() checks the quote is really on the cited page and contains the number.
     A made-up number or quote fails here and is stored as 'rejected', never as a fact.

Cost control and repeatability
  * Replies are cached in data/lake/llm_cache/ by report, model and prompt version, so re-running the
    pipeline does not call the API again (delete the cache folder to force a fresh call).
  * Token usage per report is written to reports/llm_usage.json.

Setup: docs/llm_setup.md. Needs ANTHROPIC_API_KEY in .env. Without a key the extractor is skipped
and the rest of the pipeline runs normally.
"""
import hashlib
import json
import os
import re

from src.config import LAKE_DIR
from src.esg.extract import METRICS, TICKER_OF, Disclosure, candidate_pages, pages

PROMPT_VERSION = "v1"
DEFAULT_MODEL = "claude-sonnet-5-5"
CACHE_DIR = LAKE_DIR / "llm_cache"
PAGE_CHARS = 6000          # per page sent; emissions tables fit well inside this

SYSTEM = """You extract greenhouse-gas emission figures from pages of a company sustainability report.
You are careful and literal: you only report numbers that are written on the pages you are given."""

INSTRUCTIONS = """Read the report pages below and return every greenhouse-gas emission figure you find for these metrics:
  scope1           Scope 1 (direct) emissions
  scope2_market    Scope 2 emissions, market-based
  scope2_location  Scope 2 emissions, location-based
  scope1_2         Scope 1 and 2 combined
  scope3           Scope 3 (value chain) emissions, total only

Return ONLY a JSON list, no other text. Each item:
  {{"reporting_year": 2024, "metric": "scope1", "value": 1234.5, "unit": "unit exactly as written",
    "page": 12, "quote": "exact text copied from that page, containing the label and the number"}}

Rules
- Copy the quote character for character from the page, including the number as printed.
- "page" must be one of the page numbers shown in the [page N] markers.
- Report the company total, not a business unit or a single category.
- If a figure appears only in a chart, as a percentage change, or not at all, leave it out.
- Never estimate, convert, add up or fill a gap. Never use 0 for a missing value.
- If you find nothing, return [].

Pages:
{pages}"""


def api_key():
    return os.getenv("ANTHROPIC_API_KEY", "").strip()


def model_name():
    return os.getenv("LLM_MODEL", DEFAULT_MODEL)


def build_prompt(texts, page_numbers):
    body = "\n\n".join(f"[page {p}]\n{texts[p - 1][:PAGE_CHARS]}" for p in page_numbers)
    return INSTRUCTIONS.format(pages=body)


def _client():
    import anthropic                                     # imported here so the package stays optional
    return anthropic.Anthropic(api_key=api_key(), max_retries=3, timeout=120)


def call_llm(prompt, model):
    """One API call. Returns (reply_text, usage_dict)."""
    msg = _client().messages.create(model=model, max_tokens=4000, temperature=0, system=SYSTEM,
                                    messages=[{"role": "user", "content": prompt}])
    text = "".join(block.text for block in msg.content if getattr(block, "type", "text") == "text")
    usage = {"input_tokens": getattr(msg.usage, "input_tokens", None),
             "output_tokens": getattr(msg.usage, "output_tokens", None)}
    return text, usage


def parse_reply(text):
    """Pull the JSON list out of the reply, tolerating ```json fences or a sentence around it."""
    text = re.sub(r"```(?:json)?", "", text)
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end <= start:
        return []
    try:
        items = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return []
    return [it for it in items if isinstance(it, dict)]


def to_number(v):
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        return None


def validate(items, pdf_name, allowed_pages):
    """Turn raw JSON items into Disclosure records. Returns (records, dropped_reasons)."""
    out, dropped = [], []
    for it in items:
        metric, value = it.get("metric"), to_number(it.get("value"))
        try:
            year, page = int(it.get("reporting_year")), int(it.get("page"))
        except (TypeError, ValueError):
            dropped.append("year or page not a number"); continue
        quote = str(it.get("quote") or "").strip()
        if metric not in METRICS:
            dropped.append(f"unknown metric {metric!r}"); continue
        if value is None or value <= 0:
            dropped.append("value missing or not positive"); continue
        if not 2015 <= year <= 2026:
            dropped.append(f"implausible year {year}"); continue
        if page not in allowed_pages:
            dropped.append(f"page {page} was not sent"); continue
        if not quote:
            dropped.append("no quote"); continue
        out.append(Disclosure(TICKER_OF.get(pdf_name, "?"), pdf_name, year, metric, value,
                              str(it.get("unit") or ""), page, quote[:300], "llm", 0.9))
    # one value per (year, metric): keep the first, as the parser does with its ranking
    seen, unique = set(), []
    for d in out:
        if (d.reporting_year, d.metric) not in seen:
            seen.add((d.reporting_year, d.metric)); unique.append(d)
        else:
            dropped.append("duplicate year and metric")
    return unique, dropped


def llm_extract(pdf_name, model=None, use_cache=True):
    """Returns (records, info) or (None, info) when no API key is set."""
    model = model or model_name()
    if not api_key():
        return None, {"status": "skipped: no ANTHROPIC_API_KEY"}
    texts = pages(pdf_name)
    sel = candidate_pages(texts)
    prompt = build_prompt(texts, sel)
    key = hashlib.sha256(f"{PROMPT_VERSION}|{model}|{prompt}".encode()).hexdigest()[:16]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / f"{pdf_name}.{key}.json"
    if use_cache and cache.exists():
        saved = json.loads(cache.read_text())
        reply, usage, cached = saved["reply"], saved["usage"], True
    else:
        reply, usage = call_llm(prompt, model)
        cache.write_text(json.dumps({"model": model, "prompt_version": PROMPT_VERSION, "pages_sent": sel,
                                     "reply": reply, "usage": usage}, indent=2))
        cached = False
    records, dropped = validate(parse_reply(reply), pdf_name, set(sel))
    return records, {"status": "ran", "model": model, "pages_sent": sel, "from_cache": cached,
                     "usage": usage, "values_returned": len(records) + len(dropped), "dropped": dropped}
