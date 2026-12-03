"""Versioned classification, synthesis, and schema-repair prompt templates."""

from __future__ import annotations

import json
from typing import Any

from reviewlens.schemas import (
    IMPROVEMENT_SYNTHESIS_JSON_SCHEMA,
    REVIEW_CLASSIFICATION_JSON_SCHEMA,
    THEME_TAXONOMY,
    ReviewInput,
    SellerContext,
    ThemeSummary,
)

PROMPT_VERSION = "1.2.0"

PROMPT_VARIANTS: tuple[str, ...] = (
    "base",
    "evidence_first",
    "boundary_strict",
    "contrast_aware",
    "seller_ops_focus",
)

VARIANT_INSTRUCTIONS: dict[str, str] = {
    "base": (
        "Analyze each clause carefully, separate distinct themes, and assign accurate per-theme sentiment."
    ),
    "evidence_first": (
        "First extract exact verbatim phrase spans from the review for every complaint or praise, "
        "then map each phrase span to its closest theme and sentiment."
    ),
    "boundary_strict": (
        "Pay special attention to disambiguation rules (e.g., transit damage vs intrinsic defect, "
        "sizing chart inaccuracy vs fit preference) before finalizing labels."
    ),
    "contrast_aware": (
        "Scan specifically for contrast markers ('but', 'however', 'although', 'except', sarcasm) "
        "so mixed reviews never collapse into a single oversimplified polarity."
    ),
    "seller_ops_focus": (
        "Evaluate the review from the perspective of an independent small-shop owner looking for "
        "specific root causes (materials, packing, photos, sizing, response speed)."
    ),
}


CLASSIFICATION_FEW_SHOT_EXAMPLES: list[dict[str, Any]] = [
    {
        "input": {
            "review_id": "ex-1",
            "rating": 4,
            "text": (
                "The stoneware mug itself has a gorgeous speckled glaze and feels super sturdy! "
                "Sadly the handle chipped because it was only wrapped in one thin sheet of newspaper, "
                "though the seller replied in an hour and shipped a replacement free."
            ),
        },
        "output": {
            "review_id": "ex-1",
            "reasoning": (
                "Three distinct clauses: (1) 'gorgeous speckled glaze and feels super sturdy' praises "
                "aesthetics and durability -> product_quality (+0.85) & usability_and_design (+0.85); "
                "(2) 'handle chipped because it was only wrapped in one thin sheet of newspaper' blames "
                "inadequate protective packaging -> packaging_and_shipping (-0.85); "
                "(3) 'seller replied in an hour and shipped a replacement free' praises rapid recovery -> "
                "customer_support (+0.90). Overall sentiment is mixed."
            ),
            "overall_sentiment": "mixed",
            "theme_classifications": [
                {
                    "theme": "product_quality",
                    "sentiment": "positive",
                    "polarity": 0.85,
                    "evidence_quote": "feels super sturdy",
                },
                {
                    "theme": "usability_and_design",
                    "sentiment": "positive",
                    "polarity": 0.85,
                    "evidence_quote": "gorgeous speckled glaze",
                },
                {
                    "theme": "packaging_and_shipping",
                    "sentiment": "negative",
                    "polarity": -0.85,
                    "evidence_quote": "only wrapped in one thin sheet of newspaper",
                },
                {
                    "theme": "customer_support",
                    "sentiment": "positive",
                    "polarity": 0.90,
                    "evidence_quote": "seller replied in an hour and shipped a replacement free",
                },
            ],
        },
    },
    {
        "input": {
            "review_id": "ex-2",
            "rating": 2,
            "text": (
                "Oh fantastic, another 'leakproof' bottle that drenched my whole tote bag. "
                "At least the lavender oil smells calm and relaxing, even if $38 feels steep for 30ml."
            ),
        },
        "output": {
            "review_id": "ex-2",
            "reasoning": (
                "Contains sarcasm in 'Oh fantastic, another leakproof bottle that drenched my whole tote bag' "
                "-> negative product_quality (-0.90) and listing_accuracy (-0.75) because 'leakproof' claim failed. "
                "Positive sensory note on scent -> usability_and_design (+0.65). "
                "'$38 feels steep for 30ml' critiques value -> pricing_and_value (-0.60). Overall is negative."
            ),
            "overall_sentiment": "negative",
            "theme_classifications": [
                {
                    "theme": "product_quality",
                    "sentiment": "negative",
                    "polarity": -0.90,
                    "evidence_quote": "drenched my whole tote bag",
                },
                {
                    "theme": "listing_accuracy",
                    "sentiment": "negative",
                    "polarity": -0.75,
                    "evidence_quote": "another 'leakproof' bottle",
                },
                {
                    "theme": "usability_and_design",
                    "sentiment": "positive",
                    "polarity": 0.65,
                    "evidence_quote": "lavender oil smells calm and relaxing",
                },
                {
                    "theme": "pricing_and_value",
                    "sentiment": "negative",
                    "polarity": -0.60,
                    "evidence_quote": "$38 feels steep for 30ml",
                },
            ],
        },
    },
]


