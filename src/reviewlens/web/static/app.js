const state = {
  datasets: [],
  loadedDataset: null,
  report: null,
  selectedTheme: null,
  themeSort: "mentions",
  quoteFilter: "all",
  quoteSearch: "",
  effortFilter: "all",
  compareResult: null,
  focusedReviewId: null,
};

const PROVIDER_HINTS = {
  offline: "Runs locally with zero external API keys.",
  gemini: "Uses Google Gemini native responseSchema (requires GEMINI_API_KEY).",
  openai: "Uses OpenAI strict json_schema mode (requires OPENAI_API_KEY).",
  ollama: "Connects to local Ollama at http://localhost:11434/v1.",
};

const els = {
  datasetSelect: document.getElementById("dataset-select"),
  studioDrawer: document.getElementById("studio-drawer"),
  btnToggleStudio: document.getElementById("btn-toggle-studio"),
  btnCloseDrawer: document.getElementById("btn-close-drawer"),
  ctxShop: document.getElementById("ctx-shop"),
  ctxPlatform: document.getElementById("ctx-platform"),
  ctxProduct: document.getElementById("ctx-product"),
  reviewsInput: document.getElementById("reviews-input"),
  fileUpload: document.getElementById("file-upload"),
  reviewCountHint: document.getElementById("review-count-hint"),
  cfgProvider: document.getElementById("cfg-provider"),
  providerHint: document.getElementById("provider-hint"),
  cfgModel: document.getElementById("cfg-model"),
  cfgPasses: document.getElementById("cfg-passes"),
  cfgTemp: document.getElementById("cfg-temp"),
  cfgThresh: document.getElementById("cfg-thresh"),
  passesVal: document.getElementById("passes-val"),
  tempVal: document.getElementById("temp-val"),
  threshVal: document.getElementById("thresh-val"),
  btnRun: document.getElementById("btn-run"),
  btnRunDrawer: document.getElementById("btn-run-drawer"),
  btnCompare: document.getElementById("btn-compare"),
  btnCompareInline: document.getElementById("btn-compare-inline"),
  btnDismissCompare: document.getElementById("btn-dismiss-compare"),
  btnExportJson: document.getElementById("btn-export-json"),
  btnExportMd: document.getElementById("btn-export-md"),
  statusIndicator: document.getElementById("status-indicator"),
  errorBox: document.getElementById("error-box"),
  heroMeta: document.getElementById("hero-meta"),
  heroTitle: document.getElementById("hero-title"),
  kpiReviews: document.getElementById("kpi-reviews"),
  kpiRating: document.getElementById("kpi-rating"),
  kpiConfidence: document.getElementById("kpi-confidence"),
  kpiFlagged: document.getElementById("kpi-flagged"),
  execSummary: document.getElementById("exec-summary"),
  overallTotalLabel: document.getElementById("overall-total-label"),
  overallPills: document.getElementById("overall-pills"),
  overallBar: document.getElementById("overall-bar"),
  tabImpCount: document.getElementById("tab-imp-count"),
  tabRevCount: document.getElementById("tab-rev-count"),
  themeSort: document.getElementById("theme-sort"),
  themesTable: document.getElementById("themes-table"),
  selectedThemeTitle: document.getElementById("selected-theme-title"),
  selectedThemeSubtitle: document.getElementById("selected-theme-subtitle"),
  selectedThemeStats: document.getElementById("selected-theme-stats"),
  quoteControls: document.getElementById("quote-controls"),
  quoteSentimentChips: document.getElementById("quote-sentiment-chips"),
  quoteSearch: document.getElementById("quote-search"),
  selectedThemeQuotes: document.getElementById("selected-theme-quotes"),
  effortFilterChips: document.getElementById("effort-filter-chips"),
  actionProgressText: document.getElementById("action-progress-text"),
  actionProgressFill: document.getElementById("action-progress-fill"),
  improvementsList: document.getElementById("improvements-list"),
  comparePanel: document.getElementById("compare-panel"),
  compareSummary: document.getElementById("compare-summary"),
  compareDiffs: document.getElementById("compare-diffs"),
  reviewSearch: document.getElementById("review-search"),
  reviewThemeFilter: document.getElementById("review-theme-filter"),
  reviewFilter: document.getElementById("review-filter"),
  reviewsInspector: document.getElementById("reviews-inspector"),
  scSubtitle: document.getElementById("sc-subtitle"),
  promptsModal: document.getElementById("prompts-modal"),
  modalBackdrop: document.getElementById("modal-backdrop"),
  btnOpenPrompts: document.getElementById("btn-open-prompts"),
  btnClosePrompts: document.getElementById("btn-close-prompts"),
  promptVersionBadge: document.getElementById("prompt-version-badge"),
  promptSystemBox: document.getElementById("prompt-system-box"),
  promptVariantsList: document.getElementById("prompt-variants-list"),
  schemaJsonBox: document.getElementById("schema-json-box"),
};

