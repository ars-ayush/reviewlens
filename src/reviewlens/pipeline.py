"""End-to-end ReviewLens pipeline: loading reviews, multi-pass classification, structured validation, and reporting."""

from __future__ import annotations

import csv
import io
import json
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from reviewlens.prompts import (
    PROMPT_VARIANTS,
    build_classification_prompt,
    build_improvement_prompt,
)
from reviewlens.providers import ReviewAnalysisProvider, create_provider
from reviewlens.schemas import (
    IMPROVEMENT_SYNTHESIS_JSON_SCHEMA,
    REVIEW_CLASSIFICATION_JSON_SCHEMA,
    SENTIMENT_VALUES,
    AnalysisConfig,
    AnalysisReport,
    ConsensusReviewResult,
    ReviewInput,
    SellerContext,
    SinglePassReviewOutput,
    ThemeClassification,
)
from reviewlens.self_consistency import (
    aggregate_improvement_passes,
    aggregate_review_passes,
    aggregate_theme_summaries,
    compute_consistency_metrics,
)
from reviewlens.structured_output import (
    parse_and_validate_with_repair,
    validate_classification_invariants,
)


def _parse_csv_stream(fh: io.TextIOBase) -> list[ReviewInput]:
    """Parse CSV rows with text/review/comment and optional rating/id/author columns."""
    reviews: list[ReviewInput] = []
    reader = csv.DictReader(fh)
    for idx, row in enumerate(reader):
        text = (row.get("text") or row.get("review") or row.get("comment") or "").strip()
        if not text:
            continue
        rating_raw = row.get("rating") or row.get("stars")
        rating = float(rating_raw) if rating_raw not in (None, "") else None
        reviews.append(
            ReviewInput(
                id=(row.get("id") or f"rev-{idx + 1}").strip(),
                text=text,
                rating=rating,
                author=row.get("author"),
                created_at=row.get("created_at"),
                platform=row.get("platform"),
            )
        )
    return reviews


