"""Comprehensive unit and integration tests for ReviewLens."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from reviewlens import cli  # noqa: E402
from reviewlens.pipeline import (  # noqa: E402
    compare_single_vs_self_consistent,
    load_reviews_from_file,
    parse_reviews_from_text,
    render_markdown_report,
    run_analysis,
)
from reviewlens.prompts import build_classification_prompt, get_prompt_catalog  # noqa: E402
from reviewlens.providers import ReviewAnalysisProvider  # noqa: E402
from reviewlens.schemas import (  # noqa: E402
    IMPROVEMENT_SYNTHESIS_JSON_SCHEMA,
    REVIEW_CLASSIFICATION_JSON_SCHEMA,
    AnalysisConfig,
    ReviewInput,
    SellerContext,
    SinglePassReviewOutput,
    ThemeClassification,
    to_gemini_response_schema,
)
from reviewlens.self_consistency import aggregate_review_passes  # noqa: E402
from reviewlens.structured_output import (  # noqa: E402
    StructuredOutputError,
    extract_json_payload,
    parse_and_validate_with_repair,
    validate_against_schema,
    validate_classification_invariants,
)
from reviewlens.web.server import dispatch_request  # noqa: E402


class MockScriptedProvider(ReviewAnalysisProvider):
    """Scripted provider verifying prompt flow, repair retries, and multi-pass aggregation."""

    name = "mock-llm"
    model = "mock-structured-v1"

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self._review_call_counts: dict[str, int] = {}

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
        temperature: float = 0.7,
        seed: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        meta = metadata or {}
        self.calls.append({"meta": meta, "temperature": temperature, "seed": seed})
        task = meta.get("task")

        if task == "repair":
            return json.dumps(
                {
                    "review_id": "r-1",
                    "reasoning": "Repaired valid reasoning after schema failure.",
                    "overall_sentiment": "mixed",
                    "theme_classifications": [
                        {
                            "theme": "product_quality",
                            "sentiment": "positive",
                            "polarity": 0.8,
                            "evidence_quote": "great ceramic finish",
                        },
                        {
                            "theme": "packaging_and_shipping",
                            "sentiment": "negative",
                            "polarity": -0.75,
                            "evidence_quote": "box arrived torn",
                        },
                    ],
                }
            )

        if task == "improvement_synthesis":
            return json.dumps(
                {
                    "executive_summary": "Strong ceramic finish undermined by fragile transit packaging.",
                    "improvements": [
                        {
                            "title": "Add corrugated dividers for fragile mugs",
                            "target_theme": "packaging_and_shipping",
                            "priority": "critical",
                            "effort": "quick_win",
                            "rationale": "Transit box tears damaged customer confidence.",
                            "concrete_actions": [
                                "Use double-wall boxes for ceramic orders.",
                                "Wrap handles in two layers of honeycomb paper.",
                            ],
                            "expected_impact": "Eliminates breakage refunds.",
                        }
                    ],
                }
            )

        rid = str(meta.get("review_id", "r-1"))
        count = self._review_call_counts.get(rid, 0) + 1
        self._review_call_counts[rid] = count

        # Deliberately emit invalid JSON wrapped in prose on very first call of r-1 to test repair!
        if rid == "r-1" and count == 1:
            return 'Sure! Here is the analysis: {"review_id": "r-1", "reasoning": "short", "overall_sentiment": "broken_enum", "theme_classifications": []}'

        # Vary pass 3 to verify self-consistency voting
        if count == 3:
            return json.dumps(
                {
                    "review_id": rid,
                    "reasoning": "Pass 3 spotted an extra marginal theme plus mixed delivery note.",
                    "overall_sentiment": "mixed",
                    "theme_classifications": [
                        {
                            "theme": "product_quality",
                            "sentiment": "positive",
                            "polarity": 0.75,
                            "evidence_quote": "great ceramic finish",
                        },
                        {
                            "theme": "packaging_and_shipping",
                            "sentiment": "neutral",
                            "polarity": -0.1,
                            "evidence_quote": "box arrived torn",
                        },
                        {
                            "theme": "listing_accuracy",
                            "sentiment": "neutral",
                            "polarity": 0.0,
                            "evidence_quote": "ceramic",
                        },
                    ],
                }
            )

        return json.dumps(
            {
                "review_id": rid,
                "reasoning": "Clean separation between positive craftsmanship and negative transit box.",
                "overall_sentiment": "mixed",
                "theme_classifications": [
                    {
                        "theme": "product_quality",
                        "sentiment": "positive",
                        "polarity": 0.85,
                        "evidence_quote": "great ceramic finish",
                    },
                    {
                        "theme": "packaging_and_shipping",
                        "sentiment": "negative",
                        "polarity": -0.8,
                        "evidence_quote": "box arrived torn",
                    },
                ],
            }
        )


class TestPromptsAndSchemas(unittest.TestCase):
    def test_classification_prompt_contains_taxonomy_and_context(self) -> None:
        rev = ReviewInput(id="t1", text="Mug is gorgeous but box was crushed.", rating=3.0)
        ctx = SellerContext(shop_name="ClayCraft", platform="Etsy", product_name="Stoneware Mug")
        sys_p, usr_p = build_classification_prompt(rev, ctx, variant="contrast_aware")

        self.assertIn("ClayCraft", sys_p)
        self.assertIn("packaging_and_shipping", sys_p)
        self.assertIn("contrast_aware", sys_p)
        self.assertIn("Mug is gorgeous but box was crushed.", usr_p)
        self.assertIn("FEW-SHOT CALIBRATION EXAMPLES", usr_p)

    def test_gemini_schema_conversion(self) -> None:
        gem = to_gemini_response_schema(REVIEW_CLASSIFICATION_JSON_SCHEMA)
        self.assertEqual(gem["type"], "OBJECT")
        self.assertNotIn("additionalProperties", gem)
        self.assertEqual(gem["properties"]["theme_classifications"]["type"], "ARRAY")
        item_props = gem["properties"]["theme_classifications"]["items"]["properties"]
        self.assertEqual(item_props["polarity"]["type"], "NUMBER")

    def test_prompt_catalog_completeness(self) -> None:
        cat = get_prompt_catalog()
        self.assertEqual(len(cat["taxonomy"]), 7)
        self.assertGreaterEqual(len(cat["variants"]), 5)
        self.assertIn("classification_schema", cat)
        self.assertIn("improvement_schema", cat)


class TestStructuredOutputValidator(unittest.TestCase):
    def test_extract_fenced_and_embedded_json(self) -> None:
        fenced = "```json\n{\"a\": 1, \"b\": \"ok\"}\n```"
        self.assertEqual(extract_json_payload(fenced), {"a": 1, "b": "ok"})

        noisy = 'Model note: {"a": 2, "nested": {"x": true}} trailing text'
        self.assertEqual(extract_json_payload(noisy), {"a": 2, "nested": {"x": True}})

    def test_schema_and_invariant_validation_errors(self) -> None:
        bad = {
            "review_id": "r1",
            "reasoning": "Too short",
            "overall_sentiment": "positive",
            "extra_field": 123,
            "theme_classifications": [
                {
                    "theme": "invalid_theme",
                    "sentiment": "positive",
                    "polarity": -0.7,
                    "evidence_quote": "ok",
                },
                {
                    "theme": "invalid_theme",
                    "sentiment": "positive",
                    "polarity": 0.5,
                    "evidence_quote": "dup",
                },
            ],
        }
        schema_errs = validate_against_schema(bad, REVIEW_CLASSIFICATION_JSON_SCHEMA)
        self.assertTrue(any("additional properties" in e for e in schema_errs))
        self.assertTrue(any("not in allowed enum" in e for e in schema_errs))

        inv_errs = validate_classification_invariants(bad)
        self.assertTrue(any("duplicate theme" in e for e in inv_errs))
        self.assertTrue(any("conflicts with negative polarity" in e for e in inv_errs))

    def test_auto_repair_loop_recovers_invalid_json(self) -> None:
        broken_raw = '{"review_id": "r1", "reasoning": "valid enough length", "overall_sentiment": "positive"}'

        def repair_cb(sys_p: str, usr_p: str) -> str:
            self.assertIn("missing required field 'theme_classifications'", usr_p)
            return json.dumps(
                {
                    "review_id": "r1",
                    "reasoning": "Repaired reasoning explaining product praise.",
                    "overall_sentiment": "positive",
                    "theme_classifications": [
                        {
                            "theme": "product_quality",
                            "sentiment": "positive",
                            "polarity": 0.9,
                            "evidence_quote": "very sturdy",
                        }
                    ],
                }
            )

        parsed, was_repaired, retries = parse_and_validate_with_repair(
            broken_raw,
            REVIEW_CLASSIFICATION_JSON_SCHEMA,
            repair_caller=repair_cb,
            max_repair_retries=2,
            extra_validator=validate_classification_invariants,
        )
        self.assertTrue(was_repaired)
        self.assertEqual(retries, 1)
        self.assertEqual(parsed["theme_classifications"][0]["theme"], "product_quality")

    def test_raises_after_max_repairs(self) -> None:
        with self.assertRaises(StructuredOutputError):
            parse_and_validate_with_repair(
                "not json at all",
                REVIEW_CLASSIFICATION_JSON_SCHEMA,
                repair_caller=lambda s, u: "still broken",
                max_repair_retries=1,
            )


class TestSelfConsistencyEngine(unittest.TestCase):
    def test_unanimous_passes_give_perfect_confidence(self) -> None:
        rev = ReviewInput(id="u1", text="Sturdy mug and fast shipping!", rating=5)
        passes = [
            SinglePassReviewOutput(
                pass_index=i + 1,
                review_id="u1",
                reasoning="Clear praise for durability and delivery speed.",
                overall_sentiment="positive",
                theme_classifications=[
                    ThemeClassification("product_quality", "positive", 0.9, "Sturdy mug"),
                    ThemeClassification("packaging_and_shipping", "positive", 0.85, "fast shipping"),
                ],
            )
            for i in range(5)
        ]
        res = aggregate_review_passes(rev, passes)
        self.assertEqual(res.overall_sentiment, "positive")
        self.assertEqual(res.theme_agreement_score, 1.0)
        self.assertEqual(res.overall_consistency_confidence, 1.0)
        self.assertFalse(res.needs_human_review)
        self.assertEqual({t.theme for t in res.themes}, {"product_quality", "packaging_and_shipping"})

    def test_split_votes_filter_marginal_theme_and_flag_review(self) -> None:
        rev = ReviewInput(id="s1", text="Box slightly scuffed, item works okay I guess.", rating=3)
        passes = [
            SinglePassReviewOutput(
                1, "s1", "r", "negative",
                [ThemeClassification("packaging_and_shipping", "negative", -0.6, "Box slightly scuffed")],
            ),
            SinglePassReviewOutput(
                2, "s1", "r", "neutral",
                [ThemeClassification("packaging_and_shipping", "neutral", -0.1, "Box slightly scuffed")],
            ),
            SinglePassReviewOutput(
                3, "s1", "r", "negative",
                [
                    ThemeClassification("packaging_and_shipping", "negative", -0.7, "Box slightly scuffed"),
                    ThemeClassification("listing_accuracy", "neutral", 0.0, "works okay"),
                ],
            ),
            SinglePassReviewOutput(
                4, "s1", "r", "neutral",
                [ThemeClassification("packaging_and_shipping", "neutral", 0.0, "Box slightly scuffed")],
            ),
            SinglePassReviewOutput(
                5, "s1", "r", "negative",
                [ThemeClassification("packaging_and_shipping", "negative", -0.65, "Box slightly scuffed")],
            ),
        ]
        res = aggregate_review_passes(rev, passes, theme_vote_threshold=0.5, disagreement_threshold=0.75)
        # listing_accuracy appeared in 1/5 passes -> dropped
        self.assertEqual([t.theme for t in res.themes], ["packaging_and_shipping"])
        # 3/5 voted negative vs 2/5 neutral
        self.assertEqual(res.themes[0].consensus_sentiment, "negative")
        self.assertEqual(res.themes[0].sentiment_agreement, 0.6)
        self.assertTrue(res.needs_human_review)
        self.assertTrue(any("Marginal theme 'listing_accuracy'" in n for n in res.disagreement_notes))
        self.assertTrue(any("Split sentiment on 'packaging_and_shipping'" in n for n in res.disagreement_notes))


class TestEndToEndPipelineAndWeb(unittest.TestCase):
    def test_pipeline_with_mock_llm_provider_and_repair(self) -> None:
        provider = MockScriptedProvider()
        reviews = [ReviewInput(id="r-1", text="Great ceramic finish, though box arrived torn.", rating=3)]
        report = run_analysis(
            reviews=reviews,
            seller_context=SellerContext(shop_name="MockShop", product_name="Ceramic Bowl"),
            config=AnalysisConfig(provider="mock", num_passes=3, temperature=0.7),
            provider=provider,
        )
        self.assertEqual(report.total_reviews, 1)
        self.assertEqual(report.self_consistency_metrics.schema_repairs_triggered, 1)
        self.assertEqual(len(report.suggested_improvements), 1)
        self.assertEqual(report.suggested_improvements[0].target_theme, "packaging_and_shipping")
        # 3 passes -> listing_accuracy only appeared in pass 3 (1/3 < 0.5) so dropped!
        themes = {t.theme: t for t in report.review_results[0].themes}
        self.assertEqual(set(themes.keys()), {"product_quality", "packaging_and_shipping"})
        self.assertEqual(themes["packaging_and_shipping"].consensus_sentiment, "negative")

    def test_all_sample_datasets_offline_pipeline_and_cli(self) -> None:
        datasets = [
            ROOT_DIR / "data" / "handmade_ceramics_etsy.json",
            ROOT_DIR / "data" / "artisan_skincare_shopify.json",
            ROOT_DIR / "data" / "boutique_linen_apparel.csv",
        ]
        for ds in datasets:
            reviews, ctx = load_reviews_from_file(ds)
            self.assertGreaterEqual(len(reviews), 12)
            report = run_analysis(
                reviews,
                seller_context=ctx,
                config=AnalysisConfig(provider="offline", num_passes=5, temperature=0.7),
            )
            self.assertEqual(report.total_reviews, len(reviews))
            self.assertEqual(sum(report.overall_sentiment_distribution.values()), len(reviews))
            self.assertGreaterEqual(len(report.theme_summaries), 4)
            self.assertGreaterEqual(len(report.suggested_improvements), 1)
            md = render_markdown_report(report)
            self.assertIn("## Theme Breakdown & Sentiment per Theme", md)
            self.assertIn("## Prioritized Seller Improvements", md)

            # Validate full serialized improvement schema compliance
            for imp in report.suggested_improvements:
                self.assertIn(imp.priority, ("critical", "high", "medium", "low"))
                self.assertGreaterEqual(len(imp.concrete_actions), 2)

        cmp = compare_single_vs_self_consistent(*load_reviews_from_file(datasets[0]), num_passes=5, temperature=0.7)
        self.assertEqual(cmp["total_reviews"], 16)
        self.assertGreaterEqual(cmp["mean_consistency_confidence"], 0.7)

    def test_parse_reviews_from_text(self) -> None:
        parsed = parse_reviews_from_text("5| Amazing mug!\n2| Handle chipped in shipping.")
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0].rating, 5.0)
        self.assertEqual(parsed[1].rating, 2.0)

        csv_parsed = parse_reviews_from_text(
            'id,rating,text\nc1,4,"Great glaze, slow delivery"\nc2,1,"Arrived broken"\n'
        )
        self.assertEqual(len(csv_parsed), 2)
        self.assertEqual(csv_parsed[0].id, "c1")
        self.assertEqual(csv_parsed[1].rating, 1.0)

    def test_cli_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_json = Path(tmpdir) / "report.json"
            out_md = Path(tmpdir) / "report.md"
            rc = cli.main(
                [
                    "analyze",
                    str(ROOT_DIR / "data" / "handmade_ceramics_etsy.json"),
                    "--passes",
                    "3",
                    "--out",
                    str(out_json),
                    "--markdown",
                    str(out_md),
                ]
            )
            self.assertEqual(rc, 0)
            self.assertTrue(out_json.is_file())
            self.assertTrue(out_md.is_file())
            loaded = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(loaded["total_reviews"], 16)

        self.assertEqual(
            cli.main(["compare-sc", str(ROOT_DIR / "data" / "artisan_skincare_shopify.json"), "--passes", "3"]),
            0,
        )
        self.assertEqual(cli.main(["inspect-prompts", "--json"]), 0)

    def test_web_server_api_and_static_assets(self) -> None:
        status, ctype, body = dispatch_request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertIn("application/json", ctype)
        self.assertEqual(json.loads(body)["status"], "ok")

        status, ctype, html_body = dispatch_request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        html_text = html_body.decode("utf-8")
        self.assertIn("ReviewLens", html_text)

        status, ctype, css_body = dispatch_request("GET", "/styles.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", ctype)
        self.assertGreater(len(css_body), 500)

        status, ctype, js_body = dispatch_request("GET", "/app.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", ctype)
        js_text = js_body.decode("utf-8")

        import re
        for dom_id in re.findall(r'getElementById\("([^"]+)"\)', js_text):
            self.assertIn(f'id="{dom_id}"', html_text, f"Missing DOM element id='{dom_id}' in index.html")

        status, _, body = dispatch_request("GET", "/api/datasets")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["datasets"]), 3)

        status, _, body = dispatch_request("GET", "/api/datasets/handmade_ceramics_etsy.json")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["reviews"]), 16)

        status, _, body = dispatch_request("GET", "/api/prompts")
        self.assertEqual(status, 200)
        self.assertIn("classification_schema", json.loads(body))

        analyze_payload = json.dumps(
            {
                "dataset_id": "boutique_linen_apparel.csv",
                "config": {"provider": "offline", "num_passes": 4, "temperature": 0.7},
            }
        ).encode("utf-8")
        status, _, body = dispatch_request("POST", "/api/analyze", analyze_payload)
        self.assertEqual(status, 200)
        report = json.loads(body)
        self.assertEqual(report["total_reviews"], 12)
        self.assertIn("markdown_report", report)

        cmp_payload = json.dumps(
            {
                "raw_text": "5| Breathable linen fabric.\n2| Button fell off and box was crushed.",
                "config": {"provider": "offline", "num_passes": 3, "temperature": 0.7},
            }
        ).encode("utf-8")
        status, _, body = dispatch_request("POST", "/api/compare", cmp_payload)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["total_reviews"], 2)

        # Error handling check
        status, _, body = dispatch_request("POST", "/api/analyze", b"{bad json")
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))

    def test_github_pages_static_bundle(self) -> None:
        import re

        docs_dir = ROOT_DIR / "docs"
        docs_html = (docs_dir / "index.html").read_text(encoding="utf-8")
        docs_js = (docs_dir / "app.js").read_text(encoding="utf-8")
        self.assertTrue((docs_dir / "engine.js").is_file())
        self.assertTrue((docs_dir / "styles.css").is_file())
        manifest = json.loads((docs_dir / "data" / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["datasets"]), 3)
        for ds in manifest["datasets"]:
            self.assertTrue((docs_dir / "data" / ds["id"]).is_file())
        for dom_id in re.findall(r'getElementById\("([^"]+)"\)', docs_js):
            self.assertIn(f'id="{dom_id}"', docs_html, f"Missing DOM id='{dom_id}' in docs/index.html")


if __name__ == "__main__":
    unittest.main()