function setStatus(text, tone = "") {
  els.statusIndicator.textContent = text;
  els.statusIndicator.className = `status-text ${tone}`.trim();
}

function showError(msg) {
  if (!msg) {
    els.errorBox.classList.add("hidden");
    els.errorBox.textContent = "";
    return;
  }
  els.errorBox.textContent = msg;
  els.errorBox.classList.remove("hidden");
  els.studioDrawer.classList.remove("hidden");
}

function countNonEmptyLines(text) {
  const trimmed = text.trim();
  if (!trimmed) return 0;
  if (trimmed.startsWith("{") || trimmed.startsWith("[")) {
    try {
      const parsed = JSON.parse(trimmed);
      const arr = Array.isArray(parsed) ? parsed : parsed.reviews || [];
      return arr.length;
    } catch {
      return 0;
    }
  }
  const lines = trimmed.split(/\r?\n/).filter((l) => l.trim().length > 0);
  if (lines.length > 1 && /(?:^|,)(?:text|review|comment)(?:,|$)/i.test(lines[0])) {
    return lines.length - 1;
  }
  return lines.length;
}

function updateLineCount() {
  const n = countNonEmptyLines(els.reviewsInput.value);
  els.reviewCountHint.textContent = `(${n} review${n === 1 ? "" : "s"})`;
}

function buildPayload() {
  const currentText = els.reviewsInput.value;
  const useLoadedReviews =
    state.loadedDataset && currentText === state.loadedDataset.textSnapshot;

  return {
    ...(useLoadedReviews
      ? { reviews: state.loadedDataset.reviews }
      : { raw_text: currentText }),
    seller_context: {
      shop_name: els.ctxShop.value.trim(),
      platform: els.ctxPlatform.value.trim(),
      product_name: els.ctxProduct.value.trim(),
    },
    config: {
      provider: els.cfgProvider.value,
      model: els.cfgModel.value.trim() || null,
      num_passes: Number(els.cfgPasses.value),
      temperature: Number(els.cfgTemp.value),
      theme_vote_threshold: Number(els.cfgThresh.value),
    },
  };
}

async function loadDataset(datasetId) {
  const resp = await fetch(`/api/datasets/${encodeURIComponent(datasetId)}`);
  if (!resp.ok) throw new Error("Failed to load dataset.");
  const data = await resp.json();
  els.ctxShop.value = data.seller_context.shop_name || "";
  els.ctxPlatform.value = data.seller_context.platform || "";
  els.ctxProduct.value = data.seller_context.product_name || "";
  const snapshot = data.reviews
    .map((r) => (r.rating != null ? `${r.rating}| ${r.text}` : r.text))
    .join("\n");
  els.reviewsInput.value = snapshot;
  state.loadedDataset = {
    id: datasetId,
    textSnapshot: snapshot,
    reviews: data.reviews,
  };
  updateLineCount();
}

async function runAnalysis() {
  showError("");
  setStatus("Analyzing...", "busy");
  els.btnRun.disabled = true;
  els.btnRunDrawer.disabled = true;
  try {
    const resp = await fetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildPayload()),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.error || "Analysis failed.");
    state.report = data;
    state.selectedTheme = data.theme_summaries[0]?.theme || null;
    state.quoteFilter = "all";
    state.quoteSearch = "";
    els.quoteSearch.value = "";
    state.focusedReviewId = null;
    renderReport();
    els.btnExportJson.disabled = false;
    els.btnExportMd.disabled = false;
    setStatus(`${data.self_consistency_metrics.num_passes} passes · ${data.config.provider}`);
  } catch (err) {
    showError(err.message);
    setStatus("Failed", "err");
  } finally {
    els.btnRun.disabled = false;
    els.btnRunDrawer.disabled = false;
  }
}

async function runComparison() {
  showError("");
  setStatus("Comparing passes...", "busy");
  els.btnCompare.disabled = true;
  els.btnCompareInline.disabled = true;
  try {
    const resp = await fetch("/api/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildPayload()),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.error || "Comparison failed.");
    state.compareResult = data;
    renderComparison();
    switchTab("consistency");
    setStatus("Comparison ready");
  } catch (err) {
    showError(err.message);
    setStatus("Failed", "err");
  } finally {
    els.btnCompare.disabled = false;
    els.btnCompareInline.disabled = false;
  }
}

function switchTab(tabName) {
  document.querySelectorAll(".tab").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-pane").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tabName}`);
  });
}

