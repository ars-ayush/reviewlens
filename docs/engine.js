/* Standalone browser ReviewLens engine (ports schemas, prompts, aspect ensemble & self-consistency). */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.ReviewLensEngine = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const PROMPT_VERSION = "1.2.0";
  const SENTIMENT_VALUES = ["positive", "negative", "neutral", "mixed"];
  const PROMPT_VARIANTS = [
    "base",
    "evidence_first",
    "boundary_strict",
    "contrast_aware",
    "seller_ops_focus",
  ];

  const VARIANT_INSTRUCTIONS = {
    base: "Analyze each clause carefully, separate distinct themes, and assign accurate per-theme sentiment.",
    evidence_first:
      "First extract exact verbatim phrase spans from the review for every complaint or praise, then map each phrase span to its closest theme and sentiment.",
    boundary_strict:
      "Pay special attention to disambiguation rules (e.g., transit damage vs intrinsic defect, sizing chart inaccuracy vs fit preference) before finalizing labels.",
    contrast_aware:
      "Scan specifically for contrast markers ('but', 'however', 'although', 'except', sarcasm) so mixed reviews never collapse into a single oversimplified polarity.",
    seller_ops_focus:
      "Evaluate the review from the perspective of an independent small-shop owner looking for specific root causes (materials, packing, photos, sizing, response speed).",
  };

  const THEME_TAXONOMY = [
    {
      id: "product_quality",
      label: "Product Quality & Craftsmanship",
      description: "Material durability, build finish, ingredients, stitching, defects, or longevity.",
      inclusion_cues: ["sturdy", "flimsy", "handmade finish", "glaze", "stitching", "broke after use", "skin reaction", "texture", "craftsmanship", "cheap material"],
      disambiguation_rule: "Use product_quality for intrinsic item defects or material quality. If an item arrived shattered because the outer box had zero padding, also tag packaging_and_shipping.",
      keywords: [
        "quality", "sturdy", "flimsy", "durable", "craftsmanship", "handmade", "material",
        "fabric", "linen", "flax", "softens", "tailoring", "stoneware", "clay", "glaze",
        "stitching", "seam", "seams", "button", "buttons", "thread", "fray", "fraying",
        "crack", "cracked", "chip", "chipped", "broke", "broken", "shatter", "shattered",
        "rough", "scratched", "scratch", "rim", "serum", "formula", "skin", "breakout",
        "breakouts", "redness", "irritation", "glow", "moisturizing", "absorb", "absorbs",
        "works well", "nourishing", "thick", "thin", "cheap", "well made", "well-made",
        "solid", "leaked", "leakproof", "drip", "dripping", "defective", "defect",
        "peeling", "faded", "dropper", "spilled",
      ],
      weight: 1.0,
    },
    {
      id: "sizing_and_fit",
      label: "Sizing, Fit & Dimensions",
      description: "Actual dimensions, garment fit, capacity, weight, or mismatch against size charts.",
      inclusion_cues: ["runs small", "runs large", "tight", "loose", "smaller than expected", "holds 12 oz", "length", "shrinkage", "size chart"],
      disambiguation_rule: "Use sizing_and_fit when size, capacity, or proportions are discussed; if the complaint specifically blames inaccurate product listing measurements, pair with listing_accuracy.",
      keywords: [
        "size", "sizes", "sizing", "fit", "fits", "fitted", "small", "smaller", "large", "larger",
        "tight", "loose fit", "too loose", "runs loose", "relaxed", "oversized",
        "shrunk", "shrink", "shrinkage", "length", "sleeve",
        "hem", "oz", "ounce", "ounces", "ml", "capacity", "tiny", "huge", "dimension",
        "height", "measurements", "size chart", "chest", "waist", "short", "long",
        "narrow", "wide",
      ],
      weight: 1.05,
    },
    {
      id: "packaging_and_shipping",
      label: "Packaging & Delivery",
      description: "Protective wrap, transit damage, shipping speed, tracking updates, and unboxing presentation.",
      inclusion_cues: ["bubble wrap", "box crushed", "arrived broken", "delayed", "fast shipping", "leaked in transit", "gift ready", "cute packaging", "tracking"],
      disambiguation_rule: "Covers delivery speed and transit protection/unboxing. Separate from customer_support unless the buyer mentions contacting the seller about a shipment.",
      keywords: [
        "package", "packaged", "packaging", "box", "mailer", "bubble wrap", "padding",
        "honeycomb paper", "paper scraps", "tissue", "wrapped", "unboxing", "shipping",
        "shipped", "delivery", "delivered", "arrived", "transit", "delay", "delayed",
        "late", "days", "weeks longer", "full week", "tracking", "carrier", "usps",
        "damaged in transit", "crushed", "bent", "seal", "leaked all over",
        "spilled inside", "reusable cloth bag", "securely wrapped",
      ],
      weight: 1.0,
    },
    {
      id: "pricing_and_value",
      label: "Pricing & Value for Money",
      description: "Perceived worth relative to price, shipping fee fairness, and small-batch cost justification.",
      inclusion_cues: ["worth every penny", "overpriced", "expensive for the size", "great value", "pricey", "affordable", "shipping cost", "repeat purchase value"],
      disambiguation_rule: "Tag only when cost, affordability, or value-for-money is explicitly or implicitly evaluated.",
      keywords: [
        "price", "priced", "pricing", "cost", "expensive", "pricey", "overpriced", "steep",
        "cheap", "value", "worth", "money", "penny", "affordable", "bargain", "budget",
        "shipping fee", "shipping cost", "plus shipping", "$", "bucks", "refill", "repurchase",
      ],
      weight: 1.1,
    },
    {
      id: "customer_support",
      label: "Seller Communication & Support",
      description: "Seller responsiveness, replacement/refund handling, custom requests, and personal touch.",
      inclusion_cues: ["replied quickly", "replaced right away", "ignored my message", "refund", "handwritten note", "custom order", "helpful seller", "rude"],
      disambiguation_rule: "Focuses on human interaction with the shop owner/support team, including handwritten notes or issue resolution.",
      keywords: [
        "seller", "owner", "shop", "support", "customer service", "reply", "replied",
        "replies", "response", "responded", "message", "messaged", "dm", "email", "refund",
        "refunded", "replace", "replaced", "replacement", "exchange", "custom",
        "handwritten", "thank you card", "helpful", "kind", "kindly", "rude", "ignored",
        "ghosted", "accommodating",
      ],
      weight: 1.1,
    },
    {
      id: "usability_and_design",
      label: "Usability, Aesthetics & Care",
      description: "Visual appeal, ergonomics, comfort, scent, ease of cleaning/use, and care instructions.",
      inclusion_cues: ["gorgeous color", "uncomfortable handle", "hard to clean", "strong smell", "easy to pour", "aesthetics", "care card", "dropper clogs"],
      disambiguation_rule: "Captures design, sensory appeal, and day-to-day functional usability rather than structural defects.",
      keywords: [
        "design", "gorgeous", "pretty", "beautiful", "cute", "aesthetic", "aesthetics",
        "color", "scent", "smell", "fragrance", "lavender", "aroma", "handle", "pour",
        "pouring", "pours", "comfort", "comfortable", "uncomfortable", "breathable", "itchy",
        "scratchy", "clean", "wash", "washing", "dishwasher", "microwave", "instructions",
        "care card", "label", "ergonomic", "clog", "clogs", "sticky", "greasy",
        "lightweight", "drape", "minimalist", "warm",
      ],
      weight: 0.95,
    },
    {
      id: "listing_accuracy",
      label: "Listing & Photo Accuracy",
      description: "How faithfully photos, color swatches, and descriptions match the delivered item.",
      inclusion_cues: ["looks just like photo", "color was duller", "misleading photo", "description missed", "not as advertised", "true to picture", "exact match"],
      disambiguation_rule: "Use when the buyer compares expectations set by the product page against what arrived.",
      keywords: [
        "photo", "photos", "picture", "pictures", "listing", "description", "described",
        "advertised", "expected", "expectation", "accurate", "misleading", "swatch",
        "true to", "exact match", "nothing like", "different from", "misrepresented",
        "claim", "claims", "claimed", "chart", "amber", "beige", "sage",
      ],
      weight: 1.15,
    },
  ];

  const THEME_LABELS = Object.fromEntries(THEME_TAXONOMY.map((t) => [t.id, t.label]));
  const THEME_IDS = THEME_TAXONOMY.map((t) => t.id);

  const POSITIVE_WORDS = {
    love: 0.85, loved: 0.85, amazing: 0.9, gorgeous: 0.9, beautiful: 0.85,
    sturdy: 0.8, solid: 0.75, durable: 0.8, "well made": 0.85, "well-made": 0.85,
    craftsmanship: 0.8, fast: 0.75, quick: 0.75, quickly: 0.75, prompt: 0.8,
    helpful: 0.85, kind: 0.8, kindly: 0.8, sweet: 0.7, thoughtful: 0.8, handwritten: 0.65,
    worth: 0.75, affordable: 0.75, great: 0.8, excellent: 0.9, perfect: 0.95,
    perfectly: 0.9, "true to": 0.8, exact: 0.75, accurate: 0.8, breathable: 0.8,
    comfortable: 0.8, soft: 0.7, softens: 0.75, glow: 0.85, glowing: 0.85, smooth: 0.75,
    calm: 0.7, relaxing: 0.7, cute: 0.7, lovely: 0.8, carefully: 0.75,
    secure: 0.75, securely: 0.75, intact: 0.75, replaced: 0.6, refunded: 0.55, free: 0.6,
    accommodating: 0.8, impressed: 0.85, favorite: 0.9, recommend: 0.85,
    happy: 0.75, pleased: 0.75, vibrant: 0.8, absorbs: 0.65, fresh: 0.7,
    neatly: 0.75, gift: 0.55, nourishing: 0.8, hydrating: 0.8, soothing: 0.8,
    calming: 0.75, airy: 0.7, crisp: 0.65, flawless: 0.9, cleanly: 0.7,
    "gentle moisturizing": 0.85, moisturizing: 0.8, "works well": 0.8, prettier: 0.8,
    "keeps coffee warm": 0.75, neat: 0.7,
  };

  const NEGATIVE_WORDS = {
    broken: -0.9, broke: -0.85, chipped: -0.85, cracked: -0.9, shattered: -0.95,
    crushed: -0.85, bent: -0.75, dented: -0.7, damaged: -0.85, flimsy: -0.85,
    cheap: -0.8, defective: -0.9, leaked: -0.85, leaking: -0.8, spilled: -0.8,
    drenched: -0.9, mess: -0.8, rushed: -0.7,
    delayed: -0.75, late: -0.7, slow: -0.7, forever: -0.8, missing: -0.8,
    overpriced: -0.85, steep: -0.7, expensive: -0.65, pricey: -0.65,
    ignored: -0.9, ghosted: -0.9, rude: -0.9, unhelpful: -0.85,
    misleading: -0.9, inaccurate: -0.85, off: -0.55, wrong: -0.8,
    tight: -0.65, shrunk: -0.8, shrink: -0.75, loose: -0.5, fraying: -0.75,
    fray: -0.75, uncomfortable: -0.8, scratchy: -0.8, itchy: -0.8, scratched: -0.8,
    overpowering: -0.75, strong: -0.4, headache: -0.85, breakout: -0.9,
    breakouts: -0.9, redness: -0.85, irritation: -0.85,
    greasy: -0.75, sticky: -0.75, clog: -0.75, clogs: -0.75,
    dull: -0.7, duller: -0.75, darker: -0.55, smaller: -0.65, tiny: -0.65,
    disappointed: -0.85, disappointing: -0.85, sadly: -0.65, unfortunately: -0.6,
    thin: -0.55, barely: -0.6, "nothing like": -0.85, "not worth": -0.85, "fell off": -0.85,
    fell: -0.6, poor: -0.85, worst: -0.95, terrible: -0.9, awful: -0.9,
    waste: -0.9, scam: -0.95, rough: -0.65, hot: -0.5, burns: -0.8,
    "only wish": -0.35, wish: -0.25, "zero tracking": -0.8, "no tracking": -0.8,
    "longer than promised": -0.8, "fee was high": -0.75, "shipping fee was high": -0.75,
    "took 10 days": -0.75, "took 13 days": -0.8, awkward: -0.65,
  };

  const NEGATIONS = new Set([
    "not", "no", "never", "neither", "barely", "hardly", "without",
    "wasn't", "didn't", "doesn't", "isn't", "don't", "won't",
  ]);

  const SARCASM_PATTERNS = [
    /\boh\s+(?:great|fantastic|wonderful|joy|yay)\b/i,
    /\byeah\s+right\b/i,
    /\bsupposed\s+to\s+be\b/i,
    /['"](?:leakproof|handmade|luxury|preshrunk|unbreakable)['"]/i,
  ];

  const ACTION_PLAYBOOK = {
    packaging_and_shipping: {
      title: "Upgrade protective transit packaging & set clear dispatch expectations",
      effort: "quick_win",
      actions: [
        "Switch fragile/liquid items to double-walled kraft mailers with corner inserts or neck-seal shrink bands.",
        "Add a pre-shipment packing checklist card so bubble wrap/cushioning thickness is standardized.",
        "Include automated tracking & realistic handmade dispatch lead times in order confirmation emails.",
      ],
      expected_impact: "Cuts transit-damage refunds and turns negative delivery surprises into neutral/positive unboxing reviews.",
    },
    sizing_and_fit: {
      title: "Publish real-world reference measurements and shrinkage guidance",
      effort: "quick_win",
      actions: [
        "Add flat-lay garment/item measurements alongside a visual scale photo (ruler, hand, or model height/size).",
        "Call out fit tendency (e.g., 'relaxed cut' vs 'runs snug; size up if between sizes') right in the first two bullet points.",
        "Note expected wash shrinkage or exact liquid/mug fill capacity in oz/ml.",
      ],
      expected_impact: "Reduces size-related returns and bridges the gap between customer expectations and actual fit.",
    },
    listing_accuracy: {
      title: "Refresh listing photos under natural light and align copy claims",
      effort: "quick_win",
      actions: [
        "Reshoot main gallery images in neutral daylight so colors, glaze tones, or fabric texture match reality.",
        "Remove or qualify absolute claims (e.g., replace 'leakproof' with 'travel-safe when upright with cap tightened').",
        "Add a dedicated close-up slide highlighting artisanal texture or natural material variation.",
      ],
      expected_impact: "Improves buyer trust before checkout and prevents 'not as pictured' negative reviews.",
    },
    product_quality: {
      title: "Tighten pre-ship QC inspection on weak points mentioned by buyers",
      effort: "moderate",
      actions: [
        "Inspect stress points (stitching seams, button reinforcement, glaze rims, pump/dropper seals) prior to packing.",
        "Run a small-batch stress/leak test across 10 units to isolate supplier or curing variance.",
        "Include a concise care & durability insert card explaining proper wash/heat/storage handling.",
      ],
      expected_impact: "Addresses root-cause defects directly and protects repeat purchase rate and star rating.",
    },
    pricing_and_value: {
      title: "Boost perceived value through bundle tiers and transparent small-batch storytelling",
      effort: "moderate",
      actions: [
        "Offer a value 2-pack or refill pouch tier with lower per-unit cost and combined shipping.",
        "Highlight small-batch materials, labor hours, or local sourcing clearly in listing graphics to justify price.",
        "Consider lowering free-shipping threshold slightly or offering sample add-ons on flagship SKUs.",
      ],
      expected_impact: "Improves price-to-value perception without eroding thin small-seller margins via across-the-board discounts.",
    },
    usability_and_design: {
      title: "Refine ergonomic/sensory friction points and add a care & usage guide",
      effort: "moderate",
      actions: [
        "Address specific comfort/ergonomic notes (e.g., handle clearance, scent intensity, collar softness) in the next batch.",
        "Offer an unscented/mild variant or clearer usage dosing instructions to reduce sensory complaints.",
        "Clarify microwave/dishwasher/wash-cycle suitability directly on a branded care tag.",
      ],
      expected_impact: "Transforms minor daily-use annoyances into standout positive usability feedback.",
    },
    customer_support: {
      title: "Standardize rapid-response templates and proactive damage recovery",
      effort: "quick_win",
      actions: [
        "Set a 12-hour message SLA target with saved quick-reply templates for damaged/sizing inquiries.",
        "Empower instant photo-verified replacements or partial credits before buyers escalate to platform claims.",
        "Maintain a brief personal thank-you note inside shipments, which buyers consistently praise.",
      ],
      expected_impact: "Preserves 4-to-5-star recovery potential even when shipping or sizing issues occur.",
    },
  };

  const CLASSIFICATION_SCHEMA = {
    type: "object",
    additionalProperties: false,
    required: ["review_id", "reasoning", "overall_sentiment", "theme_classifications"],
    properties: {
      review_id: { type: "string", minLength: 1 },
      reasoning: { type: "string", minLength: 10 },
      overall_sentiment: { type: "string", enum: SENTIMENT_VALUES },
      theme_classifications: {
        type: "array",
        minItems: 1,
        maxItems: THEME_IDS.length,
        items: {
          type: "object",
          additionalProperties: false,
          required: ["theme", "sentiment", "polarity", "evidence_quote"],
          properties: {
            theme: { type: "string", enum: THEME_IDS },
            sentiment: { type: "string", enum: SENTIMENT_VALUES },
            polarity: { type: "number", minimum: -1.0, maximum: 1.0 },
            evidence_quote: { type: "string", minLength: 2 },
          },
        },
      },
    },
  };

  function hashSeed(str) {
    let h = 2166136261 >>> 0;
    for (let i = 0; i < str.length; i++) {
      h ^= str.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return h >>> 0;
  }

  function createRng(seedStr) {
    let a = hashSeed(seedStr) || 1;
    function nextUniform() {
      a |= 0;
      a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    }
    function gauss(mean = 0, std = 1) {
      const u1 = Math.max(1e-7, nextUniform());
      const u2 = nextUniform();
      const z = Math.sqrt(-2.0 * Math.log(u1)) * Math.cos(2.0 * Math.PI * u2);
      return mean + z * std;
    }
    return { gauss };
  }

  function escapeRegex(s) {
    return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function splitClauses(text) {
    const parts = text.split(
      /(?<=[.!?])\s+|\s*(?:,\s*(?:but|though|although|however|yet|except|even if|plus)\s+|;\s*|,\s+(?=(?:sadly|unfortunately|only wish|just wish)\b))/i
    );
    const clauses = parts.map((p) => p.replace(/^[\s,.;]+|[\s,.;]+$/g, "")).filter(Boolean);
    return clauses.length ? clauses : [text.trim()];
  }

  function scoreClauseSentiment(clause, rng, temp, contrastBoost) {
    const lower = clause.toLowerCase();
    const tokens = lower.match(/[a-z']+|\$\d+/g) || [];
    let score = 0;
    let hits = 0;

    for (const [phrase, val] of Object.entries({ ...POSITIVE_WORDS, ...NEGATIVE_WORDS })) {
      if (phrase.includes(" ") && lower.includes(phrase)) {
        score += val;
        hits += 1;
      }
    }

    for (let idx = 0; idx < tokens.length; idx++) {
      const tok = tokens[idx];
      let val = POSITIVE_WORDS[tok] ?? NEGATIVE_WORDS[tok];
      if (val === undefined) continue;
      const win = tokens.slice(Math.max(0, idx - 3), idx);
      if (win.some((w) => NEGATIONS.has(w))) {
        val = -val * 0.85;
      }
      score += val;
      hits += 1;
    }

    if (SARCASM_PATTERNS.some((pat) => pat.test(lower))) {
      score = -Math.abs(score) - 0.55 * contrastBoost;
      hits += 1;
    }

    let base = hits === 0 ? 0.0 : Math.max(-1.0, Math.min(1.0, score / Math.pow(Math.max(1, hits), 0.65)));
    if (temp > 0) base += rng.gauss(0, 0.09 * temp);
    return Math.max(-1.0, Math.min(1.0, Math.round(base * 100) / 100));
  }

  function classifyReviewPass(review, passIndex, variant, temperature) {
    const rng = createRng(`${review.id}:${passIndex + 1}:${variant}`);
    const clauses = splitClauses(review.text);
    const contrastBoost = variant === "contrast_aware" ? 1.25 : 1.0;
    const rating = review.rating != null ? Number(review.rating) : null;

    const themeScores = new Map();
    for (const clause of clauses) {
      const clauseLower = clause.toLowerCase();
      let clausePol = scoreClauseSentiment(clause, rng, temperature, contrastBoost);
      if (Math.abs(clausePol) < 0.15 && rating !== null) {
        if (rating >= 4.5) clausePol = Math.round((clausePol + 0.25) * 100) / 100;
        else if (rating <= 2.0) clausePol = Math.round((clausePol - 0.25) * 100) / 100;
      }

      for (const spec of THEME_TAXONOMY) {
        let matched = spec.keywords.filter((kw) => {
          if (kw === "$") return clauseLower.includes("$");
          return new RegExp(`\\b${escapeRegex(kw)}\\b`).test(clauseLower);
        });
        if (spec.id === "packaging_and_shipping" && matched.includes("shipping")) {
          if (/\b(?:plus\s+shipping|shipping\s+(?:fee|cost)|return\s+shipping)\b/.test(clauseLower)) {
            matched = matched.filter((k) => k !== "shipping");
          }
        }
        if (spec.id === "product_quality" && matched.includes("broke") && clauseLower.includes("tracking")) {
          matched = matched.filter((k) => k !== "broke");
        }
        if (!matched.length) continue;

        let activation = matched.length * spec.weight;
        if (variant === "boundary_strict" && (spec.id === "packaging_and_shipping" || spec.id === "listing_accuracy")) {
          activation *= 1.15;
        }
        if (variant === "seller_ops_focus" && (spec.id === "customer_support" || spec.id === "pricing_and_value")) {
          activation *= 1.15;
        }
        if (temperature > 0) activation += rng.gauss(0, 0.28 * temperature);
        if (activation < 0.82) continue;

        if (!themeScores.has(spec.id)) {
          themeScores.set(spec.id, { polarities: [], quotes: [] });
        }
        const entry = themeScores.get(spec.id);
        entry.polarities.push(clausePol);
        entry.quotes.push(clause.slice(0, 140));
      }
    }

    if (themeScores.size === 0) {
      let pol = scoreClauseSentiment(review.text, rng, temperature, contrastBoost);
      if (rating !== null && Math.abs(pol) < 0.2) {
        pol = rating >= 4 ? 0.7 : rating <= 2 ? -0.7 : 0.0;
      }
      themeScores.set("product_quality", {
        polarities: [pol],
        quotes: [review.text.trim().slice(0, 140)],
      });
    }

    const classifications = [];
    for (const [themeId, info] of themeScores.entries()) {
      const pols = info.polarities;
      const avgPol = Math.max(-1.0, Math.min(1.0, Math.round((pols.reduce((a, b) => a + b, 0) / pols.length) * 100) / 100));
      const hasPos = pols.some((p) => p >= 0.2);
      const hasNeg = pols.some((p) => p <= -0.2);
      let sentiment = "neutral";
      if (hasPos && hasNeg) sentiment = "mixed";
      else if (avgPol >= 0.18) sentiment = "positive";
      else if (avgPol <= -0.18) sentiment = "negative";

      let bestIdx = 0;
      for (let i = 1; i < info.quotes.length; i++) {
        if (Math.abs(pols[i]) > Math.abs(pols[bestIdx]) ||
           (Math.abs(pols[i]) === Math.abs(pols[bestIdx]) && info.quotes[i].length > info.quotes[bestIdx].length)) {
          bestIdx = i;
        }
      }
      classifications.push({
        theme: themeId,
        sentiment,
        polarity: avgPol,
        evidence_quote: info.quotes[bestIdx],
      });
    }

    const sentSet = new Set(classifications.map((c) => c.sentiment));
    const meanPol = classifications.reduce((s, c) => s + c.polarity, 0) / classifications.length;
    let overall = "neutral";
    if ((sentSet.has("positive") && sentSet.has("negative")) || sentSet.has("mixed")) overall = "mixed";
    else if (meanPol >= 0.18) overall = "positive";
    else if (meanPol <= -0.18) overall = "negative";

    const reasoning = `[${variant}] Analyzed ${clauses.length} clause(s). Detected themes: ${classifications
      .map((c) => `${c.theme}=${c.sentiment}(${c.polarity >= 0 ? "+" : ""}${c.polarity.toFixed(2)})`)
      .join(", ")}.`;

    return {
      pass_index: passIndex + 1,
      review_id: review.id,
      reasoning,
      overall_sentiment: overall,
      theme_classifications: classifications,
      schema_repaired: false,
      prompt_variant: variant,
    };
  }

  function pairwiseJaccard(sets) {
    const n = sets.length;
    if (n <= 1) return 1.0;
    let total = 0;
    let pairs = 0;
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        const union = new Set([...sets[i], ...sets[j]]);
        let inter = 0;
        for (const item of sets[i]) if (sets[j].has(item)) inter++;
        total += union.size ? inter / union.size : 1.0;
        pairs++;
      }
    }
    return pairs ? total / pairs : 1.0;
  }

  function pickConsensusSentiment(votes, meanPol) {
    const entries = Object.entries(votes).filter(([, c]) => c > 0);
    if (!entries.length) return "neutral";
    const maxCount = Math.max(...entries.map(([, c]) => c));
    const tied = entries.filter(([, c]) => c === maxCount).map(([s]) => s);
    if (tied.length === 1) return tied[0];
    if (tied.includes("positive") && tied.includes("negative")) return "mixed";
    const anchor = { positive: 0.7, negative: -0.7, neutral: 0.0, mixed: 0.0 };
    return tied.reduce((best, s) => (Math.abs(anchor[s] - meanPol) < Math.abs(anchor[best] - meanPol) ? s : best), tied[0]);
  }

  function pstdev(nums) {
    if (nums.length <= 1) return 0;
    const mean = nums.reduce((a, b) => a + b, 0) / nums.length;
    const variance = nums.reduce((acc, x) => acc + (x - mean) * (x - mean), 0) / nums.length;
    return Math.sqrt(variance);
  }

  function aggregateReviewPasses(review, passOutputs, themeVoteThreshold = 0.5, disagreementThreshold = 0.65) {
    const numPasses = passOutputs.length;
    const themeEntries = new Map();
    const overallVotes = { positive: 0, negative: 0, neutral: 0, mixed: 0 };
    const themeSets = [];

    for (const p of passOutputs) {
      overallVotes[p.overall_sentiment] = (overallVotes[p.overall_sentiment] || 0) + 1;
      const s = new Set();
      for (const tc of p.theme_classifications) {
        if (!themeEntries.has(tc.theme)) themeEntries.set(tc.theme, []);
        themeEntries.get(tc.theme).push(tc);
        s.add(tc.theme);
      }
      themeSets.push(s);
    }

    const sortedEntries = [...themeEntries.entries()].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
    let retained = [];
    const marginalNotes = [];
    for (const [themeId, items] of sortedEntries) {
      if (items.length / numPasses >= themeVoteThreshold) retained.push(themeId);
      else marginalNotes.push(`Marginal theme '${themeId}' appeared in ${items.length}/${numPasses} passes (below ${themeVoteThreshold.toFixed(2)} vote threshold).`);
    }

    let fallbackTriggered = false;
    if (!retained.length && sortedEntries.length) {
      retained = [sortedEntries[0][0]];
      fallbackTriggered = true;
      marginalNotes.push(`No theme cleared vote threshold ${themeVoteThreshold.toFixed(2)}; retained top-voted '${retained[0]}'.`);
    }

    const consensusThemes = [];
    const sentAgreements = [];
    const splitNotes = [];

    for (const themeId of retained) {
      const items = themeEntries.get(themeId);
      const pols = items.map((i) => i.polarity);
      const meanPol = Math.round((pols.reduce((a, b) => a + b, 0) / pols.length) * 1000) / 1000;
      const stdPol = Math.round(pstdev(pols) * 1000) / 1000;

      const sentVotes = { positive: 0, negative: 0, neutral: 0, mixed: 0 };
      for (const it of items) sentVotes[it.sentiment] = (sentVotes[it.sentiment] || 0) + 1;
      const consensusSent = pickConsensusSentiment(sentVotes, meanPol);
      const sentAgree = Math.round((sentVotes[consensusSent] / items.length) * 1000) / 1000;
      sentAgreements.push(sentAgree);

      const pool = items.filter((i) => i.sentiment === consensusSent).map((i) => i.evidence_quote);
      const quotePool = pool.length ? pool : items.map((i) => i.evidence_quote);
      const qCounts = new Map();
      for (const q of quotePool) qCounts.set(q, (qCounts.get(q) || 0) + 1);
      const repQuote = quotePool.reduce((best, q) => {
        const diff = (qCounts.get(q) || 0) - (qCounts.get(best) || 0);
        if (diff > 0) return q;
        if (diff === 0 && q.length > best.length) return q;
        return best;
      }, quotePool[0]);

      const voteDict = Object.fromEntries(Object.entries(sentVotes).filter(([, v]) => v > 0));
      if (sentAgree < 0.7 || stdPol > 0.3) {
        const summary = Object.entries(voteDict).map(([k, v]) => `${k}:${v}`).join(", ");
        splitNotes.push(`Split sentiment on '${themeId}' (${summary}, polarity std=${stdPol.toFixed(2)}).`);
      }

      consensusThemes.push({
        theme: themeId,
        label: THEME_LABELS[themeId] || themeId,
        consensus_sentiment: consensusSent,
        polarity_mean: meanPol,
        polarity_std: stdPol,
        theme_vote_share: Math.round((items.length / numPasses) * 1000) / 1000,
        sentiment_agreement: sentAgree,
        sentiment_votes: voteDict,
        representative_quote: repQuote,
      });
    }

    const overallMeanPol = consensusThemes.length
      ? consensusThemes.reduce((s, t) => s + t.polarity_mean, 0) / consensusThemes.length
      : 0;
    const consensusOverall = pickConsensusSentiment(overallVotes, overallMeanPol);
    const overallVoteAgree = overallVotes[consensusOverall] / numPasses;
    const themeAgreement = Math.round(pairwiseJaccard(themeSets) * 1000) / 1000;
    const meanSentAgree = sentAgreements.length
      ? sentAgreements.reduce((a, b) => a + b, 0) / sentAgreements.length
      : 1.0;
    const meanPolStd = consensusThemes.length
      ? consensusThemes.reduce((s, t) => s + t.polarity_std, 0) / consensusThemes.length
      : 0.0;
    const penalty = Math.max(0, meanPolStd - 0.15) * 0.35;
    const confidence = Math.max(
      0,
      Math.min(1, Math.round((0.45 * themeAgreement + 0.4 * meanSentAgree + 0.15 * overallVoteAgree - penalty) * 1000) / 1000)
    );
    const needsHumanReview =
      fallbackTriggered ||
      confidence < disagreementThreshold ||
      consensusThemes.some((ct) => ct.sentiment_agreement < 0.6);

    return {
      review,
      overall_sentiment: consensusOverall,
      themes: consensusThemes,
      theme_agreement_score: themeAgreement,
      overall_consistency_confidence: confidence,
      needs_human_review: needsHumanReview,
      disagreement_notes: [...marginalNotes, ...splitNotes],
      pass_outputs: passOutputs,
    };
  }

  function aggregateThemeSummaries(reviewResults) {
    const totalReviews = Math.max(1, reviewResults.length);
    const grouped = new Map();
    const confs = new Map();

    for (const rr of reviewResults) {
      for (const ct of rr.themes) {
        if (!grouped.has(ct.theme)) {
          grouped.set(ct.theme, []);
          confs.set(ct.theme, []);
        }
        grouped.get(ct.theme).push(ct);
        confs.get(ct.theme).push(rr.overall_consistency_confidence);
      }
    }

    const summaries = [];
    for (const [themeId, items] of grouped.entries()) {
      const counts = { positive: 0, negative: 0, neutral: 0, mixed: 0 };
      const posQuotes = [];
      const negQuotes = [];
      const otherQuotes = [];
      for (const item of items) {
        counts[item.consensus_sentiment] = (counts[item.consensus_sentiment] || 0) + 1;
        const q = item.representative_quote;
        if (item.consensus_sentiment === "positive" && !posQuotes.includes(q)) posQuotes.push(q);
        else if (item.consensus_sentiment === "negative" && !negQuotes.includes(q)) negQuotes.push(q);
        else if ((item.consensus_sentiment === "mixed" || item.consensus_sentiment === "neutral") && !otherQuotes.includes(q)) otherQuotes.push(q);
      }
      const mentionCount = items.length;
      const avgPol = Math.round((items.reduce((s, i) => s + i.polarity_mean, 0) / mentionCount) * 1000) / 1000;
      const netScore = Math.round(((counts.positive - counts.negative) / mentionCount) * 1000) / 1000;
      const dominant = Object.entries(counts).sort((a, b) => b[1] - a[1] || (b[0] === "positive" ? 1 : -1))[0][0];
      const themeConfs = confs.get(themeId);
      const avgConf = Math.round((themeConfs.reduce((a, b) => a + b, 0) / themeConfs.length) * 1000) / 1000;

      summaries.push({
        theme: themeId,
        label: THEME_LABELS[themeId] || themeId,
        mention_count: mentionCount,
        mention_share: Math.round((mentionCount / totalReviews) * 1000) / 1000,
        dominant_sentiment: dominant,
        sentiment_counts: counts,
        average_polarity: avgPol,
        net_sentiment_score: netScore,
        avg_consistency_confidence: avgConf,
        positive_quotes: posQuotes.slice(0, 5),
        negative_quotes: negQuotes.slice(0, 5),
        mixed_or_neutral_quotes: otherQuotes.slice(0, 5),
      });
    }
    summaries.sort((a, b) => b.mention_count - a.mention_count || a.average_polarity - b.average_polarity);
    return summaries;
  }

  function synthesizeImprovements(themeSummaries, totalReviews) {
    const ranked = [];
    for (const ts of themeSummaries) {
      const c = ts.sentiment_counts;
      const neg = c.negative || 0;
      const mix = c.mixed || 0;
      const severity = (neg * 2.0 + mix * 0.9) / Math.max(1, totalReviews) + Math.max(0, -ts.average_polarity) * 0.35;
      if (neg > 0 || mix > 0 || ts.average_polarity < 0.25) ranked.push([severity, ts]);
    }
    ranked.sort((a, b) => b[0] - a[0]);

    const improvements = [];
    let idx = 1;
    for (const [severity, ts] of ranked.slice(0, 6)) {
      const playbook = ACTION_PLAYBOOK[ts.theme] || ACTION_PLAYBOOK.product_quality;
      const neg = ts.sentiment_counts.negative || 0;
      const mix = ts.sentiment_counts.mixed || 0;
      const quotes = [...ts.negative_quotes, ...ts.mixed_or_neutral_quotes];
      const quoteSnippet = quotes.length ? ` Example feedback: "${quotes[0]}".` : "";
      let priority = "low";
      if (severity >= 0.75 || neg >= Math.max(3, Math.floor(totalReviews * 0.25))) priority = "critical";
      else if (severity >= 0.45 || neg >= 2) priority = "high";
      else if (severity >= 0.25) priority = "medium";

      improvements.push({
        id: `imp-${idx++}`,
        title: playbook.title,
        target_theme: ts.theme,
        target_theme_label: ts.label,
        priority,
        effort: playbook.effort,
        rationale: `${ts.label} appeared in ${ts.mention_count}/${totalReviews} reviews with ${neg} negative and ${mix} mixed mentions (avg polarity ${ts.average_polarity >= 0 ? "+" : ""}${ts.average_polarity.toFixed(2)}).${quoteSnippet}`,
        concrete_actions: playbook.actions,
        expected_impact: playbook.expected_impact,
        supporting_quotes: quotes.slice(0, 3),
        consensus_support: 1.0,
      });
    }

    if (!improvements.length) {
      improvements.push({
        id: "imp-1",
        title: "Maintain winning strengths and turn happy buyers into repeat advocates",
        target_theme: themeSummaries[0]?.theme || "customer_support",
        target_theme_label: themeSummaries[0]?.label || "Seller Communication & Support",
        priority: "low",
        effort: "quick_win",
        rationale: `Across ${totalReviews} reviews, no theme showed significant negative friction; focus on retaining quality consistency and encouraging repeat purchases.`,
        concrete_actions: [
          "Add a small thank-you card with a repeat-buyer discount code inside orders.",
          "Feature top customer praise quotes directly in product listing gallery slides.",
        ],
        expected_impact: "Sustains high ratings and increases organic word-of-mouth referrals.",
        supporting_quotes: [],
        consensus_support: 1.0,
      });
    }

    const topStrength = themeSummaries.length
      ? themeSummaries.reduce((best, t) => (t.average_polarity > best.average_polarity ? t : best), themeSummaries[0])
      : null;
    const topPain = ranked.length ? ranked[0][1] : null;
    const parts = [`Analyzed ${totalReviews} small-seller reviews using self-consistent theme classification.`];
    if (topStrength) {
      parts.push(`Strongest asset is ${topStrength.label} (avg polarity ${topStrength.average_polarity >= 0 ? "+" : ""}${topStrength.average_polarity.toFixed(2)}).`);
    }
    if (topPain) {
      parts.push(`Top improvement focus is ${topPain.label} (${topPain.sentiment_counts.negative || 0} negative, ${topPain.sentiment_counts.mixed || 0} mixed mentions).`);
    }
    return { executive_summary: parts.join(" "), improvements };
  }

  function parseCsvRows(csvText) {
    const rows = [];
    let row = [];
    let field = "";
    let inQuotes = false;
    for (let i = 0; i < csvText.length; i++) {
      const ch = csvText[i];
      if (inQuotes) {
        if (ch === '"' && csvText[i + 1] === '"') {
          field += '"';
          i++;
        } else if (ch === '"') {
          inQuotes = false;
        } else {
          field += ch;
        }
      } else if (ch === '"') {
        inQuotes = true;
      } else if (ch === ",") {
        row.push(field);
        field = "";
      } else if (ch === "\n" || ch === "\r") {
        if (ch === "\r" && csvText[i + 1] === "\n") i++;
        row.push(field);
        if (row.some((c) => c.trim() !== "")) rows.push(row);
        row = [];
        field = "";
      } else {
        field += ch;
      }
    }
    row.push(field);
    if (row.some((c) => c.trim() !== "")) rows.push(row);
    if (rows.length < 2) return [];

    const headers = rows[0].map((h) => h.trim().toLowerCase());
    const reviews = [];
    for (let r = 1; r < rows.length; r++) {
      const obj = {};
      headers.forEach((h, idx) => {
        obj[h] = (rows[r][idx] ?? "").trim();
      });
      const text = obj.text || obj.review || obj.comment || "";
      if (!text) continue;
      const ratingRaw = obj.rating || obj.stars;
      reviews.push({
        id: obj.id || `rev-${r}`,
        text,
        rating: ratingRaw !== undefined && ratingRaw !== "" ? Number(ratingRaw) : null,
        author: obj.author || null,
        created_at: obj.created_at || null,
        platform: obj.platform || null,
      });
    }
    return reviews;
  }

  function parseReviewsFromText(rawText) {
    const stripped = (rawText || "").trim();
    if (!stripped) return [];
    if (stripped.startsWith("{") || stripped.startsWith("[")) {
      const data = JSON.parse(stripped);
      const arr = Array.isArray(data) ? data : data.reviews || [];
      return arr
        .filter((it) => it && String(it.text || "").trim())
        .map((it, idx) => ({
          id: String(it.id || `rev-${idx + 1}`),
          text: String(it.text),
          rating: it.rating != null ? Number(it.rating) : null,
          author: it.author || null,
          created_at: it.created_at || null,
        }));
    }
    const lines = stripped.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    const firstCols = new Set(lines[0].split(",").map((c) => c.trim().toLowerCase()));
    if (lines.length > 1 && (firstCols.has("text") || firstCols.has("review") || firstCols.has("comment"))) {
      return parseCsvRows(stripped);
    }
    return lines.map((line, idx) => {
      let rating = null;
      let text = line;
      const pipeIdx = line.slice(0, 6).indexOf("|");
      if (pipeIdx !== -1) {
        const prefix = Number(line.slice(0, pipeIdx).trim());
        if (!Number.isNaN(prefix)) {
          rating = prefix;
          text = line.slice(pipeIdx + 1).trim();
        }
      }
      return { id: `rev-${idx + 1}`, text, rating, author: null };
    });
  }

  function runAnalysis({ reviews, seller_context = {}, config = {} }) {
    if (!reviews || !reviews.length) throw new Error("At least one review is required.");
    const numPasses = Math.max(1, Math.min(9, Number(config.num_passes || 5)));
    const temperature = Math.max(0, Math.min(1.5, Number(config.temperature ?? 0.7)));
    const voteThreshold = Math.max(0.1, Math.min(1.0, Number(config.theme_vote_threshold ?? 0.5)));
    const disagreementThreshold = Number(config.disagreement_threshold ?? 0.65);

    const reviewResults = reviews.map((review) => {
      const passOutputs = [];
      for (let i = 0; i < numPasses; i++) {
        const variant = numPasses > 1 ? PROMPT_VARIANTS[i % PROMPT_VARIANTS.length] : "base";
        const temp = numPasses === 1 ? 0.0 : temperature;
        passOutputs.push(classifyReviewPass(review, i, variant, temp));
      }
      return aggregateReviewPasses(review, passOutputs, voteThreshold, disagreementThreshold);
    });

    const themeSummaries = aggregateThemeSummaries(reviewResults);
    const { executive_summary, improvements } = synthesizeImprovements(themeSummaries, reviews.length);

    const n = reviewResults.length;
    const meanThemeAgree = Math.round((reviewResults.reduce((s, r) => s + r.theme_agreement_score, 0) / n) * 1000) / 1000;
    const meanConf = Math.round((reviewResults.reduce((s, r) => s + r.overall_consistency_confidence, 0) / n) * 1000) / 1000;
    const unanimous = reviewResults.filter(
      (r) => r.theme_agreement_score >= 0.999 && r.themes.every((t) => t.sentiment_agreement >= 0.999)
    ).length;
    const flagged = reviewResults.filter((r) => r.needs_human_review).length;

    const rated = reviews.map((r) => r.rating).filter((r) => r != null && !Number.isNaN(Number(r)));
    const avgRating = rated.length ? Math.round((rated.reduce((a, b) => a + Number(b), 0) / rated.length) * 100) / 100 : null;
    const overallDist = { positive: 0, negative: 0, neutral: 0, mixed: 0 };
    for (const rr of reviewResults) overallDist[rr.overall_sentiment] = (overallDist[rr.overall_sentiment] || 0) + 1;

    const report = {
      report_id: Math.random().toString(16).slice(2, 10),
      generated_at: new Date().toISOString(),
      seller_context: {
        shop_name: seller_context.shop_name || "Independent Seller Shop",
        platform: seller_context.platform || "Etsy / Shopify",
        product_name: seller_context.product_name || "Handmade Product",
        category: seller_context.category || "Artisan Goods",
        price_tier: seller_context.price_tier || "mid-range",
      },
      config: {
        provider: "browser-ensemble",
        model: "reviewlens-aspect-ensemble-v1",
        num_passes: numPasses,
        temperature,
        theme_vote_threshold: voteThreshold,
      },
      total_reviews: reviews.length,
      average_rating: avgRating,
      overall_sentiment_distribution: overallDist,
      self_consistency_metrics: {
        num_passes: numPasses,
        temperature,
        mean_theme_agreement: meanThemeAgree,
        mean_overall_confidence: meanConf,
        unanimous_review_count: unanimous,
        flagged_review_count: flagged,
        schema_repairs_triggered: 0,
        total_passes_executed: reviewResults.reduce((s, r) => s + r.pass_outputs.length, 0),
      },
      theme_summaries: themeSummaries,
      suggested_improvements: improvements,
      review_results: reviewResults,
      executive_summary,
    };
    report.markdown_report = renderMarkdownReport(report);
    return report;
  }

  function compareSingleVsSelfConsistent({ reviews, seller_context = {}, num_passes = 5, temperature = 0.7 }) {
    const single = runAnalysis({ reviews, seller_context, config: { num_passes: 1, temperature: 0 } });
    const sc = runAnalysis({ reviews, seller_context, config: { num_passes, temperature } });
    const diffs = [];
    for (let i = 0; i < sc.review_results.length; i++) {
      const sRes = single.review_results[i];
      const cRes = sc.review_results[i];
      const sThemes = Object.fromEntries(sRes.themes.map((t) => [t.theme, t.consensus_sentiment]));
      const cThemes = Object.fromEntries(cRes.themes.map((t) => [t.theme, t.consensus_sentiment]));
      if (JSON.stringify(sThemes) !== JSON.stringify(cThemes) || sRes.overall_sentiment !== cRes.overall_sentiment || cRes.needs_human_review) {
        diffs.push({
          review_id: cRes.review.id,
          text_preview: cRes.review.text.slice(0, 110),
          single_pass_overall: sRes.overall_sentiment,
          sc_overall: cRes.overall_sentiment,
          single_pass_themes: sThemes,
          sc_themes: cThemes,
          consistency_confidence: cRes.overall_consistency_confidence,
          needs_human_review: cRes.needs_human_review,
          disagreement_notes: cRes.disagreement_notes,
        });
      }
    }
    return {
      total_reviews: reviews.length,
      single_pass_count: 1,
      self_consistent_passes: num_passes,
      changed_or_flagged_count: diffs.length,
      mean_consistency_confidence: sc.self_consistency_metrics.mean_overall_confidence,
      flagged_for_human_review: sc.self_consistency_metrics.flagged_review_count,
      differences: diffs,
    };
  }

  function renderMarkdownReport(report) {
    const lines = [
      `# ReviewLens Seller Report — ${report.seller_context.product_name}`,
      "",
      `- **Shop:** ${report.seller_context.shop_name} (${report.seller_context.platform})`,
      `- **Engine:** \`${report.config.provider}\` (\`${report.config.model}\`)`,
      `- **Self-Consistency:** ${report.self_consistency_metrics.num_passes} passes @ T=${report.self_consistency_metrics.temperature}`,
      `- **Reviews Analyzed:** ${report.total_reviews}` + (report.average_rating != null ? ` (Avg Rating: ${report.average_rating}/5)` : ""),
      `- **Mean Consensus Confidence:** ${(report.self_consistency_metrics.mean_overall_confidence * 100).toFixed(1)}% (${report.self_consistency_metrics.flagged_review_count} flagged)`,
      "",
      "## Executive Summary",
      report.executive_summary,
      "",
      "## Theme Breakdown & Sentiment per Theme",
      "",
      "| Theme | Mentions | Dominant Sentiment | Pos / Mix / Neu / Neg | Avg Polarity | Confidence |",
      "|---|---:|---|---|---:|---:|",
    ];
    for (const ts of report.theme_summaries) {
      const c = ts.sentiment_counts;
      const dist = `${c.positive || 0} / ${c.mixed || 0} / ${c.neutral || 0} / ${c.negative || 0}`;
      lines.push(
        `| ${ts.label} (\`${ts.theme}\`) | ${ts.mention_count} (${Math.round(ts.mention_share * 100)}%) | ${ts.dominant_sentiment} | ${dist} | ${ts.average_polarity >= 0 ? "+" : ""}${ts.average_polarity.toFixed(2)} | ${Math.round(ts.avg_consistency_confidence * 100)}% |`
      );
    }
    lines.push("", "## Prioritized Seller Improvements", "");
    for (const imp of report.suggested_improvements) {
      lines.push(`### [${imp.priority.toUpperCase()} · ${imp.effort.replace("_", " ")}] ${imp.title}`);
      lines.push(`- **Target Theme:** ${imp.target_theme_label}`);
      lines.push(`- **Why:** ${imp.rationale}`);
      lines.push("- **Concrete Actions:**");
      for (const act of imp.concrete_actions) lines.push(`  - ${act}`);
      lines.push(`- **Expected Impact:** ${imp.expected_impact}`, "");
    }
    return lines.join("\n");
  }

  function getPromptCatalog() {
    const taxonomyText = THEME_TAXONOMY.map(
      (t, idx) => `${idx + 1}. \`${t.id}\` (${t.label}): ${t.description}\n   - Cues: ${t.inclusion_cues.slice(0, 6).join(", ")}\n   - Boundary rule: ${t.disambiguation_rule}`
    ).join("\n");
    return {
      prompt_version: PROMPT_VERSION,
      taxonomy: THEME_TAXONOMY,
      variants: PROMPT_VARIANTS.map((name) => ({ name, instruction: VARIANT_INSTRUCTIONS[name] })),
      classification_system_prompt:
        `You are ReviewLens (prompt v${PROMPT_VERSION}), an expert e-commerce review classification engine specialized for independent and small-batch sellers.\n\n` +
        `CLOSED THEME TAXONOMY:\n${taxonomyText}\n\n` +
        "STRICT RULES:\n1. Emit each theme at most once per review.\n2. Do not infer themes without textual evidence.\n3. Watch for contrast clauses ('but', 'though') and sarcasm.\n4. Write concise clause reasoning inside `reasoning` BEFORE finalizing labels.\n5. Output ONLY valid JSON conforming strictly to the schema.",
      classification_schema: CLASSIFICATION_SCHEMA,
    };
  }

  return {
    parseCsvRows,
    parseReviewsFromText,
    runAnalysis,
    compareSingleVsSelfConsistent,
    renderMarkdownReport,
    getPromptCatalog,
  };
});
