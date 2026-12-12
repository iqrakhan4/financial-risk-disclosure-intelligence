# LLM disclosure extractor — setup and use

FinScope has two ways to read emissions figures out of sustainability-report PDFs:

| | Rule-based parser (`src/esg/extract.py`) | LLM extractor (`src/esg/llm_extract.py`) |
|---|---|---|
| How | Regex over table rows: label, year header, unit | Claude (Anthropic API) reads the 4 most relevant pages and returns JSON |
| Needs | Nothing | An Anthropic API key (pay-as-you-go; small for 4 reports) |
| Strength | Exact and free on layouts it was written for | Copes with new layouts and wording without new code |
| Weakness | Breaks on a new table layout | Can misread or invent a number, so every value is checked |

Both produce the same records and both go through the same **citation check**: the quote must be on the cited
page and must contain the number. Anything that fails is stored as `rejected` and never shown as a fact.
Missing figures stay missing — never zero.

---

## 1. Get an API key (about 10 minutes)

1. Go to **console.anthropic.com** and sign up (Google sign-in works).
2. **Billing** → add a card and buy the minimum credit. One full run over the 4 reports sends roughly
   4 × 4 pages ≈ 25–35K input tokens and gets back a few thousand tokens; check the current prices on the
   Anthropic pricing page. Re-runs are free because replies are cached (step 4).
3. **API keys** → *Create key* → name it `finscope` → copy it (starts with `sk-ant-`). You only see it once.
4. Optional but sensible: **Limits** → set a low monthly spend limit (for example $5).

## 2. Put the key in `.env` (never in code, never on GitHub)

```bash
copy .env.example .env        # macOS/Linux: cp .env.example .env   (skip if you already have .env)
```
Open `.env` and fill in:
```
ANTHROPIC_API_KEY=sk-ant-...your key...
# LLM_MODEL=claude-sonnet-5-5   (default)  or  claude-haiku-5-5  (cheaper, faster)
```
`.env` is listed in `.gitignore`, so `git status` must never show it. If it ever does, stop and do not commit.
If a key is leaked, delete it in the console and make a new one.

## 3. Install and run

```bash
pip install -r requirements.txt          # includes anthropic and python-dotenv
python -m src.esg.run_esg                # rules + LLM, scored side by side (~30 s for 4 reports)
```
Or as part of everything: `python run_pipeline.py` (add `--no-llm` to skip it).

The console prints one line per extractor, for example:
```
  rules: 36/36 disclosed values found, precision 100%, recall 100%, invented for 'not disclosed': 0, citations verified 100%
  llm:   ../36 disclosed values found, precision ..%, recall ..%, invented for 'not disclosed': .., citations verified ..%
```

## 4. Where the results are

| File / table | What is in it |
|---|---|
| `reports/esg_evaluation.json` | Score per extractor against the 42-item answer key, values rejected by the citation check, and **agreement** between rules and LLM |
| `reports/llm_usage.json` | Model, pages sent per report, input/output tokens, items the code dropped and why |
| `data/lake/llm_cache/` | The raw reply for each report. Re-runs read from here and cost nothing. Delete the folder, or run `python -m src.esg.run_esg --fresh`, to call the API again |
| `esg.fact_esg_disclosures` | Every value with `extractor = rules` or `llm` and its review status |
| Streamlit → *ESG disclosures* | Score table, agreement, a switch between extractors, and the reviewer button |

## 5. How to read the result honestly

* **Recall / precision** come from the hand-labelled answer key in `data/labels/esg_ground_truth.csv`.
* **Invented for 'not disclosed'** is the hallucination test: J&J and Microsoft show some figures only as charts
  or percentages. The right answer is *nothing*. Any number here is a made-up value.
* **Rejected by citation check** counts values whose quote was not on the page — the safety net working.
* The rule-based parser was written while looking at these 4 reports, so its 100% is not an independent test.
  The LLM was not tuned on them, which makes it the fairer test of how this would work on a new report.
* Write down the numbers you get. Those are the ones to quote in an interview, with the model name and date.

## 6. Trying it on a new report

1. Save the PDF into `data/raw/reports/`.
2. Add its file name and ticker to `TICKER_OF` in `src/esg/extract.py`.
3. Run `python -m src.esg.run_esg`. The LLM will usually find values the parser misses on a new layout;
   check them in the Streamlit review page before marking them verified.
4. To score it, add rows for that report to `data/labels/esg_ground_truth.csv` (copy the format).

## 7. Troubleshooting

| Message | Fix |
|---|---|
| `LLM extractor: skipped: no ANTHROPIC_API_KEY` | `.env` missing, key line empty, or you ran from another folder. Run from the repo root. |
| `AuthenticationError` / 401 | Key copied wrong or deleted. Make a new one. |
| `PermissionDeniedError` / credit balance too low | Add credit under Billing. |
| `NotFoundError` for the model | Model name changed. Set `LLM_MODEL` in `.env` to a current model from the Anthropic docs. |
| `RateLimitError` | Wait a minute and re-run; finished reports are cached. |
| Network or SSL error at work | Company networks may block api.anthropic.com. Try from home. |

## 8. What the code does (for interview questions)

1. `candidate_pages()` ranks pages by GHG words, years and numbers and keeps the top 4, so only a few pages are sent.
2. The prompt (`INSTRUCTIONS` in `llm_extract.py`) asks for JSON with year, metric, value, unit, page and an
   exact quote, and forbids estimating, converting or using zero. `temperature=0` keeps replies stable.
3. `validate()` drops anything with an unknown metric, a non-positive value, an odd year, a page that was not sent,
   no quote, or a duplicate — and records why.
4. `verify()` (shared with the parser) checks the quote is really on that page and contains the number.
5. `run_esg.py` scores both extractors and reports where they agree.
6. Tests in `tests/test_llm_extract.py` use a fake reply, so CI checks all of this with no key and no cost.