function polarityClass(pol) {
  if (pol >= 0.18) return "pol-pos";
  if (pol <= -0.18) return "pol-neg";
  return "pol-neu";
}

function renderOverallStrip() {
  const r = state.report;
  if (!r) return;
  const dist = r.overall_sentiment_distribution || {};
  const total = Math.max(1, r.total_reviews);

  els.overallTotalLabel.textContent = `${r.total_reviews} of ${r.total_reviews}`;
  els.overallPills.innerHTML = "";
  els.overallBar.innerHTML = "";

  const segments = [
    ["positive", "Positive", "var(--pos-bar)", "positive"],
    ["mixed", "Mixed", "var(--mix-bar)", "mixed"],
    ["neutral", "Neutral", "var(--neu-bar)", "neutral"],
    ["negative", "Negative", "var(--neg-bar)", "negative"],
  ];

  for (const [key, label, color, dotCls] of segments) {
    const count = dist[key] || 0;
    const pill = document.createElement("button");
    pill.type = "button";
    pill.className = "overall-pill";
    const dot = document.createElement("i");
    dot.className = `tag-dot ${dotCls}`;
    const txt = document.createElement("span");
    txt.textContent = `${count} ${label}`;
    pill.append(dot, txt);
    pill.addEventListener("click", () => {
      els.reviewFilter.value = key;
      els.reviewThemeFilter.value = "all";
      renderReviewsInspector();
      switchTab("consistency");
    });
    els.overallPills.appendChild(pill);

    if (count > 0) {
      const seg = document.createElement("div");
      seg.className = "overall-seg";
      seg.style.width = `${(count / total) * 100}%`;
      seg.style.background = color;
      seg.title = `${count} ${label} review(s) — click to inspect`;
      seg.addEventListener("click", () => {
        els.reviewFilter.value = key;
        els.reviewThemeFilter.value = "all";
        renderReviewsInspector();
        switchTab("consistency");
      });
      els.overallBar.appendChild(seg);
    }
  }
}

function populateThemeFilterDropdown() {
  const r = state.report;
  if (!r) return;
  const current = els.reviewThemeFilter.value;
  els.reviewThemeFilter.innerHTML = '<option value="all">All themes</option>';
  for (const ts of r.theme_summaries) {
    const opt = document.createElement("option");
    opt.value = ts.theme;
    opt.textContent = `${ts.label} (${ts.mention_count})`;
    els.reviewThemeFilter.appendChild(opt);
  }
  els.reviewThemeFilter.value = [...els.reviewThemeFilter.options].some((o) => o.value === current)
    ? current
    : "all";
}

function renderReport() {
  const r = state.report;
  if (!r) return;
  const sc = r.self_consistency_metrics;

  els.heroMeta.textContent = `${r.seller_context.shop_name} · ${r.seller_context.platform}`;
  els.heroTitle.textContent = r.seller_context.product_name;
  els.kpiReviews.textContent = String(r.total_reviews);
  els.kpiRating.textContent = r.average_rating != null ? `${r.average_rating.toFixed(1)} ★` : "—";
  els.kpiConfidence.textContent = `${Math.round(sc.mean_overall_confidence * 100)}%`;
  els.kpiFlagged.textContent = String(sc.flagged_review_count);
  els.execSummary.textContent = r.executive_summary;

  els.tabImpCount.textContent = `${r.suggested_improvements.length}`;
  els.tabRevCount.textContent = `${r.total_reviews}`;
  els.scSubtitle.textContent =
    `${sc.num_passes} independent passes at T=${sc.temperature} · ${sc.unanimous_review_count}/${r.total_reviews} unanimous · ${sc.schema_repairs_triggered} schema repairs`;

  renderOverallStrip();
  populateThemeFilterDropdown();
  renderThemesTable();
  renderThemeQuotes();
  renderImprovements();
  renderReviewsInspector();
}

function getSortedThemes() {
  const r = state.report;
  if (!r) return [];
  const list = [...r.theme_summaries];
  if (state.themeSort === "negative") {
    list.sort((a, b) => (b.sentiment_counts.negative || 0) - (a.sentiment_counts.negative || 0) || a.average_polarity - b.average_polarity);
  } else if (state.themeSort === "positive") {
    list.sort((a, b) => b.average_polarity - a.average_polarity);
  } else if (state.themeSort === "disagreement") {
    list.sort((a, b) => a.avg_consistency_confidence - b.avg_consistency_confidence);
  } else {
    list.sort((a, b) => b.mention_count - a.mention_count || a.average_polarity - b.average_polarity);
  }
  return list;
}

