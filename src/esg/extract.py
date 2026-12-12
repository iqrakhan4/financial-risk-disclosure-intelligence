"""Evidence-backed extraction of greenhouse-gas disclosures from sustainability report PDFs.

A rule-based table parser finds 'Scope 1 / Scope 2 / Scope 3' rows, reads the year header above
them and the unit ('000 metric tonnes, thousand MT CO2e ...), and keeps the page and the exact text
each number came from.

Verification: the quote must appear on the cited page and the number must appear in the quote.
Anything that fails is kept as 'rejected', never loaded as a fact. If nothing is found the result is
'not disclosed' - a missing number is NEVER turned into zero.
"""
import json
import re
from dataclasses import asdict, dataclass

import pypdf

from src.config import RAW_DIR, ROOT

REPORTS = RAW_DIR / "reports"
CACHE = ROOT / "data" / "lake" / "pdf_text"
TICKER_OF = {"2025-ups-gri.pdf": "UPS", "cp-2025-ssi-report.pdf": "CL",
             "consolidated-2025-health-for-humanity-report-jnj.pdf": "JNJ",
             "2025-Microsoft-Environmental-Sustainability-Report-PDF.pdf": "MSFT"}
METRICS = ["scope1", "scope2_market", "scope2_location", "scope1_2", "scope3"]


@dataclass
class Disclosure:
    ticker: str
    report_file: str
    reporting_year: int
    metric: str
    value: float
    unit: str
    page: int
    quote: str
    extractor: str
    confidence: float
    citation_verified: bool = False


def norm(s):
    return re.sub(r"\s+", " ", s.replace(" ", " ").replace("\t", " ").replace(" ", " ")).strip()


def pages(pdf_name):
    """Page texts, cached as JSON so PDFs are parsed once."""
    CACHE.mkdir(parents=True, exist_ok=True)
    cache = CACHE / (pdf_name + ".json")
    if cache.exists():
        return json.loads(cache.read_text())
    reader = pypdf.PdfReader(str(REPORTS / pdf_name))
    texts = [norm(p.extract_text() or "") for p in reader.pages]
    cache.write_text(json.dumps(texts))
    return texts


def candidate_pages(texts, top=4):
    """Score pages by GHG keywords; tables score higher than narrative mentions."""
    scored = []
    for i, t in enumerate(texts, 1):
        s = (3 * len(re.findall(r"scope\s*1\b", t, re.I)) + 2 * len(re.findall(r"scope\s*2", t, re.I))
             + 2 * len(re.findall(r"(co2e|co₂e|metric\s*tons|tonnes)", t, re.I))
             + len(re.findall(r"\b20[12]\d\b", t)) + len(re.findall(r"\d{1,3},\d{3}", t)))
        if re.search(r"scope\s*1", t, re.I):
            scored.append((s, i))
    return [i for _, i in sorted(scored, reverse=True)[:top]]


# ------------------------------------------------------------------ rule-based extractor
ROW_PATTERNS = [  # (metric, regex for the row label) - order matters: specific before general
    ("scope1_2", r"(?:gross\s+)?(?:total\s+)?scope\s*1\s*(?:and|&)\s*2(?!\s*,)"),
    ("scope2_location", r"(?:gross\s+global\s+)?scope\s*2\s*emissions\s*\(location[- ]?based\)|scope\s*2\s*\(location[- ]?based\)"),
    ("scope2_market", r"(?:gross\s+global\s+)?scope\s*2\s*emissions\s*\(market[- ]?based\)|scope\s*2\s*\(market[- ]?\s*based\)"),
    ("scope1", r"scope\s*1\b(?:\s*\(including\s+fugitives\)\*?)?(?!\s*(?:and|&|,|-))"),
    ("scope3", r"scope\s*3\b(?:\s*emissions)?\*?(?!\s*(?:emissions\s+category|category))"),
]
UNIT_PATTERNS = [(r"'?000\s*metric\s*tonnes|thousand\s*(?:mt|metric\s*tons?)\s*co2e|\('000\s*tonnes\)", "thousand tCO2e"),
                 (r"million\s*metric\s*tons", "million tCO2e"), (r"metric\s*tons?\s*co2e|mtco2e|tco2e", "tCO2e")]


def _years_header(text_before):
    """Most recent line-like run of 3+ years before a row, e.g. '2020 2021 2022 2023 2024 2025'
    or '2025 2024 % Change (2025/2024) Base Year (2020)'."""
    cands = list(re.finditer(r"((?:\b20[12]\d\b[^0-9]{0,40}?){2,}\b20[12]\d\b(?:\))?)", text_before[-400:]))
    if not cands:
        return []
    header = cands[-1].group(1)
    header = re.sub(r"\(20[12]\d/20[12]\d\)", "", header)        # drop '(2025/2024)' change labels
    return [int(y) for y in re.findall(r"\b(20[12]\d)\b", header)]


def _numbers_after(text, start, n):
    seg = text[start:start + 220]
    seg = re.sub(r"\(?-?\d+(?:\.\d+)?\)?\s*%", " ", seg)            # drop percentages like (15.1)%
    nums = re.findall(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(?![\w%])", seg)
    return [float(x.replace(",", "")) for x in nums[:n]]


def _unit(text):
    for pat, unit in UNIT_PATTERNS:
        if re.search(pat, text, re.I):
            return unit
    return None


def rules_extract(pdf_name):
    """Collect every matching table row on the best pages. When a report shows the same metric for
    several business units and for the whole company, the company total is the largest value, so the
    largest candidate per (year, metric) is kept."""
    texts = pages(pdf_name)
    cands = []
    for rank, pno in enumerate(candidate_pages(texts)):
        t = texts[pno - 1]
        unit = _unit(t)
        if not unit:
            continue
        taken = []
        for metric, pat in ROW_PATTERNS:
            for m in re.finditer(pat, t, re.I):
                if any(a <= m.start() < b for a, b in taken):
                    continue
                years = _years_header(t[:m.start()])
                if len(years) < 2:
                    continue
                nums = _numbers_after(t, m.end(), len(years))
                if len(nums) != len(years):
                    continue
                taken.append((m.start(), m.end()))
                quote = t[m.start(): m.end() + 120]
                for y, v in zip(years, nums):
                    cands.append((y, metric, v, rank, Disclosure(TICKER_OF.get(pdf_name, "?"), pdf_name, y, metric, v,
                                                                 unit, pno, quote[:200], "rules", 0.8)))
    best = {}
    for y, metric, v, rank, d in cands:
        k = (y, metric)
        if k not in best or v > best[k][0] or (v == best[k][0] and rank < best[k][1]):
            best[k] = (v, rank, d)
    return [d for _, _, d in best.values()]


# ------------------------------------------------------------------ verification
def verify(d: Disclosure):
    """The quote must be on the cited page and must contain the number (with or without thousands commas)."""
    texts = pages(d.report_file)
    if not (1 <= d.page <= len(texts)):
        return False
    page = norm(texts[d.page - 1]).lower()
    q = norm(d.quote).lower()
    on_page = q[:60] in page
    v = d.value
    forms = {f"{v:,.0f}", f"{v:.0f}", f"{v:,.1f}", f"{v:.1f}"} if v == int(v) else {f"{v}", f"{v:,}"}
    has_number = any(f in d.quote for f in forms)
    return bool(on_page and has_number)


def to_dict(d):
    return asdict(d)
