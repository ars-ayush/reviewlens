"""Self-consistency aggregation across multi-pass structured review classifications."""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from typing import Iterable

from reviewlens.schemas import (
    SENTIMENT_VALUES,
    THEME_LABELS,
    ConsensusReviewResult,
    ConsensusThemeSentiment,
    ImprovementSuggestion,
    ReviewInput,
    SelfConsistencyMetrics,
    SinglePassReviewOutput,
    ThemeClassification,
    ThemeSummary,
)


def _pairwise_jaccard(theme_sets: list[set[str]]) -> float:
    n = len(theme_sets)
    if n <= 1:
        return 1.0
    total = 0.0
    pairs = 0
    for i in range(n):
        for j in range(i + 1, n):
            union = theme_sets[i] | theme_sets[j]
            inter = theme_sets[i] & theme_sets[j]
            total += (len(inter) / len(union)) if union else 1.0
            pairs += 1
    return total / pairs if pairs else 1.0


def _pick_consensus_sentiment(
    votes: Counter[str],
    mean_polarity: float,
) -> str:
    if not votes:
        return "neutral"
    max_count = max(votes.values())
    tied = [s for s, c in votes.items() if c == max_count]
    if len(tied) == 1:
        return tied[0]
    # Tie-breaker: prefer 'mixed' if positive and negative tied, else polarity proximity
    if "positive" in tied and "negative" in tied:
        return "mixed"
    anchor = {"positive": 0.7, "negative": -0.7, "neutral": 0.0, "mixed": 0.0}
    return min(tied, key=lambda s: abs(anchor[s] - mean_polarity))


def aggregate_review_passes(
    review: ReviewInput,
    pass_outputs: list[SinglePassReviewOutput],
    theme_vote_threshold: float = 0.5,
    disagreement_threshold: float = 0.65,
) -> ConsensusReviewResult:
    """Aggregate K independent structured passes for one review into consensus labels + agreement metrics."""
    if not pass_outputs:
        raise ValueError("Cannot aggregate zero pass outputs.")

    num_passes = len(pass_outputs)
    theme_entries: dict[str, list[ThemeClassification]] = defaultdict(list)
    overall_votes: Counter[str] = Counter()
    theme_sets: list[set[str]] = []

    for p in pass_outputs:
        overall_votes[p.overall_sentiment] += 1
        current_set: set[str] = set()
        for tc in p.theme_classifications:
            theme_entries[tc.theme].append(tc)
            current_set.add(tc.theme)
        theme_sets.append(current_set)

    # Select consensus themes meeting threshold
    retained_themes: list[str] = []
    marginal_notes: list[str] = []
    for theme_id, items in sorted(
        theme_entries.items(),
        key=lambda kv: (-len(kv[1]), kv[0]),
    ):
        share = len(items) / num_passes
        if share >= theme_vote_threshold:
            retained_themes.append(theme_id)
        else:
            marginal_notes.append(
                f"Marginal theme '{theme_id}' appeared in {len(items)}/{num_passes} passes "
                f"(below {theme_vote_threshold:.2f} vote threshold)."
            )

    fallback_triggered = False
    if not retained_themes and theme_entries:
        top_theme = max(theme_entries.items(), key=lambda kv: len(kv[1]))[0]
        retained_themes = [top_theme]
        fallback_triggered = True
        marginal_notes.append(
            f"No theme cleared vote threshold {theme_vote_threshold:.2f}; retained top-voted '{top_theme}'."
        )

    consensus_themes: list[ConsensusThemeSentiment] = []
    sentiment_agreements: list[float] = []
    split_notes: list[str] = []

    for theme_id in retained_themes:
        items = theme_entries[theme_id]
        polarities = [tc.polarity for tc in items]
        mean_pol = round(sum(polarities) / len(polarities), 3)
        std_pol = round(statistics.pstdev(polarities), 3) if len(polarities) > 1 else 0.0

        sent_votes: Counter[str] = Counter(tc.sentiment for tc in items)
        consensus_sent = _pick_consensus_sentiment(sent_votes, mean_pol)
        sent_agree = round(sent_votes[consensus_sent] / len(items), 3)
        sentiment_agreements.append(sent_agree)

        # Pick most frequently cited quote among consensus sentiment passes
        matching_quotes = [tc.evidence_quote for tc in items if tc.sentiment == consensus_sent]
        quote_pool = matching_quotes if matching_quotes else [tc.evidence_quote for tc in items]
        quote_counts = Counter(quote_pool)
        rep_quote = max(quote_pool, key=lambda q: (quote_counts[q], len(q)))

        vote_dict = {s: sent_votes.get(s, 0) for s in SENTIMENT_VALUES if sent_votes.get(s, 0) > 0}
        if sent_agree < 0.7 or std_pol > 0.3:
            vote_summary = ", ".join(f"{k}:{v}" for k, v in vote_dict.items())
            split_notes.append(
                f"Split sentiment on '{theme_id}' ({vote_summary}, polarity std={std_pol:.2f})."
            )

        consensus_themes.append(
            ConsensusThemeSentiment(
                theme=theme_id,
                label=THEME_LABELS.get(theme_id, theme_id),
                consensus_sentiment=consensus_sent,
                polarity_mean=mean_pol,
                polarity_std=std_pol,
                theme_vote_share=round(len(items) / num_passes, 3),
                sentiment_agreement=sent_agree,
                sentiment_votes=vote_dict,
                representative_quote=rep_quote,
            )
        )

    # Consensus overall sentiment
    overall_mean_pol = (
        sum(ct.polarity_mean for ct in consensus_themes) / len(consensus_themes)
        if consensus_themes
        else 0.0
    )
    consensus_overall = _pick_consensus_sentiment(overall_votes, overall_mean_pol)
    overall_vote_agree = overall_votes[consensus_overall] / num_passes

    theme_agreement = round(_pairwise_jaccard(theme_sets), 3)
    mean_sent_agree = (
        sum(sentiment_agreements) / len(sentiment_agreements)
        if sentiment_agreements
        else 1.0
    )
    mean_pol_std = (
        sum(ct.polarity_std for ct in consensus_themes) / len(consensus_themes)
        if consensus_themes
        else 0.0
    )
    dispersion_penalty = max(0.0, mean_pol_std - 0.15) * 0.35
    confidence = max(
        0.0,
        min(
            1.0,
            round(
                0.45 * theme_agreement
                + 0.40 * mean_sent_agree
                + 0.15 * overall_vote_agree
                - dispersion_penalty,
                3,
            ),
        ),
    )

    disagreement_notes = marginal_notes + split_notes
    needs_review = (
        fallback_triggered
        or confidence < disagreement_threshold
        or any(ct.sentiment_agreement < 0.6 for ct in consensus_themes)
    )

    return ConsensusReviewResult(
        review=review,
        overall_sentiment=consensus_overall,
        themes=consensus_themes,
        theme_agreement_score=theme_agreement,
        overall_consistency_confidence=confidence,
        needs_human_review=needs_review,
        disagreement_notes=disagreement_notes,
        pass_outputs=pass_outputs,
    )