function renderThemesTable() {
  const r = state.report;
  els.themesTable.innerHTML = "";
  if (!r || !r.theme_summaries.length) return;

  for (const ts of getSortedThemes()) {
    const row = document.createElement("div");
    row.className = `theme-row${state.selectedTheme === ts.theme ? " selected" : ""}`;
    row.addEventListener("click", () => {
      state.selectedTheme = ts.theme;
      state.quoteFilter = "all";
      renderThemesTable();
      renderThemeQuotes();
    });

    const head = document.createElement("div");
    head.className = "theme-row-head";

    const title = document.createElement("span");
    title.className = "theme-title";
    title.textContent = ts.label;

    const nums = document.createElement("div");
    nums.className = "theme-numbers";

    const mentions = document.createElement("span");
    mentions.textContent = `${ts.mention_count}/${r.total_reviews} reviews`;

    const conf = document.createElement("span");
    conf.textContent = `${Math.round(ts.avg_consistency_confidence * 100)}% agree`;

    const pol = document.createElement("span");
    pol.className = `pol-badge ${polarityClass(ts.average_polarity)}`;
    pol.textContent = `${ts.average_polarity >= 0 ? "+" : ""}${ts.average_polarity.toFixed(2)}`;

    nums.append(mentions, conf, pol);
    head.append(title, nums);

    const bar = document.createElement("div");
    bar.className = "sentiment-bar";
    const total = Math.max(1, ts.mention_count);
    for (const [key, cls] of [
      ["positive", "seg-pos"],
      ["mixed", "seg-mix"],
      ["neutral", "seg-neu"],
      ["negative", "seg-neg"],
    ]) {
      const count = ts.sentiment_counts[key] || 0;
      if (!count) continue;
      const seg = document.createElement("div");
      seg.className = cls;
      seg.style.width = `${(count / total) * 100}%`;
      seg.title = `${key}: ${count}`;
      bar.appendChild(seg);
    }

    row.append(head, bar);
    els.themesTable.appendChild(row);
  }
}

function appendHighlightedText(container, fullText, quote) {
  if (!quote) {
    container.textContent = fullText;
    return;
  }
  const idx = fullText.toLowerCase().indexOf(quote.toLowerCase());
  if (idx === -1) {
    container.textContent = fullText;
    return;
  }
  const before = fullText.slice(0, idx);
  const match = fullText.slice(idx, idx + quote.length);
  const after = fullText.slice(idx + quote.length);
  if (before) container.appendChild(document.createTextNode(before));
  const mark = document.createElement("mark");
  mark.className = "quote-highlight";
  mark.textContent = match;
  container.appendChild(mark);
  if (after) container.appendChild(document.createTextNode(after));
}

