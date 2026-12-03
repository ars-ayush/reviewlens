"""Command-line interface for ReviewLens."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from reviewlens.pipeline import (
    compare_single_vs_self_consistent,
    load_reviews_from_file,
    render_markdown_report,
    run_analysis,
)
from reviewlens.prompts import get_prompt_catalog
from reviewlens.schemas import AnalysisConfig
from reviewlens.web.server import run_server


def _cmd_analyze(args: argparse.Namespace) -> int:
    reviews, ctx = load_reviews_from_file(args.input)
    if args.shop:
        ctx.shop_name = args.shop
    if args.product:
        ctx.product_name = args.product
    if args.platform:
        ctx.platform = args.platform

    cfg = AnalysisConfig(
        provider=args.provider,
        model=args.model,
        num_passes=args.passes,
        temperature=args.temperature,
        theme_vote_threshold=args.vote_threshold,
        disagreement_threshold=args.disagreement_threshold,
        base_url=args.base_url,
    )
    report = run_analysis(reviews, seller_context=ctx, config=cfg)

    print(f"\n=== ReviewLens Analysis: {report.seller_context.product_name} ===")
    print(
        f"Provider: {report.config.provider} ({report.config.model}) | "
        f"Reviews: {report.total_reviews} | Passes: {report.self_consistency_metrics.num_passes} @ T={report.config.temperature}"
    )
    print(
        f"Mean Consensus Confidence: {report.self_consistency_metrics.mean_overall_confidence:.1%} | "
        f"Unanimous: {report.self_consistency_metrics.unanimous_review_count}/{report.total_reviews} | "
        f"Flagged for Review: {report.self_consistency_metrics.flagged_review_count}"
    )
    print(f"\nSummary: {report.executive_summary}\n")

    print("Themes & Sentiment Breakdown:")
    print(f"{'Theme':<32} {'Mentions':>8} {'Dominant':<10} {'Pos/Mix/Neu/Neg':<16} {'Pol':>6} {'Conf':>6}")
    print("-" * 84)
    for ts in report.theme_summaries:
        c = ts.sentiment_counts
        dist = f"{c.get('positive',0)}/{c.get('mixed',0)}/{c.get('neutral',0)}/{c.get('negative',0)}"
        print(
            f"{ts.label[:31]:<32} {ts.mention_count:>8} {ts.dominant_sentiment:<10} "
            f"{dist:<16} {ts.average_polarity:>+6.2f} {ts.avg_consistency_confidence:>5.0%}"
        )

    print("\nTop Suggested Improvements:")
    for imp in report.suggested_improvements:
        print(f"  [{imp.priority.upper()} | {imp.effort}] {imp.title} ({imp.target_theme_label})")
        print(f"    -> {imp.rationale}")
        for act in imp.concrete_actions[:2]:
            print(f"       * {act}")

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        print(f"\nSaved structured JSON report to {out_path}")

    if args.markdown:
        md_path = Path(args.markdown)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(render_markdown_report(report), encoding="utf-8")
        print(f"Saved Markdown report to {md_path}")

    return 0


def _cmd_compare_sc(args: argparse.Namespace) -> int:
    reviews, ctx = load_reviews_from_file(args.input)
    result = compare_single_vs_self_consistent(
        reviews=reviews,
        seller_context=ctx,
        num_passes=args.passes,
        temperature=args.temperature,
        provider_name=args.provider,
        model=args.model,
    )
    print(f"\n=== Single-Pass (N=1) vs Self-Consistency (N={args.passes}, T={args.temperature}) ===")
    print(
        f"Total Reviews: {result['total_reviews']} | Changed/Flagged: {result['changed_or_flagged_count']} | "
        f"Mean Confidence: {result['mean_consistency_confidence']:.1%}"
    )
    for diff in result["differences"]:
        print(f"\n- [{diff['review_id']}] conf={diff['consistency_confidence']:.0%} flag={diff['needs_human_review']}")
        print(f"  Text: {diff['text_preview']}...")
        print(f"  N=1 themes: {diff['single_pass_themes']}")
        print(f"  N={args.passes} themes: {diff['sc_themes']}")
        for note in diff["disagreement_notes"]:
            print(f"  Note: {note}")
    return 0


def _cmd_inspect_prompts(args: argparse.Namespace) -> int:
    catalog = get_prompt_catalog()
    if args.json:
        print(json.dumps(catalog, indent=2))
        return 0
    print(f"ReviewLens Prompt Catalog (v{catalog['prompt_version']})")
    print("=" * 60)
    print("\n--- Classification System Prompt ---\n")
    print(catalog["classification_system_prompt"])
    print("\n--- Self-Consistency Prompt Variants ---")
    for v in catalog["variants"]:
        print(f"  * {v['name']}: {v['instruction']}")
    print("\n--- Classification JSON Schema ---")
    print(json.dumps(catalog["classification_schema"], indent=2))
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    env_port = os.environ.get("PORT")
    port = args.port if args.port is not None else (int(env_port) if env_port else 8765)
    host = args.host if args.host is not None else ("0.0.0.0" if env_port else "127.0.0.1")
    run_server(host=host, port=port)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reviewlens",
        description="ReviewLens: E-commerce small-seller product review analysis with structured outputs & self-consistency.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_an = sub.add_parser("analyze", help="Analyze a JSON/CSV file of product reviews.")
    p_an.add_argument("input", help="Path to .json or .csv review dataset")
    p_an.add_argument("--provider", default="offline", choices=["offline", "gemini", "openai", "ollama"])
    p_an.add_argument("--model", default=None, help="Optional model name override")
    p_an.add_argument("--base-url", default=None, help="Custom OpenAI-compatible base URL")
    p_an.add_argument("--passes", type=int, default=5, help="Number of self-consistency passes (default: 5)")
    p_an.add_argument("--temperature", type=float, default=0.7, help="Sampling temperature (default: 0.7)")
    p_an.add_argument("--vote-threshold", type=float, default=0.5, help="Minimum vote share to keep theme")
    p_an.add_argument("--disagreement-threshold", type=float, default=0.65, help="Confidence floor before flagging review")
    p_an.add_argument("--shop", default=None, help="Override shop name")
    p_an.add_argument("--product", default=None, help="Override product name")
    p_an.add_argument("--platform", default=None, help="Override platform name")
    p_an.add_argument("--out", default=None, help="Write structured JSON report to path")
    p_an.add_argument("--markdown", default=None, help="Write Markdown report to path")
    p_an.set_defaults(func=_cmd_analyze)

    p_cmp = sub.add_parser("compare-sc", help="Compare N=1 pass vs N=K self-consistency.")
    p_cmp.add_argument("input", help="Path to .json or .csv review dataset")
    p_cmp.add_argument("--provider", default="offline", choices=["offline", "gemini", "openai", "ollama"])
    p_cmp.add_argument("--model", default=None)
    p_cmp.add_argument("--passes", type=int, default=5)
    p_cmp.add_argument("--temperature", type=float, default=0.7)
    p_cmp.set_defaults(func=_cmd_compare_sc)

    p_pr = sub.add_parser("inspect-prompts", help="Print classification prompts, variants, and JSON schemas.")
    p_pr.add_argument("--json", action="store_true", help="Output as JSON")
    p_pr.set_defaults(func=_cmd_inspect_prompts)

    p_sv = sub.add_parser("serve", help="Launch the ReviewLens interactive web dashboard.")
    p_sv.add_argument("--host", default=None, help="Bind host (defaults to 0.0.0.0 if PORT env is set, else 127.0.0.1)")
    p_sv.add_argument("--port", type=int, default=None, help="Bind port (defaults to $PORT or 8765)")
    p_sv.set_defaults(func=_cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