def aggregate_theme_summaries(
    review_results: list[ConsensusReviewResult],
) -> list[ThemeSummary]:
    """Aggregate consensus per-review theme classifications into corpus-level theme summaries."""
    total_reviews = max(1, len(review_results))
    grouped: dict[str, list[ConsensusThemeSentiment]] = defaultdict(list)
    confidences: dict[str, list[float]] = defaultdict(list)

    for rr in review_results:
        for ct in rr.themes:
            grouped[ct.theme].append(ct)
            confidences[ct.theme].append(rr.overall_consistency_confidence)

    summaries: list[ThemeSummary] = []
    for theme_id, items in grouped.items():
        counts = {s: 0 for s in SENTIMENT_VALUES}
        pos_quotes: list[str] = []
        neg_quotes: list[str] = []
        other_quotes: list[str] = []

        for item in items:
            counts[item.consensus_sentiment] = counts.get(item.consensus_sentiment, 0) + 1
            q = item.representative_quote
            if item.consensus_sentiment == "positive" and q not in pos_quotes:
                pos_quotes.append(q)
            elif item.consensus_sentiment == "negative" and q not in neg_quotes:
                neg_quotes.append(q)
            elif item.consensus_sentiment in ("mixed", "neutral") and q not in other_quotes:
                other_quotes.append(q)

        mention_count = len(items)
        avg_pol = round(sum(i.polarity_mean for i in items) / mention_count, 3)
        net_score = round((counts["positive"] - counts["negative"]) / mention_count, 3)
        dominant = max(counts.items(), key=lambda kv: (kv[1], kv[0] == "positive"))[0]
        avg_conf = round(sum(confidences[theme_id]) / len(confidences[theme_id]), 3)

        summaries.append(
            ThemeSummary(
                theme=theme_id,
                label=THEME_LABELS.get(theme_id, theme_id),
                mention_count=mention_count,
                mention_share=round(mention_count / total_reviews, 3),
                dominant_sentiment=dominant,
                sentiment_counts=counts,
                average_polarity=avg_pol,
                net_sentiment_score=net_score,
                avg_consistency_confidence=avg_conf,
                positive_quotes=pos_quotes[:5],
                negative_quotes=neg_quotes[:5],
                mixed_or_neutral_quotes=other_quotes[:5],
            )
        )

    summaries.sort(key=lambda s: (-s.mention_count, s.average_polarity))
    return summaries