function renderThemeQuotes() {
  const r = state.report;
  els.selectedThemeQuotes.innerHTML = "";
  if (!r || !state.selectedTheme) {
    els.selectedThemeTitle.textContent = "Customer voices";
    els.selectedThemeSubtitle.textContent = "Select a theme to read supporting reviews.";
    els.selectedThemeStats.classList.add("hidden");
    els.quoteControls.classList.add("hidden");
    return;
  }

  const ts = r.theme_summaries.find((t) => t.theme === state.selectedTheme);
  if (!ts) return;

  // Gather ALL reviews mentioning this theme (never truncated)
  const matching = [];
  for (const rr of r.review_results) {
    const match = rr.themes.find((t) => t.theme === state.selectedTheme);
    if (match) {
      matching.push({ rr, themeInfo: match });
    }
  }

  const unmentioned = r.total_reviews - matching.length;
  els.selectedThemeTitle.textContent = ts.label;
  els.selectedThemeSubtitle.textContent =
    `Mentioned in ${matching.length} of ${r.total_reviews} reviews` +
    (unmentioned > 0 ? ` · ${unmentioned} didn't mention` : " · Mentioned in every review");

  const c = ts.sentiment_counts;
  els.selectedThemeStats.textContent =
    `${c.positive || 0} positive + ${c.mixed || 0} mixed + ${c.neutral || 0} neutral + ${c.negative || 0} negative = ${matching.length} mentions`;
  els.selectedThemeStats.classList.remove("hidden");

  // Sentiment chips inside the scrollable panel
  els.quoteControls.classList.remove("hidden");
  els.quoteSentimentChips.innerHTML = "";
  const chipSpecs = [
    ["all", `All (${matching.length})`],
    ["positive", `Pos (${c.positive || 0})`],
    ["negative", `Neg (${c.negative || 0})`],
    ["mixed", `Mix (${c.mixed || 0})`],
    ["neutral", `Neu (${c.neutral || 0})`],
  ];
  for (const [val, label] of chipSpecs) {
    if (val !== "all" && (c[val] || 0) === 0) continue;
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = `chip${state.quoteFilter === val ? " active" : ""}`;
    chip.textContent = label;
    chip.addEventListener("click", () => {
      state.quoteFilter = val;
      renderThemeQuotes();
    });
    els.quoteSentimentChips.appendChild(chip);
  }

  const query = state.quoteSearch.trim().toLowerCase();
  const order = { negative: 0, mixed: 1, neutral: 2, positive: 3 };
  const filtered = matching
    .filter(({ rr, themeInfo }) => {
      if (state.quoteFilter !== "all" && themeInfo.consensus_sentiment !== state.quoteFilter) return false;
      if (query) {
        const hay = `${rr.review.text} ${rr.review.author || ""} ${rr.review.id}`.toLowerCase();
        if (!hay.includes(query)) return false;
      }
      return true;
    })
    .sort((a, b) => order[a.themeInfo.consensus_sentiment] - order[b.themeInfo.consensus_sentiment]);

  if (!filtered.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "No matching comments for this filter.";
    els.selectedThemeQuotes.appendChild(empty);
    return;
  }

  for (const { rr, themeInfo } of filtered) {
    const card = document.createElement("article");
    card.className = `quote-card ${themeInfo.consensus_sentiment}`;

    const head = document.createElement("div");
    head.className = "quote-card-head";

    const author = document.createElement("span");
    author.className = "quote-author";
    const stars = rr.review.rating != null ? ` · ${"★".repeat(Math.round(rr.review.rating))}` : "";
    author.textContent = `${rr.review.author || rr.review.id}${stars}`;

    const meta = document.createElement("div");
    meta.className = "quote-meta";
    const tone = document.createElement("span");
    tone.className = `tone-label ${themeInfo.consensus_sentiment}`;
    tone.textContent = themeInfo.consensus_sentiment;
    const pol = document.createElement("span");
    pol.className = "muted";
    pol.textContent = `${themeInfo.polarity_mean >= 0 ? "+" : ""}${themeInfo.polarity_mean.toFixed(2)}`;
    meta.append(tone, pol);

    head.append(author, meta);

    const body = document.createElement("p");
    body.className = "quote-body";
    appendHighlightedText(body, rr.review.text, themeInfo.representative_quote);

    const foot = document.createElement("div");
    foot.className = "quote-foot";
    const voteSpan = document.createElement("span");
    voteSpan.textContent = `${Math.round(themeInfo.theme_vote_share * 100)}% pass vote · ${Math.round(themeInfo.sentiment_agreement * 100)}% sentiment agree`;

    const jump = document.createElement("button");
    jump.type = "button";
    jump.className = "jump-link";
    jump.textContent = `Inspect ${rr.pass_outputs.length} passes →`;
    jump.addEventListener("click", () => {
      state.focusedReviewId = rr.review.id;
      els.reviewFilter.value = "all";
      els.reviewThemeFilter.value = "all";
      els.reviewSearch.value = "";
      renderReviewsInspector();
      switchTab("consistency");
      const target = document.getElementById(`rev-card-${rr.review.id}`);
      if (target) {
        target.scrollIntoView({ behavior: "smooth", block: "center" });
        const det = target.querySelector("details");
        if (det) det.open = true;
      }
    });

    foot.append(voteSpan, jump);
    card.append(head, body, foot);
    els.selectedThemeQuotes.appendChild(card);
  }
}

function getActionStorageKey() {
  const name = state.report?.seller_context?.product_name || "default";
  return `reviewlens_actions_${name}`;
}

function loadCheckedActions() {
  try {
    return JSON.parse(localStorage.getItem(getActionStorageKey()) || "{}");
  } catch {
    return {};
  }
}

function saveCheckedAction(key, checked) {
  const map = loadCheckedActions();
  map[key] = checked;
  localStorage.setItem(getActionStorageKey(), JSON.stringify(map));
}

function updateActionProgress() {
  const r = state.report;
  if (!r) return;
  const checkedMap = loadCheckedActions();
  let total = 0;
  let done = 0;
  for (const imp of r.suggested_improvements) {
    imp.concrete_actions.forEach((_, idx) => {
      total += 1;
      if (checkedMap[`${imp.id}:${idx}`]) done += 1;
    });
  }
  els.actionProgressText.textContent = `${done} of ${total} steps completed`;
  els.actionProgressFill.style.width = total > 0 ? `${Math.round((done / total) * 100)}%` : "0%";
}

