"""LLM structured-output providers (Gemini, OpenAI-compatible) and offline ensemble engine."""

from __future__ import annotations

import json
import os
import random
import re
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from typing import Any

from reviewlens.schemas import (
    THEME_IDS,
    to_gemini_response_schema,
)


class ProviderError(RuntimeError):
    """Raised when an external LLM provider request fails."""


class ReviewAnalysisProvider(ABC):
    """Abstract interface returning raw JSON strings for structured output parsing."""

    name: str = "base"
    model: str = "unknown"

    @abstractmethod
    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
        temperature: float = 0.7,
        seed: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Execute one completion pass and return raw JSON text."""


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int = 60) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url=url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise ProviderError(f"HTTP {exc.code} from {url}: {err_body[:400]}") from exc
    except urllib.error.URLError as exc:
        raise ProviderError(f"Network error contacting {url}: {exc.reason}") from exc


class GeminiProvider(ReviewAnalysisProvider):
    """Google Gemini REST API provider using native responseSchema structured output."""

    name = "gemini"

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY", "")
        if not self.api_key:
            raise ProviderError("GEMINI_API_KEY is required for GeminiProvider.")
        self.model = model or os.environ.get("REVIEWLENS_GEMINI_MODEL", "gemini-2.5-flash")

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
        temperature: float = 0.7,
        seed: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent?key={self.api_key}"
        )
        gen_config: dict[str, Any] = {
            "temperature": temperature,
            "responseMimeType": "application/json",
            "responseSchema": to_gemini_response_schema(schema),
        }
        if seed is not None:
            gen_config["seed"] = seed

        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": gen_config,
        }
        data = _post_json(url, payload, headers={"Content-Type": "application/json"})
        candidates = data.get("candidates", [])
        if not candidates:
            raise ProviderError(f"Gemini returned no candidates: {json.dumps(data)[:300]}")
        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(part.get("text", "") for part in parts)
        if not text.strip():
            raise ProviderError("Gemini candidate contained empty text.")
        return text


class OpenAIProvider(ReviewAnalysisProvider):
    """OpenAI-compatible /v1/chat/completions provider with json_schema strict mode."""

    name = "openai"

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
    ) -> None:
        self.base_url = (
            base_url
            or os.environ.get("OPENAI_BASE_URL")
            or "https://api.openai.com/v1"
        ).rstrip("/")
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY") or (
            "local-key" if "localhost" in self.base_url or "127.0.0.1" in self.base_url else ""
        )
        if not self.api_key:
            raise ProviderError("OPENAI_API_KEY is required for OpenAIProvider.")
        self.model = model or os.environ.get("REVIEWLENS_OPENAI_MODEL", "gpt-4o-mini")

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
        temperature: float = 0.7,
        seed: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "reviewlens_structured_output",
                    "strict": True,
                    "schema": schema,
                },
            },
        }
        if seed is not None:
            payload["seed"] = seed

        try:
            data = _post_json(url, payload, headers=headers)
        except ProviderError as exc:
            # Some local OpenAI-compatible servers support json_object but not json_schema
            if "400" in str(exc) or "json_schema" in str(exc):
                payload["response_format"] = {"type": "json_object"}
                data = _post_json(url, payload, headers=headers)
            else:
                raise

        choices = data.get("choices", [])
        if not choices:
            raise ProviderError(f"OpenAI-compatible endpoint returned no choices: {json.dumps(data)[:300]}")
        content = choices[0].get("message", {}).get("content", "")
        if not content or not content.strip():
            raise ProviderError("OpenAI-compatible endpoint returned empty message content.")
        return content


# --- Offline Aspect-Clause + Stochastic Ensemble Engine (Zero API Key Fallback) ---

_THEME_PATTERNS: dict[str, dict[str, Any]] = {
    "product_quality": {
        "keywords": (
            "quality", "sturdy", "flimsy", "durable", "craftsmanship", "handmade", "material",
            "fabric", "linen", "flax", "softens", "tailoring", "stoneware", "clay", "glaze",
            "stitching", "seam", "seams", "button", "buttons", "thread", "fray", "fraying",
            "crack", "cracked", "chip", "chipped", "broke", "broken", "shatter", "shattered",
            "rough", "scratched", "scratch", "rim", "serum", "formula", "skin", "breakout",
            "breakouts", "redness", "irritation", "glow", "moisturizing", "absorb", "absorbs",
            "works well", "nourishing", "thick", "thin", "cheap", "well made", "well-made",
            "solid", "leaked", "leakproof", "drip", "dripping", "defective", "defect",
            "peeling", "faded", "dropper", "spilled",
        ),
        "weight": 1.0,
    },
    "sizing_and_fit": {
        "keywords": (
            "size", "sizes", "sizing", "fit", "fits", "fitted", "small", "smaller", "large", "larger",
            "tight", "loose fit", "too loose", "runs loose", "relaxed", "oversized",
            "shrunk", "shrink", "shrinkage", "length", "sleeve",
            "hem", "oz", "ounce", "ounces", "ml", "capacity", "tiny", "huge", "dimension",
            "height", "measurements", "size chart", "chest", "waist", "short", "long",
            "narrow", "wide",
        ),
        "weight": 1.05,
    },
    "packaging_and_shipping": {
        "keywords": (
            "package", "packaged", "packaging", "box", "mailer", "bubble wrap", "padding",
            "honeycomb paper", "paper scraps", "tissue", "wrapped", "unboxing", "shipping",
            "shipped", "delivery", "delivered", "arrived", "transit", "delay", "delayed",
            "late", "days", "weeks longer", "full week", "tracking", "carrier", "usps",
            "damaged in transit", "crushed", "bent", "seal", "leaked all over",
            "spilled inside", "reusable cloth bag", "securely wrapped",
        ),
        "weight": 1.0,
    },
    "pricing_and_value": {
        "keywords": (
            "price", "priced", "pricing", "cost", "expensive", "pricey", "overpriced", "steep",
            "cheap", "value", "worth", "money", "penny", "affordable", "bargain", "budget",
            "shipping fee", "shipping cost", "plus shipping", "$", "bucks", "refill", "repurchase",
        ),
        "weight": 1.1,
    },
    "customer_support": {
        "keywords": (
            "seller", "owner", "shop", "support", "customer service", "reply", "replied",
            "replies", "response", "responded", "message", "messaged", "dm", "email", "refund",
            "refunded", "replace", "replaced", "replacement", "exchange", "custom",
            "handwritten", "thank you card", "helpful", "kind", "kindly", "rude", "ignored",
            "ghosted", "accommodating",
        ),
        "weight": 1.1,
    },
    "usability_and_design": {
        "keywords": (
            "design", "gorgeous", "pretty", "beautiful", "cute", "aesthetic", "aesthetics",
            "color", "scent", "smell", "fragrance", "lavender", "aroma", "handle", "pour",
            "pouring", "pours", "comfort", "comfortable", "uncomfortable", "breathable", "itchy",
            "scratchy", "clean", "wash", "washing", "dishwasher", "microwave", "instructions",
            "care card", "label", "ergonomic", "clog", "clogs", "sticky", "greasy",
            "lightweight", "drape", "minimalist", "warm",
        ),
        "weight": 0.95,
    },
    "listing_accuracy": {
        "keywords": (
            "photo", "photos", "picture", "pictures", "listing", "description", "described",
            "advertised", "expected", "expectation", "accurate", "misleading", "swatch",
            "true to", "exact match", "nothing like", "different from", "misrepresented",
            "claim", "claims", "claimed", "chart", "amber", "beige", "sage",
        ),
        "weight": 1.15,
    },
}

_POSITIVE_WORDS: dict[str, float] = {
    "love": 0.85, "loved": 0.85, "amazing": 0.9, "gorgeous": 0.9, "beautiful": 0.85,
    "sturdy": 0.8, "solid": 0.75, "durable": 0.8, "well made": 0.85, "well-made": 0.85,
    "craftsmanship": 0.8, "fast": 0.75, "quick": 0.75, "quickly": 0.75, "prompt": 0.8,
    "helpful": 0.85, "kind": 0.8, "kindly": 0.8, "sweet": 0.7, "thoughtful": 0.8, "handwritten": 0.65,
    "worth": 0.75, "affordable": 0.75, "great": 0.8, "excellent": 0.9, "perfect": 0.95,
    "perfectly": 0.9, "true to": 0.8, "exact": 0.75, "accurate": 0.8, "breathable": 0.8,
    "comfortable": 0.8, "soft": 0.7, "softens": 0.75, "glow": 0.85, "glowing": 0.85, "smooth": 0.75,
    "calm": 0.7, "relaxing": 0.7, "cute": 0.7, "lovely": 0.8, "carefully": 0.75,
    "secure": 0.75, "securely": 0.75, "intact": 0.75, "replaced": 0.6, "refunded": 0.55, "free": 0.6,
    "accommodating": 0.8, "impressed": 0.85, "favorite": 0.9, "recommend": 0.85,
    "happy": 0.75, "pleased": 0.75, "vibrant": 0.8, "absorbs": 0.65, "fresh": 0.7,
    "neatly": 0.75, "gift": 0.55, "nourishing": 0.8, "hydrating": 0.8, "soothing": 0.8,
    "calming": 0.75, "airy": 0.7, "crisp": 0.65, "flawless": 0.9, "cleanly": 0.7,
    "gentle moisturizing": 0.85, "moisturizing": 0.8, "works well": 0.8, "prettier": 0.8,
    "keeps coffee warm": 0.75, "neat": 0.7,
}

_NEGATIVE_WORDS: dict[str, float] = {
    "broken": -0.9, "broke": -0.85, "chipped": -0.85, "cracked": -0.9, "shattered": -0.95,
    "crushed": -0.85, "bent": -0.75, "dented": -0.7, "damaged": -0.85, "flimsy": -0.85,
    "cheap": -0.8, "defective": -0.9, "leaked": -0.85, "leaking": -0.8, "spilled": -0.8,
    "drenched": -0.9, "mess": -0.8, "rushed": -0.7,
    "delayed": -0.75, "late": -0.7, "slow": -0.7, "forever": -0.8, "missing": -0.8,
    "overpriced": -0.85, "steep": -0.7, "expensive": -0.65, "pricey": -0.65,
    "ignored": -0.9, "ghosted": -0.9, "rude": -0.9, "unhelpful": -0.85,
    "misleading": -0.9, "inaccurate": -0.85, "off": -0.55, "wrong": -0.8,
    "tight": -0.65, "shrunk": -0.8, "shrink": -0.75, "loose": -0.5, "fraying": -0.75,
    "fray": -0.75, "uncomfortable": -0.8, "scratchy": -0.8, "itchy": -0.8, "scratched": -0.8,
    "overpowering": -0.75, "strong": -0.4, "headache": -0.85, "breakout": -0.9,
    "breakouts": -0.9, "redness": -0.85, "irritation": -0.85,
    "greasy": -0.75, "sticky": -0.75, "clog": -0.75, "clogs": -0.75,
    "dull": -0.7, "duller": -0.75, "darker": -0.55, "smaller": -0.65, "tiny": -0.65,
    "disappointed": -0.85, "disappointing": -0.85, "sadly": -0.65, "unfortunately": -0.6,
    "thin": -0.55, "barely": -0.6, "nothing like": -0.85, "not worth": -0.85, "fell off": -0.85,
    "fell": -0.6, "poor": -0.85, "worst": -0.95, "terrible": -0.9, "awful": -0.9,
    "waste": -0.9, "scam": -0.95, "rough": -0.65, "hot": -0.5, "burns": -0.8,
    "only wish": -0.35, "wish": -0.25, "zero tracking": -0.8, "no tracking": -0.8,
    "longer than promised": -0.8, "fee was high": -0.75, "shipping fee was high": -0.75,
    "took 10 days": -0.75, "took 13 days": -0.8, "awkward": -0.65,
}

_NEGATIONS = ("not", "no", "never", "neither", "barely", "hardly", "without", "wasn't", "didn't", "doesn't", "isn't", "don't", "won't")
_SARCASM_PATTERNS = (
    r"\boh\s+(?:great|fantastic|wonderful|joy|yay)\b",
    r"\byeah\s+right\b",
    r"\bsupposed\s+to\s+be\b",
    r"['\"](?:leakproof|handmade|luxury|preshrunk|unbreakable)['\"]",
)

_ACTION_PLAYBOOK: dict[str, dict[str, Any]] = {
    "packaging_and_shipping": {
        "title": "Upgrade protective transit packaging & set clear dispatch expectations",
        "effort": "quick_win",
        "actions": [
            "Switch fragile/liquid items to double-walled kraft mailers with corner inserts or neck-seal shrink bands.",
            "Add a pre-shipment packing checklist card so bubble wrap/cushioning thickness is standardized.",
            "Include automated tracking & realistic handmade dispatch lead times in order confirmation emails.",
        ],
        "expected_impact": "Cuts transit-damage refunds and turns negative delivery surprises into neutral/positive unboxing reviews.",
    },
    "sizing_and_fit": {
        "title": "Publish real-world reference measurements and shrinkage guidance",
        "effort": "quick_win",
        "actions": [
            "Add flat-lay garment/item measurements alongside a visual scale photo (ruler, hand, or model height/size).",
            "Call out fit tendency (e.g., 'relaxed cut' vs 'runs snug; size up if between sizes') right in the first two bullet points.",
            "Note expected wash shrinkage or exact liquid/mug fill capacity in oz/ml.",
        ],
        "expected_impact": "Reduces size-related returns and bridges the gap between customer expectations and actual fit.",
    },
    "listing_accuracy": {
        "title": "Refresh listing photos under natural light and align copy claims",
        "effort": "quick_win",
        "actions": [
            "Reshoot main gallery images in neutral daylight so colors, glaze tones, or fabric texture match reality.",
            "Remove or qualify absolute claims (e.g., replace 'leakproof' with 'travel-safe when upright with cap tightened').",
            "Add a dedicated close-up slide highlighting artisanal texture or natural material variation.",
        ],
        "expected_impact": "Improves buyer trust before checkout and prevents 'not as pictured' negative reviews.",
    },
    "product_quality": {
        "title": "Tighten pre-ship QC inspection on weak points mentioned by buyers",
        "effort": "moderate",
        "actions": [
            "Inspect stress points (stitching seams, button reinforcement, glaze rims, pump/dropper seals) prior to packing.",
            "Run a small-batch stress/leak test across 10 units to isolate supplier or curing variance.",
            "Include a concise care & durability insert card explaining proper wash/heat/storage handling.",
        ],
        "expected_impact": "Addresses root-cause defects directly and protects repeat purchase rate and star rating.",
    },
    "pricing_and_value": {
        "title": "Boost perceived value through bundle tiers and transparent small-batch storytelling",
        "effort": "moderate",
        "actions": [
            "Offer a value 2-pack or refill pouch tier with lower per-unit cost and combined shipping.",
            "Highlight small-batch materials, labor hours, or local sourcing clearly in listing graphics to justify price.",
            "Consider lowering free-shipping threshold slightly or offering sample add-ons on flagship SKUs.",
        ],
        "expected_impact": "Improves price-to-value perception without eroding thin small-seller margins via across-the-board discounts.",
    },
    "usability_and_design": {
        "title": "Refine ergonomic/sensory friction points and add a care & usage guide",
        "effort": "moderate",
        "actions": [
            "Address specific comfort/ergonomic notes (e.g., handle clearance, scent intensity, collar softness) in the next batch.",
            "Offer an unscented/mild variant or clearer usage dosing instructions to reduce sensory complaints.",
            "Clarify microwave/dishwasher/wash-cycle suitability directly on a branded care tag.",
        ],
        "expected_impact": "Transforms minor daily-use annoyances into standout positive usability feedback.",
    },
    "customer_support": {
        "title": "Standardize rapid-response templates and proactive damage recovery",
        "effort": "quick_win",
        "actions": [
            "Set a 12-hour message SLA target with saved quick-reply templates for damaged/sizing inquiries.",
            "Empower instant photo-verified replacements or partial credits before buyers escalate to platform claims.",
            "Maintain a brief personal thank-you note inside shipments, which buyers consistently praise.",
        ],
        "expected_impact": "Preserves 4-to-5-star recovery potential even when shipping or sizing issues occur.",
    },
}


class OfflineEnsembleProvider(ReviewAnalysisProvider):
    """Zero-dependency local analyzer that simulates temperature & prompt-variant stochasticity."""

    name = "offline"
    model = "reviewlens-aspect-ensemble-v1"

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
        task = meta.get("task")
        if task == "improvement_synthesis" or "CONSENSUS THEME & SENTIMENT MATRIX" in user_prompt:
            return self._synthesize_improvements(user_prompt)
        return self._classify_review(system_prompt, user_prompt, temperature=temperature, seed=seed)

    def _split_clauses(self, text: str) -> list[str]:
        parts = re.split(
            r"(?<=[.!?])\s+|\s*(?:,\s*(?:but|though|although|however|yet|except|even if|plus)\s+|;\s*|,\s+(?=(?:sadly|unfortunately|only wish|just wish)\b))",
            text,
            flags=re.IGNORECASE,
        )
        clauses = [p.strip(" ,.;") for p in parts if p and p.strip(" ,.;")]
        return clauses if clauses else [text.strip()]

    def _score_clause_sentiment(self, clause: str, rng: random.Random, temp: float, contrast_boost: float) -> float:
        lower = clause.lower()
        tokens = re.findall(r"[a-z']+|\$\d+", lower)
        score = 0.0
        hits = 0

        # Check multi-word phrases first
        for phrase, val in {**_POSITIVE_WORDS, **_NEGATIVE_WORDS}.items():
            if " " in phrase and phrase in lower:
                score += val
                hits += 1

        for idx, tok in enumerate(tokens):
            val = _POSITIVE_WORDS.get(tok, _NEGATIVE_WORDS.get(tok))
            if val is None:
                continue
            window = tokens[max(0, idx - 3) : idx]
            negated = any(n in window for n in _NEGATIONS)
            if negated:
                val = -val * 0.85
            score += val
            hits += 1

        # Sarcasm check
        if any(re.search(pat, lower) for pat in _SARCASM_PATTERNS):
            score = -abs(score) - 0.55 * contrast_boost
            hits += 1

        if hits == 0:
            base = 0.0
        else:
            base = max(-1.0, min(1.0, score / max(1.0, hits ** 0.65)))

        if temp > 0:
            base += rng.gauss(0.0, 0.09 * temp)
        return max(-1.0, min(1.0, round(base, 2)))

    def _classify_review(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        seed: int | None,
    ) -> str:
        review_match = re.search(
            r"TARGET REVIEW TO CLASSIFY:\s*(\{[\s\S]*?\})\s*REQUIRED JSON SCHEMA:",
            user_prompt,
        )
        review_obj = json.loads(review_match.group(1)) if review_match else {"review_id": "r-1", "text": user_prompt}
        review_id = str(review_obj.get("review_id", "r-1"))
        text = str(review_obj.get("text", ""))
        rating_raw = review_obj.get("rating")
        rating: float | None = None
        if isinstance(rating_raw, str) and "/" in rating_raw:
            try:
                rating = float(rating_raw.split("/")[0])
            except ValueError:
                rating = None

        variant_match = re.search(r"Pass focus \(([^)]+)\):", system_prompt)
        variant = variant_match.group(1) if variant_match else "base"

        rng = random.Random(f"{review_id}:{seed}:{variant}")
        clauses = self._split_clauses(text)
        contrast_boost = 1.25 if variant == "contrast_aware" else 1.0

        theme_scores: dict[str, dict[str, Any]] = {}
        for clause in clauses:
            clause_lower = clause.lower()
            clause_pol = self._score_clause_sentiment(clause, rng, temperature, contrast_boost)

            # Adjust borderline neutral polarity gently using rating if clause itself was ambiguous
            if abs(clause_pol) < 0.15 and rating is not None:
                if rating >= 4.5:
                    clause_pol = round(clause_pol + 0.25, 2)
                elif rating <= 2.0:
                    clause_pol = round(clause_pol - 0.25, 2)

            for theme_id in THEME_IDS:
                spec = _THEME_PATTERNS[theme_id]
                matched_kws = [
                    kw for kw in spec["keywords"]
                    if (kw == "$" and "$" in clause_lower)
                    or (kw != "$" and re.search(rf"\b{re.escape(kw)}\b", clause_lower))
                ]
                # Disambiguate overlapping shipping-cost & broken-tracking terms
                if theme_id == "packaging_and_shipping" and "shipping" in matched_kws:
                    if re.search(r"\b(?:plus\s+shipping|shipping\s+(?:fee|cost)|return\s+shipping)\b", clause_lower):
                        matched_kws = [k for k in matched_kws if k != "shipping"]
                if theme_id == "product_quality" and "broke" in matched_kws and "tracking" in clause_lower:
                    matched_kws = [k for k in matched_kws if k != "broke"]
                if not matched_kws:
                    continue

                activation = len(matched_kws) * spec["weight"]
                if variant == "boundary_strict" and theme_id in ("packaging_and_shipping", "listing_accuracy"):
                    activation *= 1.15
                if variant == "seller_ops_focus" and theme_id in ("customer_support", "pricing_and_value"):
                    activation *= 1.15
                if temperature > 0:
                    activation += rng.gauss(0.0, 0.28 * temperature)

                # Borderline single weak match can drop out on some stochastic passes
                if activation < 0.82:
                    continue

                entry = theme_scores.setdefault(
                    theme_id,
                    {"polarities": [], "quotes": [], "keywords": []},
                )
                entry["polarities"].append(clause_pol)
                entry["quotes"].append(clause[:140])
                entry["keywords"].extend(matched_kws)

        # Fallback if short review had no keyword hits
        if not theme_scores:
            pol = self._score_clause_sentiment(text, rng, temperature, contrast_boost)
            if rating is not None and abs(pol) < 0.2:
                pol = 0.7 if rating >= 4 else (-0.7 if rating <= 2 else 0.0)
            theme_scores["product_quality"] = {
                "polarities": [pol],
                "quotes": [text.strip()[:140]],
                "keywords": ["general"],
            }

        classifications: list[dict[str, Any]] = []
        for theme_id, info in theme_scores.items():
            pols = info["polarities"]
            avg_pol = max(-1.0, min(1.0, round(sum(pols) / len(pols), 2)))
            has_pos = any(p >= 0.2 for p in pols)
            has_neg = any(p <= -0.2 for p in pols)
            if has_pos and has_neg:
                sentiment = "mixed"
            elif avg_pol >= 0.18:
                sentiment = "positive"
            elif avg_pol <= -0.18:
                sentiment = "negative"
            else:
                sentiment = "neutral"

            # Pick the clause quote with strongest absolute polarity matching the theme
            best_idx = max(
                range(len(info["quotes"])),
                key=lambda i: (abs(pols[i]), len(info["quotes"][i])),
            )
            classifications.append(
                {
                    "theme": theme_id,
                    "sentiment": sentiment,
                    "polarity": avg_pol,
                    "evidence_quote": info["quotes"][best_idx],
                }
            )

        sent_set = {c["sentiment"] for c in classifications}
        mean_pol = sum(c["polarity"] for c in classifications) / len(classifications)
        if ("positive" in sent_set and "negative" in sent_set) or "mixed" in sent_set:
            overall = "mixed"
        elif mean_pol >= 0.18:
            overall = "positive"
        elif mean_pol <= -0.18:
            overall = "negative"
        else:
            overall = "neutral"

        reasoning = (
            f"[{variant}] Analyzed {len(clauses)} clause(s). Detected themes: "
            + ", ".join(f"{c['theme']}={c['sentiment']}({c['polarity']:+.2f})" for c in classifications)
            + "."
        )
        return json.dumps(
            {
                "review_id": review_id,
                "reasoning": reasoning,
                "overall_sentiment": overall,
                "theme_classifications": classifications,
            }
        )

    def _synthesize_improvements(self, user_prompt: str) -> str:
        matrix_match = re.search(
            r"CONSENSUS THEME & SENTIMENT MATRIX:\s*(\[[\s\S]*?\])\s*REQUIRED JSON SCHEMA:",
            user_prompt,
        )
        themes = json.loads(matrix_match.group(1)) if matrix_match else []
        total_match = re.search(r"TOTAL ANALYZED REVIEWS:\s*(\d+)", user_prompt)
        total_reviews = int(total_match.group(1)) if total_match else max(1, len(themes))

        ranked: list[tuple[float, dict[str, Any]]] = []
        for ts in themes:
            counts = ts.get("sentiment_counts", {})
            neg = counts.get("negative", 0)
            mix = counts.get("mixed", 0)
            mentions = max(1, ts.get("mention_count", 1))
            avg_pol = float(ts.get("average_polarity", 0.0))
            severity = (neg * 2.0 + mix * 0.9) / max(1, total_reviews) + max(0.0, -avg_pol) * 0.35
            if neg > 0 or mix > 0 or avg_pol < 0.25:
                ranked.append((severity, ts))

        ranked.sort(key=lambda pair: pair[0], reverse=True)

        improvements: list[dict[str, Any]] = []
        for severity, ts in ranked[:6]:
            theme_id = ts["theme"]
            playbook = _ACTION_PLAYBOOK.get(theme_id, _ACTION_PLAYBOOK["product_quality"])
            counts = ts.get("sentiment_counts", {})
            neg = counts.get("negative", 0)
            mix = counts.get("mixed", 0)
            neg_quotes = ts.get("negative_quotes", []) + ts.get("mixed_or_neutral_quotes", [])
            quote_snippet = f' Example feedback: "{neg_quotes[0]}".' if neg_quotes else ""

            if severity >= 0.75 or neg >= max(3, int(total_reviews * 0.25)):
                priority = "critical"
            elif severity >= 0.45 or neg >= 2:
                priority = "high"
            elif severity >= 0.25:
                priority = "medium"
            else:
                priority = "low"

            improvements.append(
                {
                    "title": playbook["title"],
                    "target_theme": theme_id,
                    "priority": priority,
                    "effort": playbook["effort"],
                    "rationale": (
                        f"{ts['label']} appeared in {ts['mention_count']}/{total_reviews} reviews "
                        f"with {neg} negative and {mix} mixed mentions (avg polarity {ts['average_polarity']:+.2f})."
                        f"{quote_snippet}"
                    ),
                    "concrete_actions": playbook["actions"],
                    "expected_impact": playbook["expected_impact"],
                }
            )

        if not improvements:
            improvements.append(
                {
                    "title": "Maintain winning strengths and turn happy buyers into repeat advocates",
                    "target_theme": themes[0]["theme"] if themes else "customer_support",
                    "priority": "low",
                    "effort": "quick_win",
                    "rationale": (
                        f"Across {total_reviews} reviews, no theme showed significant negative friction; "
                        "focus on retaining quality consistency and encouraging repeat purchases."
                    ),
                    "concrete_actions": [
                        "Add a small thank-you card with a repeat-buyer discount code inside orders.",
                        "Feature top customer praise quotes directly in product listing gallery slides.",
                    ],
                    "expected_impact": "Sustains high ratings and increases organic word-of-mouth referrals.",
                }
            )

        top_strength = max(themes, key=lambda t: t.get("average_polarity", -1.0)) if themes else None
        top_pain = ranked[0][1] if ranked else None
        summary_parts = [f"Analyzed {total_reviews} small-seller reviews using self-consistent theme classification."]
        if top_strength:
            summary_parts.append(
                f"Strongest asset is {top_strength['label']} (avg polarity {top_strength['average_polarity']:+.2f})."
            )
        if top_pain:
            summary_parts.append(
                f"Top improvement focus is {top_pain['label']} ({top_pain['sentiment_counts'].get('negative', 0)} negative, "
                f"{top_pain['sentiment_counts'].get('mixed', 0)} mixed mentions)."
            )

        return json.dumps(
            {
                "executive_summary": " ".join(summary_parts),
                "improvements": improvements,
            }
        )


def create_provider(
    provider_name: str,
    model: str | None = None,
    base_url: str | None = None,
) -> ReviewAnalysisProvider:
    """Factory creating the requested structured-output provider."""
    normalized = provider_name.strip().lower()
    if normalized == "offline":
        return OfflineEnsembleProvider()
    if normalized == "gemini":
        return GeminiProvider(model=model)
    if normalized in ("openai", "ollama", "local-openai"):
        effective_base = base_url
        if normalized == "ollama" and not effective_base:
            effective_base = "http://localhost:11434/v1"
        return OpenAIProvider(model=model, base_url=effective_base)
    raise ValueError(f"Unsupported provider '{provider_name}'. Choose from: offline, gemini, openai, ollama.")
