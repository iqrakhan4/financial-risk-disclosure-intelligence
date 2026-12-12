"""The LLM extractor, tested with a fake API reply (no key, no network, no cost)."""
import json

import pytest

from src.esg import extract, llm_extract
from src.esg.extract import verify

PDF = "2025-ups-gri.pdf"                       # any name in TICKER_OF
PAGES = ["Cover page. Our purpose.",
         "GHG emissions (metric tons CO2e) 2023 2024 Scope 1 13,100,000 12,800,000 Scope 2 (market-based) 1,050,000 990,000",
         "Water use and waste."]


@pytest.fixture
def fake_report(monkeypatch, tmp_path):
    monkeypatch.setattr(extract, "pages", lambda name: PAGES)
    monkeypatch.setattr(llm_extract, "pages", lambda name: PAGES)
    monkeypatch.setattr(llm_extract, "CACHE_DIR", tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")


def reply(items):
    return "Here is the data:\n```json\n" + json.dumps(items) + "\n```", {"input_tokens": 900, "output_tokens": 120}


GOOD = {"reporting_year": 2024, "metric": "scope1", "value": "12,800,000", "unit": "metric tons CO2e", "page": 2,
        "quote": "Scope 1 13,100,000 12,800,000"}
INVENTED = {"reporting_year": 2024, "metric": "scope3", "value": 45000000, "unit": "metric tons CO2e", "page": 2,
            "quote": "Scope 3 45,000,000"}


def test_no_key_means_skipped(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    records, info = llm_extract.llm_extract(PDF)
    assert records is None and info["status"].startswith("skipped")


def test_reply_is_parsed_and_checked(fake_report, monkeypatch):
    monkeypatch.setattr(llm_extract, "call_llm", lambda prompt, model: reply([GOOD, INVENTED]))
    records, info = llm_extract.llm_extract(PDF)
    assert info["status"] == "ran" and len(records) == 2
    good, invented = sorted(records, key=lambda d: d.metric)
    assert good.value == 12_800_000 and good.extractor == "llm"
    assert verify(good) is True            # quote is on page 2 and contains the number
    assert verify(invented) is False       # number and quote are not in the report -> rejected


def test_bad_items_are_dropped(fake_report, monkeypatch):
    bad = [dict(GOOD, metric="scope4"), dict(GOOD, value=0), dict(GOOD, page=7), dict(GOOD, quote=""),
           dict(GOOD, reporting_year=1990), GOOD, GOOD]
    monkeypatch.setattr(llm_extract, "call_llm", lambda prompt, model: reply(bad))
    records, info = llm_extract.llm_extract(PDF)
    assert len(records) == 1 and len(info["dropped"]) == 6


def test_cached_reply_is_reused(fake_report, monkeypatch):
    calls = []
    def fake(prompt, model):
        calls.append(1)
        return reply([GOOD])
    monkeypatch.setattr(llm_extract, "call_llm", fake)
    llm_extract.llm_extract(PDF)
    _, info = llm_extract.llm_extract(PDF)
    assert len(calls) == 1 and info["from_cache"] is True
    llm_extract.llm_extract(PDF, use_cache=False)
    assert len(calls) == 2


def test_unparseable_reply_gives_nothing():
    assert llm_extract.parse_reply("Sorry, I could not find any figures.") == []
    assert llm_extract.parse_reply("[{broken json") == []


def test_prompt_only_contains_sent_pages():
    prompt = llm_extract.build_prompt(PAGES, [2])
    assert "[page 2]" in prompt and "[page 1]" not in prompt and "Never estimate" in prompt