function renderImprovements() {
  const r = state.report;
  els.improvementsList.innerHTML = "";
  if (!r) return;

  const checkedMap = loadCheckedActions();
  const visible = r.suggested_improvements.filter(
    (imp) => state.effortFilter === "all" || imp.effort === state.effortFilter
  );

  updateActionProgress();

  if (!visible.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "No improvements match this effort filter.";
    els.improvementsList.appendChild(empty);
    return;
  }

  for (const imp of visible) {
    const card = document.createElement("article");
    card.className = "action-card";

    const meta = document.createElement("div");
    meta.className = "action-meta";

    const prio = document.createElement("span");
    prio.className = `prio-dot prio-${imp.priority}`;
    prio.textContent = imp.priority.charAt(0).toUpperCase() + imp.priority.slice(1);

    const rest = document.createElement("span");
    rest.className = "muted";
    rest.textContent = `· ${imp.effort.replace("_", " ")} · ${imp.target_theme_label}`;

    meta.append(prio, rest);

    const title = document.createElement("h3");
    title.textContent = imp.title;

    const rationale = document.createElement("p");
    rationale.className = "action-rationale";
    rationale.textContent = imp.rationale;

    const checklist = document.createElement("div");
    checklist.className = "action-checklist";
    imp.concrete_actions.forEach((act, idx) => {
      const storageKey = `${imp.id}:${idx}`;
      const isChecked = Boolean(checkedMap[storageKey]);
      const label = document.createElement("label");
      label.className = `action-check-item${isChecked ? " checked" : ""}`;
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = isChecked;
      cb.addEventListener("change", () => {
        saveCheckedAction(storageKey, cb.checked);
        label.classList.toggle("checked", cb.checked);
        updateActionProgress();
      });
      const text = document.createElement("span");
      text.textContent = act;
      label.append(cb, text);
      checklist.appendChild(label);
    });

    card.append(meta, title, rationale, checklist);

    if (imp.supporting_quotes && imp.supporting_quotes.length) {
      const quotesWrap = document.createElement("div");
      quotesWrap.className = "action-quotes";
      for (const q of imp.supporting_quotes.slice(0, 2)) {
        const pill = document.createElement("span");
        pill.className = "action-quote-pill";
        pill.textContent = `"${q}"`;
        quotesWrap.appendChild(pill);
      }
      card.appendChild(quotesWrap);
    }

    const impact = document.createElement("p");
    impact.className = "action-impact";
    impact.textContent = `Expected outcome: ${imp.expected_impact}`;
    card.appendChild(impact);

    els.improvementsList.appendChild(card);
  }
}

function renderComparison() {
  const cmp = state.compareResult;
  if (!cmp) {
    els.comparePanel.classList.add("hidden");
    return;
  }
  els.comparePanel.classList.remove("hidden");
  els.compareSummary.textContent =
    `${cmp.changed_or_flagged_count} of ${cmp.total_reviews} reviews differed or raised disagreement flags when scaling from 1 pass to ${cmp.self_consistent_passes} passes.`;
  els.compareDiffs.innerHTML = "";

  if (!cmp.differences.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "All reviews had identical consensus between 1 pass and multi-pass voting.";
    els.compareDiffs.appendChild(p);
    return;
  }

  for (const d of cmp.differences) {
    const row = document.createElement("div");
    row.className = "compare-row";

    const head = document.createElement("strong");
    head.textContent = `${d.review_id} (${Math.round(d.consistency_confidence * 100)}% agreement)`;

    const txt = document.createElement("p");
    txt.className = "muted";
    txt.style.margin = "4px 0";
    txt.textContent = d.text_preview;

    const diff = document.createElement("div");
    diff.className = "mono";
    diff.style.fontSize = "11.5px";
    diff.textContent = `N=1 ${JSON.stringify(d.single_pass_themes)} → N=${cmp.self_consistent_passes} ${JSON.stringify(d.sc_themes)}`;

    row.append(head, txt, diff);
    els.compareDiffs.appendChild(row);
  }
}