def compute_consistency_metrics(
    review_results: list[ConsensusReviewResult],
    num_passes: int,
    temperature: float,
    repair_count: int,
) -> SelfConsistencyMetrics:
    """Compute corpus-level self-consistency metrics."""
    n = max(1, len(review_results))
    mean_theme_agree = round(sum(r.theme_agreement_score for r in review_results) / n, 3)
    mean_conf = round(sum(r.overall_consistency_confidence for r in review_results) / n, 3)
    unanimous = sum(
        1
        for r in review_results
        if r.theme_agreement_score >= 0.999
        and all(t.sentiment_agreement >= 0.999 for t in r.themes)
    )
    flagged = sum(1 for r in review_results if r.needs_human_review)
    total_passes_executed = sum(len(r.pass_outputs) for r in review_results)

    return SelfConsistencyMetrics(
        num_passes=num_passes,
        temperature=temperature,
        mean_theme_agreement=mean_theme_agree,
        mean_overall_confidence=mean_conf,
        unanimous_review_count=unanimous,
        flagged_review_count=flagged,
        schema_repairs_triggered=repair_count,
        total_passes_executed=total_passes_executed,
    )


def aggregate_improvement_passes(
    synthesis_passes: list[dict],
    theme_summaries: Iterable[ThemeSummary],
) -> tuple[str, list[ImprovementSuggestion]]:
    """Aggregate one or more structured improvement synthesis passes via cross-pass consensus."""
    if not synthesis_passes:
        return "No synthesis available.", []

    summary_by_theme = {ts.theme: ts for ts in theme_summaries}
    priority_rank = {"critical": 4, "high": 3, "medium": 2, "low": 1}

    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for sp in synthesis_passes:
        for imp in sp.get("improvements", []):
            key = (imp["target_theme"], imp["title"].strip().lower())
            grouped[key].append(imp)

    # Also merge same-theme suggestions if titles differ slightly across stochastic passes
    merged_by_theme: dict[str, list[dict]] = defaultdict(list)
    for (theme, _), items in grouped.items():
        merged_by_theme[theme].extend(items)

    num_synth = len(synthesis_passes)
    suggestions: list[ImprovementSuggestion] = []
    idx = 1
    for theme_id, items in merged_by_theme.items():
        # Pick highest-frequency or highest-priority representative
        rep = max(
            items,
            key=lambda x: (priority_rank.get(x["priority"], 0), len(x.get("concrete_actions", []))),
        )
        # Deduplicate actions across passes while keeping order
        seen_actions: set[str] = set()
        actions: list[str] = []
        for it in items:
            for act in it.get("concrete_actions", []):
                norm = act.strip()
                if norm.lower() not in seen_actions:
                    seen_actions.add(norm.lower())
                    actions.append(norm)
        actions = actions[:4]

        ts = summary_by_theme.get(theme_id)
        quotes = (ts.negative_quotes[:2] + ts.mixed_or_neutral_quotes[:1]) if ts else []
        support = round(min(1.0, len(items) / num_synth), 2)

        suggestions.append(
            ImprovementSuggestion(
                id=f"imp-{idx}",
                title=rep["title"],
                target_theme=theme_id,
                target_theme_label=THEME_LABELS.get(theme_id, theme_id),
                priority=rep["priority"],
                effort=rep["effort"],
                rationale=rep["rationale"],
                concrete_actions=actions,
                expected_impact=rep["expected_impact"],
                supporting_quotes=quotes,
                consensus_support=support,
            )
        )
        idx += 1

    suggestions.sort(
        key=lambda s: (-priority_rank.get(s.priority, 0), -s.consensus_support, s.target_theme)
    )
    exec_summary = synthesis_passes[0].get("executive_summary", "")
    return exec_summary, suggestions