def load_reviews_from_file(path: str | Path) -> tuple[list[ReviewInput], SellerContext]:
    """Load reviews + optional seller metadata from JSON or CSV."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Review dataset not found: {file_path}")

    suffix = file_path.suffix.lower()
    if suffix == ".json":
        payload = json.loads(file_path.read_text(encoding="utf-8"))
        if isinstance(payload, list):
            raw_reviews = payload
            ctx_dict: dict[str, Any] = {}
        elif isinstance(payload, dict):
            raw_reviews = payload.get("reviews", [])
            ctx_dict = payload.get("seller_context", {})
        else:
            raise ValueError("JSON dataset must be a list of reviews or an object with 'reviews'.")

        reviews = [
            ReviewInput(
                id=str(item.get("id") or f"rev-{idx + 1}"),
                text=str(item["text"]),
                rating=float(item["rating"]) if item.get("rating") is not None else None,
                author=item.get("author"),
                created_at=item.get("created_at"),
                platform=item.get("platform"),
                verified_purchase=item.get("verified_purchase"),
            )
            for idx, item in enumerate(raw_reviews)
            if str(item.get("text", "")).strip()
        ]
        ctx = SellerContext(**{k: v for k, v in ctx_dict.items() if k in SellerContext.__dataclass_fields__})
        return reviews, ctx

    if suffix == ".csv":
        with file_path.open("r", encoding="utf-8", newline="") as fh:
            reviews = _parse_csv_stream(fh)
        return reviews, SellerContext(product_name=file_path.stem.replace("_", " ").title())

    raise ValueError(f"Unsupported review file extension '{suffix}'. Use .json or .csv.")


def parse_reviews_from_text(raw_text: str) -> list[ReviewInput]:
    """Parse pasted reviews from JSON array/object, CSV text, or one-review-per-line plain text."""
    stripped = raw_text.strip()
    if not stripped:
        return []
    if stripped.startswith("{") or stripped.startswith("["):
        data = json.loads(stripped)
        items = data.get("reviews", []) if isinstance(data, dict) else data
        return [
            ReviewInput(
                id=str(item.get("id") or f"rev-{idx + 1}"),
                text=str(item["text"]),
                rating=float(item["rating"]) if item.get("rating") is not None else None,
            )
            for idx, item in enumerate(items)
            if isinstance(item, dict) and str(item.get("text", "")).strip()
        ]

    lines = [line.strip() for line in stripped.splitlines() if line.strip()]
    first_cols = {c.strip().lower() for c in lines[0].split(",")}
    if len(lines) > 1 and ({"text", "review", "comment"} & first_cols):
        return _parse_csv_stream(io.StringIO(stripped))

    reviews: list[ReviewInput] = []
    for idx, line in enumerate(lines):
        # Optional rating prefix like "5| ..."
        rating = None
        text = line
        if "|" in line[:6]:
            prefix, rest = line.split("|", 1)
            try:
                rating = float(prefix.strip())
                text = rest.strip()
            except ValueError:
                pass
        reviews.append(ReviewInput(id=f"rev-{idx + 1}", text=text, rating=rating))
    return reviews


def run_analysis(
    reviews: list[ReviewInput],
    seller_context: SellerContext | None = None,
    config: AnalysisConfig | None = None,
    provider: ReviewAnalysisProvider | None = None,
) -> AnalysisReport:
    """Execute the full multi-pass structured classification + self-consistency + improvement pipeline."""
    if not reviews:
        raise ValueError("At least one review is required to run analysis.")

    ctx = seller_context or SellerContext()
    cfg = config or AnalysisConfig()
    active_provider = provider or create_provider(
        cfg.provider,
        model=cfg.model,
        base_url=cfg.base_url,
    )
    if not cfg.model:
        cfg.model = active_provider.model

    num_passes = max(1, cfg.num_passes)
    repair_count = 0
    review_results: list[ConsensusReviewResult] = []

    for review in reviews:
        pass_outputs: list[SinglePassReviewOutput] = []
        for pass_idx in range(num_passes):
            variant = PROMPT_VARIANTS[pass_idx % len(PROMPT_VARIANTS)] if num_passes > 1 else "base"
            sys_prompt, usr_prompt = build_classification_prompt(review, ctx, variant=variant)
            temp = 0.0 if num_passes == 1 else cfg.temperature

            raw_output = active_provider.complete_json(
                system_prompt=sys_prompt,
                user_prompt=usr_prompt,
                schema=REVIEW_CLASSIFICATION_JSON_SCHEMA,
                temperature=temp,
                seed=pass_idx + 1,
                metadata={"task": "classify_review", "review_id": review.id, "pass_index": pass_idx},
            )

            def _repair_fn(rep_sys: str, rep_usr: str) -> str:
                return active_provider.complete_json(
                    system_prompt=rep_sys,
                    user_prompt=rep_usr,
                    schema=REVIEW_CLASSIFICATION_JSON_SCHEMA,
                    temperature=0.0,
                    seed=pass_idx + 100,
                    metadata={"task": "repair"},
                )

            parsed, was_repaired, repairs_used = parse_and_validate_with_repair(
                initial_raw=raw_output,
                schema=REVIEW_CLASSIFICATION_JSON_SCHEMA,
                repair_caller=_repair_fn,
                max_repair_retries=cfg.max_repair_retries,
                extra_validator=validate_classification_invariants,
            )
            repair_count += repairs_used

            classifications = [
                ThemeClassification(
                    theme=item["theme"],
                    sentiment=item["sentiment"],
                    polarity=float(item["polarity"]),
                    evidence_quote=item["evidence_quote"],
                )
                for item in parsed["theme_classifications"]
            ]

            pass_outputs.append(
                SinglePassReviewOutput(
                    pass_index=pass_idx + 1,
                    review_id=review.id,
                    reasoning=parsed["reasoning"],
                    overall_sentiment=parsed["overall_sentiment"],
                    theme_classifications=classifications,
                    schema_repaired=was_repaired,
                    prompt_variant=variant,
                )
            )

        consensus = aggregate_review_passes(
            review=review,
            pass_outputs=pass_outputs,
            theme_vote_threshold=cfg.theme_vote_threshold,
            disagreement_threshold=cfg.disagreement_threshold,
        )
        review_results.append(consensus)

    theme_summaries = aggregate_theme_summaries(review_results)
    consistency_metrics = compute_consistency_metrics(
        review_results=review_results,
        num_passes=num_passes,
        temperature=cfg.temperature,
        repair_count=repair_count,
    )

    # Stage 2: Improvement Synthesis (up to 3 consensus synthesis passes when using live LLMs)
    synth_passes_count = 1 if active_provider.name == "offline" else min(3, num_passes)
    synth_outputs: list[dict[str, Any]] = []
    imp_sys, imp_usr = build_improvement_prompt(ctx, theme_summaries, total_reviews=len(reviews))

    for s_idx in range(synth_passes_count):
        raw_imp = active_provider.complete_json(
            system_prompt=imp_sys,
            user_prompt=imp_usr,
            schema=IMPROVEMENT_SYNTHESIS_JSON_SCHEMA,
            temperature=0.2 if synth_passes_count == 1 else min(0.5, cfg.temperature),
            seed=s_idx + 500,
            metadata={"task": "improvement_synthesis"},
        )

        def _imp_repair_fn(rep_sys: str, rep_usr: str) -> str:
            return active_provider.complete_json(
                system_prompt=rep_sys,
                user_prompt=rep_usr,
                schema=IMPROVEMENT_SYNTHESIS_JSON_SCHEMA,
                temperature=0.0,
                seed=s_idx + 900,
                metadata={"task": "repair"},
            )

        parsed_imp, _, imp_repairs = parse_and_validate_with_repair(
            initial_raw=raw_imp,
            schema=IMPROVEMENT_SYNTHESIS_JSON_SCHEMA,
            repair_caller=_imp_repair_fn,
            max_repair_retries=cfg.max_repair_retries,
        )
        repair_count += imp_repairs
        synth_outputs.append(parsed_imp)

    consistency_metrics.schema_repairs_triggered = repair_count
    exec_summary, improvements = aggregate_improvement_passes(synth_outputs, theme_summaries)

    rated = [r.rating for r in reviews if r.rating is not None]
    avg_rating = round(sum(rated) / len(rated), 2) if rated else None

    overall_counts = Counter(rr.overall_sentiment for rr in review_results)
    overall_dist = {s: overall_counts.get(s, 0) for s in SENTIMENT_VALUES}

    return AnalysisReport(
        report_id=str(uuid.uuid4())[:8],
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        seller_context=ctx,
        config=cfg,
        total_reviews=len(reviews),
        average_rating=avg_rating,
        overall_sentiment_distribution=overall_dist,
        self_consistency_metrics=consistency_metrics,
        theme_summaries=theme_summaries,
        suggested_improvements=improvements,
        review_results=review_results,
        executive_summary=exec_summary,
    )


def compare_single_vs_self_consistent(
    reviews: list[ReviewInput],
    seller_context: SellerContext | None = None,
    num_passes: int = 5,
    temperature: float = 0.7,
    provider_name: str = "offline",
    model: str | None = None,
) -> dict[str, Any]:
    """Compare a single greedy pass (N=1) vs self-consistent consensus (N=K) on the same reviews."""
    single_report = run_analysis(
        reviews=reviews,
        seller_context=seller_context,
        config=AnalysisConfig(provider=provider_name, model=model, num_passes=1, temperature=0.0),
    )
    sc_report = run_analysis(
        reviews=reviews,
        seller_context=seller_context,
        config=AnalysisConfig(provider=provider_name, model=model, num_passes=num_passes, temperature=temperature),
    )

    diffs: list[dict[str, Any]] = []
    for single_res, sc_res in zip(single_report.review_results, sc_report.review_results):
        s_themes = {t.theme: t.consensus_sentiment for t in single_res.themes}
        c_themes = {t.theme: t.consensus_sentiment for t in sc_res.themes}
        if s_themes != c_themes or single_res.overall_sentiment != sc_res.overall_sentiment or sc_res.needs_human_review:
            diffs.append(
                {
                    "review_id": sc_res.review.id,
                    "text_preview": sc_res.review.text[:110],
                    "single_pass_overall": single_res.overall_sentiment,
                    "sc_overall": sc_res.overall_sentiment,
                    "single_pass_themes": s_themes,
                    "sc_themes": c_themes,
                    "consistency_confidence": sc_res.overall_consistency_confidence,
                    "needs_human_review": sc_res.needs_human_review,
                    "disagreement_notes": sc_res.disagreement_notes,
                }
            )

    return {
        "total_reviews": len(reviews),
        "single_pass_count": 1,
        "self_consistent_passes": num_passes,
        "changed_or_flagged_count": len(diffs),
        "mean_consistency_confidence": sc_report.self_consistency_metrics.mean_overall_confidence,
        "flagged_for_human_review": sc_report.self_consistency_metrics.flagged_review_count,
        "differences": diffs,
    }


def render_markdown_report(report: AnalysisReport) -> str:
    """Export a clean Markdown Seller Report."""
    lines: list[str] = [
        f"# ReviewLens Seller Report — {report.seller_context.product_name}",
        "",
        f"- **Shop:** {report.seller_context.shop_name} ({report.seller_context.platform})",
        f"- **Provider / Model:** `{report.config.provider}` / `{report.config.model}`",
        f"- **Self-Consistency:** {report.self_consistency_metrics.num_passes} passes @ T={report.self_consistency_metrics.temperature}",
        f"- **Reviews Analyzed:** {report.total_reviews}"
        + (f" (Avg Rating: {report.average_rating}/5)" if report.average_rating is not None else ""),
        f"- **Mean Consensus Confidence:** {report.self_consistency_metrics.mean_overall_confidence:.1%} "
        f"({report.self_consistency_metrics.flagged_review_count} flagged for human review)",
        "",
        "## Executive Summary",
        report.executive_summary,
        "",
        "## Theme Breakdown & Sentiment per Theme",
        "",
        "| Theme | Mentions | Dominant Sentiment | Pos / Mix / Neu / Neg | Avg Polarity | Confidence |",
        "|---|---:|---|---|---:|---:|",
    ]
    for ts in report.theme_summaries:
        c = ts.sentiment_counts
        dist = f"{c.get('positive',0)} / {c.get('mixed',0)} / {c.get('neutral',0)} / {c.get('negative',0)}"
        lines.append(
            f"| {ts.label} (`{ts.theme}`) | {ts.mention_count} ({ts.mention_share:.0%}) | "
            f"{ts.dominant_sentiment} | {dist} | {ts.average_polarity:+.2f} | {ts.avg_consistency_confidence:.0%} |"
        )

    lines.extend(["", "## Prioritized Seller Improvements", ""])
    for imp in report.suggested_improvements:
        lines.append(
            f"### [{imp.priority.upper()} · {imp.effort.replace('_', ' ')}] {imp.title}"
        )
        lines.append(f"- **Target Theme:** {imp.target_theme_label}")
        lines.append(f"- **Why:** {imp.rationale}")
        lines.append("- **Concrete Actions:**")
        for act in imp.concrete_actions:
            lines.append(f"  - {act}")
        lines.append(f"- **Expected Impact:** {imp.expected_impact}")
        lines.append("")

    flagged = [r for r in report.review_results if r.needs_human_review]
    if flagged:
        lines.extend(["## Low-Consistency / Flagged Reviews", ""])
        for r in flagged:
            lines.append(
                f"- **{r.review.id}** (conf={r.overall_consistency_confidence:.0%}): \"{r.review.text}\""
            )
            for note in r.disagreement_notes:
                lines.append(f"  - {note}")
        lines.append("")

    return "\n".join(lines)