function renderReviewsInspector() {
  const r = state.report;
  els.reviewsInspector.innerHTML = "";
  if (!r) return;

  const filter = els.reviewFilter.value;
  const themeFilter = els.reviewThemeFilter.value;
  const query = els.reviewSearch.value.trim().toLowerCase();

  const items = r.review_results.filter((rr) => {
    if (filter === "flagged" && !rr.needs_human_review) return false;
    if (["positive", "mixed", "neutral", "negative"].includes(filter) && rr.overall_sentiment !== filter) return false;
    if (themeFilter !== "all" && !rr.themes.some((t) => t.theme === themeFilter)) return false;
    if (query) {
      const hay = `${rr.review.text} ${rr.review.author || ""} ${rr.review.id}`.toLowerCase();
      if (!hay.includes(query)) return false;
    }
    return true;
  });

  if (!items.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "No reviews match this filter.";
    els.reviewsInspector.appendChild(p);
    return;
  }

  for (const rr of items) {
    const item = document.createElement("article");
    item.id = `rev-card-${rr.review.id}`;
    item.className = `review-item${state.focusedReviewId === rr.review.id ? " focused" : ""}`;

    const head = document.createElement("div");
    head.className = "review-head";

    const left = document.createElement("div");
    const idEl = document.createElement("span");
    idEl.className = "review-id";
    idEl.textContent = rr.review.author ? `${rr.review.author} (${rr.review.id})` : rr.review.id;
    left.appendChild(idEl);

    if (rr.review.rating != null) {
      const stars = document.createElement("span");
      stars.className = "review-stars";
      const filled = Math.round(rr.review.rating);
      stars.textContent = "★".repeat(filled) + "☆".repeat(Math.max(0, 5 - filled));
      left.appendChild(stars);
    }

    const right = document.createElement("div");
    right.className = "review-meta-right";
    if (rr.needs_human_review) {
      const flag = document.createElement("span");
      flag.className = "flag-tag";
      flag.textContent = "Needs review";
      right.appendChild(flag);
    }
    const conf = document.createElement("span");
    conf.textContent = `${rr.overall_sentiment} · ${Math.round(rr.overall_consistency_confidence * 100)}% consensus`;
    right.appendChild(conf);

    head.append(left, right);

    const copy = document.createElement("p");
    copy.className = "review-copy";
    copy.textContent = rr.review.text;

    const tags = document.createElement("div");
    tags.className = "theme-tags";
    const totalPasses = Math.max(1, rr.pass_outputs.length);
    for (const t of rr.themes) {
      const tag = document.createElement("span");
      tag.className = "theme-tag";
      const dot = document.createElement("i");
      dot.className = `tag-dot ${t.consensus_sentiment}`;
      const label = document.createElement("span");
      label.textContent = `${t.label}: ${t.consensus_sentiment}`;

      const yesVotes = Math.round(t.theme_vote_share * totalPasses);
      const dots = document.createElement("span");
      dots.className = "vote-dots";
      dots.title = `${yesVotes}/${totalPasses} passes detected this theme`;
      dots.textContent = "●".repeat(yesVotes) + "○".repeat(Math.max(0, totalPasses - yesVotes));

      tag.append(dot, label, dots);
      tags.appendChild(tag);
    }

    item.append(head, copy, tags);

    if (rr.disagreement_notes && rr.disagreement_notes.length) {
      const note = document.createElement("p");
      note.className = "disagreement-line";
      note.textContent = rr.disagreement_notes.join(" ");
      item.appendChild(note);
    }

    const details = document.createElement("details");
    details.className = "passes-toggle";
    const summary = document.createElement("summary");
    summary.textContent = `Inspect ${rr.pass_outputs.length} reasoning passes`;
    details.appendChild(summary);

    const tbl = document.createElement("table");
    tbl.className = "pass-table";
    const thead = document.createElement("thead");
    thead.innerHTML = "<tr><th>Pass</th><th>Prompt</th><th>Themes</th><th>Reasoning</th></tr>";
    tbl.appendChild(thead);

    const tbody = document.createElement("tbody");
    for (const po of rr.pass_outputs) {
      const tr = document.createElement("tr");
      const c1 = document.createElement("td");
      c1.textContent = `#${po.pass_index}`;
      const c2 = document.createElement("td");
      c2.textContent = po.prompt_variant;
      const c3 = document.createElement("td");
      c3.textContent = po.theme_classifications
        .map((tc) => `${tc.theme} (${tc.sentiment}, ${tc.polarity >= 0 ? "+" : ""}${tc.polarity.toFixed(2)})`)
        .join("; ");
      const c4 = document.createElement("td");
      c4.textContent = po.reasoning;
      tr.append(c1, c2, c3, c4);
      tbody.appendChild(tr);
    }
    tbl.appendChild(tbody);
    details.appendChild(tbl);
    item.appendChild(details);

    els.reviewsInspector.appendChild(item);
  }
}

