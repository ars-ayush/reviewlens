"""Core domain schemas, e-commerce theme taxonomy, and strict JSON schemas."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class SentimentLabel(str, Enum):
    POSITIVE = "positive"
    NEGATIVE = "negative"
    NEUTRAL = "neutral"
    MIXED = "mixed"


class PriorityLevel(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class EffortLevel(str, Enum):
    QUICK_WIN = "quick_win"
    MODERATE = "moderate"
    STRATEGIC = "strategic"


@dataclass(frozen=True)
class ThemeDefinition:
    id: str
    label: str
    description: str
    inclusion_cues: tuple[str, ...]
    disambiguation_rule: str


THEME_TAXONOMY: tuple[ThemeDefinition, ...] = (
    ThemeDefinition(
        id="product_quality",
        label="Product Quality & Craftsmanship",
        description="Material durability, build finish, ingredients, stitching, defects, or longevity.",
        inclusion_cues=(
            "sturdy", "flimsy", "handmade finish", "glaze", "stitching", "broke after use",
            "skin reaction", "texture", "craftsmanship", "cheap material",
        ),
        disambiguation_rule=(
            "Use product_quality for intrinsic item defects or material quality. "
            "If an item arrived shattered because the outer box had zero padding, also tag packaging_and_shipping."
        ),
    ),
    ThemeDefinition(
        id="sizing_and_fit",
        label="Sizing, Fit & Dimensions",
        description="Actual dimensions, garment fit, capacity, weight, or mismatch against size charts.",
        inclusion_cues=(
            "runs small", "runs large", "tight", "loose", "smaller than expected",
            "holds 12 oz", "length", "shrinkage", "size chart",
        ),
        disambiguation_rule=(
            "Use sizing_and_fit when size, capacity, or proportions are discussed; "
            "if the complaint specifically blames inaccurate product listing measurements, pair with listing_accuracy."
        ),
    ),
    ThemeDefinition(
        id="packaging_and_shipping",
        label="Packaging & Delivery",
        description="Protective wrap, transit damage, shipping speed, tracking updates, and unboxing presentation.",
        inclusion_cues=(
            "bubble wrap", "box crushed", "arrived broken", "delayed", "fast shipping",
            "leaked in transit", "gift ready", "cute packaging", "tracking",
        ),
        disambiguation_rule=(
            "Covers delivery speed and transit protection/unboxing. "
            "Separate from customer_support unless the buyer mentions contacting the seller about a shipment."
        ),
    ),
    ThemeDefinition(
        id="pricing_and_value",
        label="Pricing & Value for Money",
        description="Perceived worth relative to price, shipping fee fairness, and small-batch cost justification.",
        inclusion_cues=(
            "worth every penny", "overpriced", "expensive for the size", "great value",
            "pricey", "affordable", "shipping cost", "repeat purchase value",
        ),
        disambiguation_rule=(
            "Tag only when cost, affordability, or value-for-money is explicitly or implicitly evaluated."
        ),
    ),
    ThemeDefinition(
        id="customer_support",
        label="Seller Communication & Support",
        description="Seller responsiveness, replacement/refund handling, custom requests, and personal touch.",
        inclusion_cues=(
            "replied quickly", "replaced right away", "ignored my message", "refund",
            "handwritten note", "custom order", "helpful seller", "rude",
        ),
        disambiguation_rule=(
            "Focuses on human interaction with the shop owner/support team, including handwritten notes or issue resolution."
        ),
    ),
    ThemeDefinition(
        id="usability_and_design",
        label="Usability, Aesthetics & Care",
        description="Visual appeal, ergonomics, comfort, scent, ease of cleaning/use, and care instructions.",
        inclusion_cues=(
            "gorgeous color", "uncomfortable handle", "hard to clean", "strong smell",
            "easy to pour", "aesthetics", "care card", "dropper clogs",
        ),
        disambiguation_rule=(
            "Captures design, sensory appeal, and day-to-day functional usability rather than structural defects."
        ),
    ),
    ThemeDefinition(
        id="listing_accuracy",
        label="Listing & Photo Accuracy",
        description="How faithfully photos, color swatches, and descriptions match the delivered item.",
        inclusion_cues=(
            "looks just like photo", "color was duller", "misleading photo", "description missed",
            "not as advertised", "true to picture", "exact match",
        ),
        disambiguation_rule=(
            "Use when the buyer compares expectations set by the product page against what arrived."
        ),
    ),
)

THEME_IDS: tuple[str, ...] = tuple(theme.id for theme in THEME_TAXONOMY)
THEME_LABELS: dict[str, str] = {theme.id: theme.label for theme in THEME_TAXONOMY}
SENTIMENT_VALUES: tuple[str, ...] = tuple(s.value for s in SentimentLabel)


@dataclass
class ReviewInput:
    id: str
    text: str
    rating: float | None = None
    author: str | None = None
    created_at: str | None = None
    platform: str | None = None
    verified_purchase: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SellerContext:
    shop_name: str = "Independent Seller Shop"
    platform: str = "Etsy / Shopify"
    product_name: str = "Handmade Product"
    category: str = "Artisan Goods"
    price_tier: str = "mid-range"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AnalysisConfig:
    provider: str = "offline"
    model: str | None = None
    num_passes: int = 5
    temperature: float = 0.7
    theme_vote_threshold: float = 0.5
    disagreement_threshold: float = 0.65
    max_repair_retries: int = 2
    base_url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ThemeClassification:
    theme: str
    sentiment: str
    polarity: float
    evidence_quote: str
    confidence: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SinglePassReviewOutput:
    pass_index: int
    review_id: str
    reasoning: str
    overall_sentiment: str
    theme_classifications: list[ThemeClassification]
    schema_repaired: bool = False
    prompt_variant: str = "base"

    def to_dict(self) -> dict[str, Any]:
        return {
            "pass_index": self.pass_index,
            "review_id": self.review_id,
            "reasoning": self.reasoning,
            "overall_sentiment": self.overall_sentiment,
            "theme_classifications": [tc.to_dict() for tc in self.theme_classifications],
            "schema_repaired": self.schema_repaired,
            "prompt_variant": self.prompt_variant,
        }


@dataclass
class ConsensusThemeSentiment:
    theme: str
    label: str
    consensus_sentiment: str
    polarity_mean: float
    polarity_std: float
    theme_vote_share: float
    sentiment_agreement: float
    sentiment_votes: dict[str, int]
    representative_quote: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ConsensusReviewResult:
    review: ReviewInput
    overall_sentiment: str
    themes: list[ConsensusThemeSentiment]
    theme_agreement_score: float
    overall_consistency_confidence: float
    needs_human_review: bool
    disagreement_notes: list[str]
    pass_outputs: list[SinglePassReviewOutput] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "review": self.review.to_dict(),
            "overall_sentiment": self.overall_sentiment,
            "themes": [t.to_dict() for t in self.themes],
            "theme_agreement_score": self.theme_agreement_score,
            "overall_consistency_confidence": self.overall_consistency_confidence,
            "needs_human_review": self.needs_human_review,
            "disagreement_notes": self.disagreement_notes,
            "pass_outputs": [p.to_dict() for p in self.pass_outputs],
        }


@dataclass
class ThemeSummary:
    theme: str
    label: str
    mention_count: int
    mention_share: float
    dominant_sentiment: str
    sentiment_counts: dict[str, int]
    average_polarity: float
    net_sentiment_score: float
    avg_consistency_confidence: float
    positive_quotes: list[str]
    negative_quotes: list[str]
    mixed_or_neutral_quotes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ImprovementSuggestion:
    id: str
    title: str
    target_theme: str
    target_theme_label: str
    priority: str
    effort: str
    rationale: str
    concrete_actions: list[str]
    expected_impact: str
    supporting_quotes: list[str] = field(default_factory=list)
    consensus_support: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SelfConsistencyMetrics:
    num_passes: int
    temperature: float
    mean_theme_agreement: float
    mean_overall_confidence: float
    unanimous_review_count: int
    flagged_review_count: int
    schema_repairs_triggered: int
    total_passes_executed: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AnalysisReport:
    report_id: str
    generated_at: str
    seller_context: SellerContext
    config: AnalysisConfig
    total_reviews: int
    average_rating: float | None
    overall_sentiment_distribution: dict[str, int]
    self_consistency_metrics: SelfConsistencyMetrics
    theme_summaries: list[ThemeSummary]
    suggested_improvements: list[ImprovementSuggestion]
    review_results: list[ConsensusReviewResult]
    executive_summary: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "report_id": self.report_id,
            "generated_at": self.generated_at,
            "seller_context": self.seller_context.to_dict(),
            "config": self.config.to_dict(),
            "total_reviews": self.total_reviews,
            "average_rating": self.average_rating,
            "overall_sentiment_distribution": self.overall_sentiment_distribution,
            "self_consistency_metrics": self.self_consistency_metrics.to_dict(),
            "theme_summaries": [ts.to_dict() for ts in self.theme_summaries],
            "suggested_improvements": [imp.to_dict() for imp in self.suggested_improvements],
            "review_results": [rr.to_dict() for rr in self.review_results],
            "executive_summary": self.executive_summary,
        }


# Canonical strict JSON Schemas used for validation & LLM structured outputs
REVIEW_CLASSIFICATION_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["review_id", "reasoning", "overall_sentiment", "theme_classifications"],
    "properties": {
        "review_id": {"type": "string", "minLength": 1},
        "reasoning": {
            "type": "string",
            "minLength": 10,
            "description": "Step-by-step clause analysis identifying themes, contrast cues, and evidence before emitting labels.",
        },
        "overall_sentiment": {
            "type": "string",
            "enum": list(SENTIMENT_VALUES),
        },
        "theme_classifications": {
            "type": "array",
            "minItems": 1,
            "maxItems": len(THEME_IDS),
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["theme", "sentiment", "polarity", "evidence_quote"],
                "properties": {
                    "theme": {"type": "string", "enum": list(THEME_IDS)},
                    "sentiment": {"type": "string", "enum": list(SENTIMENT_VALUES)},
                    "polarity": {"type": "number", "minimum": -1.0, "maximum": 1.0},
                    "evidence_quote": {"type": "string", "minLength": 2},
                },
            },
        },
    },
}


IMPROVEMENT_SYNTHESIS_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["executive_summary", "improvements"],
    "properties": {
        "executive_summary": {"type": "string", "minLength": 20},
        "improvements": {
            "type": "array",
            "minItems": 1,
            "maxItems": 8,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "title",
                    "target_theme",
                    "priority",
                    "effort",
                    "rationale",
                    "concrete_actions",
                    "expected_impact",
                ],
                "properties": {
                    "title": {"type": "string", "minLength": 5},
                    "target_theme": {"type": "string", "enum": list(THEME_IDS)},
                    "priority": {
                        "type": "string",
                        "enum": [p.value for p in PriorityLevel],
                    },
                    "effort": {
                        "type": "string",
                        "enum": [e.value for e in EffortLevel],
                    },
                    "rationale": {"type": "string", "minLength": 15},
                    "concrete_actions": {
                        "type": "array",
                        "minItems": 2,
                        "maxItems": 5,
                        "items": {"type": "string", "minLength": 5},
                    },
                    "expected_impact": {"type": "string", "minLength": 10},
                },
            },
        },
    },
}


def to_gemini_response_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Convert canonical JSON Schema into Google Gemini responseSchema subset."""
    cleaned: dict[str, Any] = {}
    type_map = {
        "object": "OBJECT",
        "array": "ARRAY",
        "string": "STRING",
        "number": "NUMBER",
        "integer": "INTEGER",
        "boolean": "BOOLEAN",
    }
    raw_type = schema.get("type")
    if isinstance(raw_type, str):
        cleaned["type"] = type_map.get(raw_type, raw_type.upper())
    for passthrough in ("description", "enum", "required", "minItems", "maxItems", "minimum", "maximum"):
        if passthrough in schema:
            cleaned[passthrough] = schema[passthrough]
    if "properties" in schema:
        cleaned["properties"] = {
            k: to_gemini_response_schema(v) for k, v in schema["properties"].items()
        }
    if "items" in schema:
        cleaned["items"] = to_gemini_response_schema(schema["items"])
    return cleaned
