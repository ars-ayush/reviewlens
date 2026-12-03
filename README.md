# ReviewLens — Product Review Analysis for Small E-Commerce Sellers

**ReviewLens** transforms raw customer review sets for independent and small-batch e-commerce sellers (Etsy, Shopify, Instagram shops, Amazon Handmade) into **consensus themes**, **sentiment per theme**, and **actionable, ROI-prioritized seller improvements**.

It demonstrates three core prompt-engineering & LLM reliability techniques end-to-end with zero third-party runtime dependencies:

1. **Classification Prompts (`src/reviewlens/prompts.py`)**
   - Closed 7-theme small-seller taxonomy (`product_quality`, `sizing_and_fit`, `packaging_and_shipping`, `pricing_and_value`, `customer_support`, `usability_and_design`, `listing_accuracy`) with explicit disambiguation rules (e.g., separating transit damage from intrinsic item defects).
   - Few-shot calibration examples covering multi-theme split sentiment and sarcasm.
   - Clause-by-clause `reasoning` inside the JSON output before label emission, plus 5 rotating prompt framings (`base`, `evidence_first`, `boundary_strict`, `contrast_aware`, `seller_ops_focus`) for self-consistency diversity.

2. **Strict Structured Output (`src/reviewlens/schemas.py`, `src/reviewlens/structured_output.py`)**
   - Canonical JSON Schemas (`REVIEW_CLASSIFICATION_JSON_SCHEMA`, `IMPROVEMENT_SYNTHESIS_JSON_SCHEMA`) and automatic conversion for Google Gemini `responseSchema` and OpenAI `json_schema` strict mode.
   - Recursive JSON extraction, strict schema validator, and domain-invariant checks (duplicate theme rejection, sentiment vs. polarity sign consistency).
   - Automatic targeted JSON **repair retry loop** (`parse_and_validate_with_repair`) that sends exact validation errors back to the model when output fails validation.

3. **Self-Consistency Aggregation (`src/reviewlens/self_consistency.py`)**
   - Runs $N$ independent classification passes at temperature $T > 0$ across prompt variants.
   - Retains themes meeting `theme_vote_threshold` (default `0.50`), computes majority sentiment and mean/std polarity per theme, measures pairwise Jaccard theme agreement, and flags low-confidence / split-vote reviews (`needs_human_review`) with human-readable `disagreement_notes`.
   - Includes a single-pass (`N=1`) vs. multi-pass (`N=K`) comparator (`compare-sc`).

---

## Pipeline Flow

```text
  Set of Reviews (.json / .csv / pasted text)
        │
        ▼  [N stochastic passes @ temperature T across prompt variants]
  Classification Prompts + Strict JSON Schema (+ auto-repair on invalid JSON)
        │
        ▼  [Majority voting, Jaccard agreement & disagreement flagging]
  Self-Consistency Aggregator
        ├──► Consensus Themes & Sentiment per Theme (+ verbatim evidence)
        ├──► Flagged Ambiguous Reviews & Pass-by-Pass Inspector
        └──► Prioritized Small-Seller Action Plan (Critical / Quick Wins)
```

---

## Project Structure

```text
├── run.py                             # Root CLI & web server launcher (no install needed)
├── pyproject.toml                     # Package config (Python >= 3.10, zero runtime deps)
├── render.yaml                        # One-click Render cloud web service config
├── .devcontainer/devcontainer.json    # One-click GitHub Codespaces auto-launch config
├── .gitignore
├── docs/                              # Zero-backend GitHub Pages web app (runs in-browser)
│   ├── index.html
│   ├── styles.css
│   ├── engine.js
│   ├── app.js
│   └── data/
├── data/
│   ├── handmade_ceramics_etsy.json    # 16 Etsy handmade stoneware mug reviews
│   ├── artisan_skincare_shopify.json  # 12 Shopify botanical facial serum reviews
│   └── boutique_linen_apparel.csv     # 12 boutique linen shirt reviews (CSV)
├── src/reviewlens/
│   ├── schemas.py                     # Taxonomy, dataclasses & strict JSON Schemas
│   ├── prompts.py                     # Few-shot classification, synthesis & repair prompts
│   ├── structured_output.py           # JSON extractor, validator & repair loop
│   ├── providers.py                   # Gemini, OpenAI/Ollama & Offline Ensemble providers
│   ├── self_consistency.py            # Multi-pass majority voting & agreement metrics
│   ├── pipeline.py                    # End-to-end runner, N=1 vs N=K compare & Markdown export
│   ├── cli.py                         # CLI commands (analyze, compare-sc, inspect-prompts, serve)
│   └── web/
│       ├── server.py                  # Built-in HTTP API & static file server
│       └── static/                    # Interactive seller dashboard (HTML, CSS, JS)
└── tests/
    └── test_reviewlens.py             # Unit & integration test suite
```