def format_taxonomy_guide(reverse_order: bool = False) -> str:
    """Render the theme taxonomy and boundary rules for prompts."""
    items = list(reversed(THEME_TAXONOMY)) if reverse_order else list(THEME_TAXONOMY)
    lines: list[str] = []
    for idx, theme in enumerate(items, start=1):
        cues = ", ".join(theme.inclusion_cues[:6])
        lines.append(
            f"{idx}. `{theme.id}` ({theme.label}): {theme.description}\n"
            f"   - Cues: {cues}\n"
            f"   - Boundary rule: {theme.disambiguation_rule}"
        )
    return "\n".join(lines)


def build_classification_prompt(
    review: ReviewInput,
    seller_context: SellerContext,
    variant: str = "base",
) -> tuple[str, str]:
    """Construct (system_prompt, user_prompt) for single-review structured classification."""
    variant_hint = VARIANT_INSTRUCTIONS.get(variant, VARIANT_INSTRUCTIONS["base"])
    reverse_taxonomy = variant == "boundary_strict"

    system_prompt = (
        f"You are ReviewLens (prompt v{PROMPT_VERSION}), an expert e-commerce review classification engine "
        f"specialized for independent and small-batch sellers.\n"
        f"Seller context: Shop='{seller_context.shop_name}', Platform='{seller_context.platform}', "
        f"Product='{seller_context.product_name}' ({seller_context.category}, {seller_context.price_tier} price tier).\n\n"
        "TASK:\n"
        "Classify the customer review into one or more themes from the closed taxonomy below, determine the "
        "sentiment and continuous polarity (-1.0 to +1.0) FOR EACH detected theme independently, extract a short "
        "verbatim `evidence_quote` from the review text, and emit strict JSON matching the schema.\n\n"
        "CLOSED THEME TAXONOMY:\n"
        f"{format_taxonomy_guide(reverse_order=reverse_taxonomy)}\n\n"
        "STRICT RULES:\n"
        "1. Emit each theme at most once per review.\n"
        "2. Do not infer themes that have no textual evidence in the review.\n"
        "3. Watch for contrast clauses ('but', 'though') and sarcasm — evaluate sentiment per theme, not globally.\n"
        "4. Write concise step-by-step clause reasoning inside `reasoning` BEFORE finalizing labels.\n"
        f"5. Pass focus ({variant}): {variant_hint}\n"
        "6. Output ONLY valid JSON conforming strictly to the schema."
    )

    few_shot_text = json.dumps(CLASSIFICATION_FEW_SHOT_EXAMPLES, indent=2)
    rating_note = f"{review.rating}/5" if review.rating is not None else "unrated"
    user_prompt = (
        "FEW-SHOT CALIBRATION EXAMPLES:\n"
        f"{few_shot_text}\n\n"
        "TARGET REVIEW TO CLASSIFY:\n"
        f"{json.dumps({'review_id': review.id, 'rating': rating_note, 'text': review.text}, ensure_ascii=False, indent=2)}\n\n"
        "REQUIRED JSON SCHEMA:\n"
        f"{json.dumps(REVIEW_CLASSIFICATION_JSON_SCHEMA, indent=2)}"
    )
    return system_prompt, user_prompt