function downloadText(filename, content, mime) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

async function init() {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  els.btnToggleStudio.addEventListener("click", () => {
    els.studioDrawer.classList.toggle("hidden");
  });
  els.btnCloseDrawer.addEventListener("click", () => {
    els.studioDrawer.classList.add("hidden");
  });

  els.btnOpenPrompts.addEventListener("click", () => {
    els.promptsModal.classList.remove("hidden");
  });
  els.btnClosePrompts.addEventListener("click", () => {
    els.promptsModal.classList.add("hidden");
  });
  els.modalBackdrop.addEventListener("click", () => {
    els.promptsModal.classList.add("hidden");
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      els.promptsModal.classList.add("hidden");
    }
  });

  els.cfgProvider.addEventListener("change", () => {
    els.providerHint.textContent = PROVIDER_HINTS[els.cfgProvider.value] || "";
  });

  els.fileUpload.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    els.reviewsInput.value = text;
    els.ctxProduct.value = file.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ");
    updateLineCount();
  });

  els.cfgPasses.addEventListener("input", () => (els.passesVal.textContent = els.cfgPasses.value));
  els.cfgTemp.addEventListener("input", () => (els.tempVal.textContent = Number(els.cfgTemp.value).toFixed(1)));
  els.cfgThresh.addEventListener("input", () => (els.threshVal.textContent = Number(els.cfgThresh.value).toFixed(2)));
  els.reviewsInput.addEventListener("input", () => {
    showError("");
    updateLineCount();
  });

  els.themeSort.addEventListener("change", () => {
    state.themeSort = els.themeSort.value;
    renderThemesTable();
  });
  els.quoteSearch.addEventListener("input", () => {
    state.quoteSearch = els.quoteSearch.value;
    renderThemeQuotes();
  });

  els.effortFilterChips.querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      state.effortFilter = chip.dataset.effort;
      els.effortFilterChips.querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      renderImprovements();
    });
  });

  els.reviewFilter.addEventListener("change", renderReviewsInspector);
  els.reviewThemeFilter.addEventListener("change", renderReviewsInspector);
  els.reviewSearch.addEventListener("input", renderReviewsInspector);

  els.btnRun.addEventListener("click", runAnalysis);
  els.btnRunDrawer.addEventListener("click", async () => {
    await runAnalysis();
    if (els.errorBox.classList.contains("hidden")) {
      els.studioDrawer.classList.add("hidden");
    }
  });
  els.btnCompare.addEventListener("click", runComparison);
  els.btnCompareInline.addEventListener("click", runComparison);
  els.btnDismissCompare.addEventListener("click", () => {
    els.comparePanel.classList.add("hidden");
  });

  els.btnExportJson.addEventListener("click", () => {
    if (!state.report) return;
    downloadText(`reviewlens-${state.report.report_id}.json`, JSON.stringify(state.report, null, 2), "application/json");
  });
  els.btnExportMd.addEventListener("click", () => {
    if (!state.report) return;
    downloadText(`reviewlens-${state.report.report_id}.md`, state.report.markdown_report || "", "text/markdown");
  });

  els.datasetSelect.addEventListener("change", async () => {
    if (els.datasetSelect.value) {
      await loadDataset(els.datasetSelect.value);
      await runAnalysis();
    }
  });

  const [dsResp, prResp] = await Promise.all([fetch("/api/datasets"), fetch("/api/prompts")]);
  const dsData = await dsResp.json();
  const prData = await prResp.json();

  state.datasets = dsData.datasets || [];
  els.datasetSelect.innerHTML = "";
  for (const ds of state.datasets) {
    const opt = document.createElement("option");
    opt.value = ds.id;
    opt.textContent = `${ds.seller_context.shop_name} — ${ds.seller_context.product_name}`;
    els.datasetSelect.appendChild(opt);
  }

  els.promptVersionBadge.textContent = `Prompt v${prData.prompt_version} · ${prData.taxonomy.length} E-Commerce Themes`;
  els.promptSystemBox.textContent = prData.classification_system_prompt;
  els.schemaJsonBox.textContent = JSON.stringify(prData.classification_schema, null, 2);
  els.promptVariantsList.innerHTML = "";
  for (const v of prData.variants) {
    const li = document.createElement("li");
    li.textContent = `${v.name}: ${v.instruction}`;
    els.promptVariantsList.appendChild(li);
  }

  if (state.datasets.length) {
    await loadDataset(state.datasets[0].id);
    await runAnalysis();
  }
}

init().catch((err) => showError(err.message));