---

## Run Directly Online (No Download Needed)

- **GitHub Pages (Shareable Browser Link):** Once the repository is Public and GitHub Pages is enabled (`Settings → Pages → main /docs`), open **`https://ars-ayush.github.io/reviewlens/`**. It runs the full interactive dashboard (`docs/`) directly in any visitor's browser with zero setup or downloads.
- **GitHub Codespaces (Full Python Backend & CLI):** Click **`<> Code → Codespaces → Create codespace on main`**. The `.devcontainer/devcontainer.json` config automatically starts `python3 run.py serve --host 0.0.0.0 --port 8765` and opens port `8765` in your browser.
- **Render / Cloud Host:** Connect the repo to Render (uses `render.yaml` and `python3 run.py serve`, which reads `$PORT` automatically).

---

## How to Run Locally

### Prerequisites
- **Python 3.10+** (standard library only; works completely offline out-of-the-box).
- Optional API keys if you want to run live LLM calls (`GEMINI_API_KEY`, `OPENAI_API_KEY`, or local Ollama).

### Option A: Interactive Web Dashboard (Recommended)
1. Start the local server:
   ```bash
   python3 run.py serve --port 8765
   ```
2. Open **`http://127.0.0.1:8765`** in your browser.
3. Explore and interact:
   - **Switch datasets or load your own reviews**: Use the header dropdown or click **Edit Reviews & Settings** to paste text, import a `.csv` / `.json` file, edit shop/product context, switch provider (`offline`, `gemini`, `openai`, `ollama`), or tune passes $N$, temperature $T$, and vote threshold.
   - **Themes & Sentiment**: See overall 100% sentiment distribution across all reviews, sort detected themes, and click any theme to scroll through all matching customer reviews with highlighted evidence quotes.
   - **Action Plan**: Filter prioritized recommendations by effort (`Quick wins` / `Moderate effort`) and check off concrete action steps (saved automatically in browser `localStorage`).
   - **Reviews & Passes**: Search or filter reviews by theme, overall sentiment, or `Needs review`, view pass-vote dots (`●●●●○`), expand pass-by-pass reasoning tables, or click **Compare N=1 vs N=K**.
   - **View Prompts & JSON Schema / Export**: Inspect the live system prompt, variants, and JSON Schema, or download structured **JSON** / **Markdown** reports.

### Option B: Command-Line Interface (CLI)
Analyze a JSON or CSV review file (uses the built-in offline aspect ensemble by default):
```bash
python3 run.py analyze data/handmade_ceramics_etsy.json --passes 5 --temperature 0.7
```

Export structured JSON and a Markdown Seller Report:
```bash
python3 run.py analyze data/artisan_skincare_shopify.json --passes 5 --out out/report.json --markdown out/report.md
```

Compare single-pass (`N=1`) vs. self-consistent (`N=5`) classifications:
```bash
python3 run.py compare-sc data/boutique_linen_apparel.csv --passes 5 --temperature 0.7
```

Inspect classification prompts, variants, and JSON Schemas:
```bash
python3 run.py inspect-prompts
```

---

## Using Live LLM Providers

### Google Gemini (`responseSchema`)
```bash
export GEMINI_API_KEY="your-api-key"
python3 run.py analyze data/handmade_ceramics_etsy.json --provider gemini --model gemini-2.5-flash --passes 5
```

### OpenAI (`response_format: json_schema` strict mode)
```bash
export OPENAI_API_KEY="your-api-key"
python3 run.py analyze data/handmade_ceramics_etsy.json --provider openai --model gpt-4o-mini --passes 5
```

### Local Ollama / OpenAI-Compatible Server
```bash
python3 run.py analyze data/handmade_ceramics_etsy.json --provider ollama --model qwen2.5:7b --passes 5
```

---

## Supported Custom Input Formats
- **JSON**: Either an array of `{"id": "...", "rating": 4, "text": "..."}` objects or `{"seller_context": {...}, "reviews": [...]}`.
- **CSV**: Columns `text` (or `review` / `comment`) plus optional `id`, `rating` (or `stars`), `author`, `created_at`, `platform`.
- **Plain text (Web UI / `parse_reviews_from_text`)**: One review per line, optionally prefixed with rating (e.g., `4| Lovely glaze, though shipping was slow`).

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