def build_improvement_prompt(
    seller_context: SellerContext,
    theme_summaries: list[ThemeSummary],
    total_reviews: int,
) -> tuple[str, str]:
    """Construct (system_prompt, user_prompt) to synthesize small-seller improvements."""
    system_prompt = (
        f"You are ReviewLens Strategy Advisor (prompt v{PROMPT_VERSION}) helping a resource-constrained small "
        "e-commerce seller prioritize high-ROI operational and listing improvements.\n"
        f"Shop: {seller_context.shop_name} | Platform: {seller_context.platform} | "
        f"Product: {seller_context.product_name} ({seller_context.category}, {seller_context.price_tier}).\n\n"
        "RULES:\n"
        "1. Every suggestion MUST be strictly grounded in the negative/mixed theme metrics and customer quotes provided.\n"
        "2. Tailor recommendations for a small independent seller (practical packaging upgrades, listing photo fixes, "
        "care cards, clear size guides, proactive messaging — avoid enterprise-only advice like 'open 5 warehouses').\n"
        "3. Assign realistic `priority` (critical/high/medium/low) based on negative mention share and severity, and "
        "`effort` (quick_win/moderate/strategic).\n"
        "4. Include 2-4 concrete, immediately actionable steps in `concrete_actions`.\n"
        "5. Output ONLY valid JSON matching the schema."
    )

    compact_themes = [
        {
            "theme": ts.theme,
            "label": ts.label,
            "mention_count": ts.mention_count,
            "mention_share": ts.mention_share,
            "dominant_sentiment": ts.dominant_sentiment,
            "sentiment_counts": ts.sentiment_counts,
            "average_polarity": ts.average_polarity,
            "negative_quotes": ts.negative_quotes[:4],
            "mixed_or_neutral_quotes": ts.mixed_or_neutral_quotes[:3],
            "positive_quotes": ts.positive_quotes[:2],
        }
        for ts in theme_summaries
    ]

    user_prompt = (
        f"TOTAL ANALYZED REVIEWS: {total_reviews}\n\n"
        "CONSENSUS THEME & SENTIMENT MATRIX:\n"
        f"{json.dumps(compact_themes, ensure_ascii=False, indent=2)}\n\n"
        "REQUIRED JSON SCHEMA:\n"
        f"{json.dumps(IMPROVEMENT_SYNTHESIS_JSON_SCHEMA, indent=2)}"
    )
    return system_prompt, user_prompt


def build_repair_prompt(
    raw_output: str,
    validation_errors: list[str],
    expected_schema: dict[str, Any],
) -> tuple[str, str]:
    """Construct a targeted JSON repair prompt when structured validation fails."""
    system_prompt = (
        "You are a strict JSON schema repair assistant. Fix the malformed or schema-violating JSON output "
        "so that it conforms 100% to the target JSON schema without inventing unsupported facts. "
        "Return ONLY valid JSON with no markdown fences or commentary."
    )
    user_prompt = (
        "VALIDATION ERRORS DETECTED:\n"
        + "\n".join(f"- {err}" for err in validation_errors)
        + "\n\nORIGINAL INVALID OUTPUT:\n"
        + raw_output
        + "\n\nTARGET JSON SCHEMA:\n"
        + json.dumps(expected_schema, indent=2)
    )
    return system_prompt, user_prompt


def get_prompt_catalog() -> dict[str, Any]:
    """Return full prompt specs & schemas for CLI and Web UI inspection."""
    sample_review = ReviewInput(
        id="sample-1",
        rating=3,
        text="Lovely handmade mug and vibrant glaze, though the handle feels tight and shipping took 11 days.",
    )
    sample_ctx = SellerContext()
    cls_sys, cls_usr = build_classification_prompt(sample_review, sample_ctx, variant="base")
    imp_sys, _ = build_improvement_prompt(sample_ctx, [], total_reviews=0)
    return {
        "prompt_version": PROMPT_VERSION,
        "variants": [
            {"name": name, "instruction": VARIANT_INSTRUCTIONS[name]}
            for name in PROMPT_VARIANTS
        ],
        "taxonomy": [
            {
                "id": t.id,
                "label": t.label,
                "description": t.description,
                "inclusion_cues": list(t.inclusion_cues),
                "disambiguation_rule": t.disambiguation_rule,
            }
            for t in THEME_TAXONOMY
        ],
        "few_shot_examples": CLASSIFICATION_FEW_SHOT_EXAMPLES,
        "classification_system_prompt": cls_sys,
        "classification_user_prompt_preview": cls_usr,
        "improvement_system_prompt": imp_sys,
        "classification_schema": REVIEW_CLASSIFICATION_JSON_SCHEMA,
        "improvement_schema": IMPROVEMENT_SYNTHESIS_JSON_SCHEMA,
    }
