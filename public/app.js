const MAX_SOURCE_REFS_TO_DISPLAY = 20;

const claimForm = document.getElementById("claim-form");
const reportForm = document.getElementById("report-form");
const guideForm = document.getElementById("guide-form");

claimForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const claimNo = document.getElementById("claim-no").value;
  await submitForm({
    form: claimForm,
    statusElement: document.getElementById("claim-status"),
    resultElement: document.getElementById("claim-result"),
    loadingText: "Looking up the exact claim number…",
    errorPrefix: "Claim review could not be completed",
    request: () => postJson("/api/claims/review", { claim_no: claimNo }),
    render: renderClaimResult,
  });
});

reportForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const stockistCode = document.getElementById("stockist-code").value;
  await submitForm({
    form: reportForm,
    statusElement: document.getElementById("report-status"),
    resultElement: document.getElementById("report-result"),
    loadingText: "Building the descriptive report…",
    errorPrefix: "Claims report could not be built",
    request: () => postJson("/api/reports/claims", {
      period_start: document.getElementById("period-start").value,
      period_end: document.getElementById("period-end").value,
      stockist_code: stockistCode || null,
    }),
    render: renderReportResult,
  });
});

guideForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = document.getElementById("guide-question").value;
  await submitForm({
    form: guideForm,
    statusElement: document.getElementById("guide-status"),
    resultElement: document.getElementById("guide-result"),
    loadingText: "Retrieving synthetic guidance and preparing an answer…",
    errorPrefix: "Guide answer could not be prepared",
    request: () => postJson("/api/guide/ask", { question }),
    render: renderGuideResult,
  });
});

async function submitForm(options) {
  options.form.querySelector("button[type='submit']").disabled = true;
  setStatus(options.statusElement, options.loadingText);
  options.resultElement.replaceChildren();
  options.resultElement.hidden = true;

  try {
    const response = await options.request();
    if (!response.ok) {
      throw new Error(readError(response.data, response.status));
    }
    options.render(options.resultElement, response.data);
    options.resultElement.hidden = false;
    setStatus(options.statusElement, "Result ready. Review the evidence and limitations below.", "success");
  } catch (error) {
    setStatus(options.statusElement, `${options.errorPrefix}: ${error.message}`, "error");
  } finally {
    options.form.querySelector("button[type='submit']").disabled = false;
  }
}

async function postJson(url, payload) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  let data;
  try {
    data = await response.json();
  } catch {
    data = {};
  }
  return { ok: response.ok, status: response.status, data };
}

function readError(data, status) {
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) {
    return data.detail.map((item) => item.msg || "Invalid input").join("; ");
  }
  return data.error || `Server returned ${status}`;
}

function renderClaimResult(container, envelope) {
  const result = envelope.result;
  const notFound = envelope.status === "not_found";
  container.append(
    outcomeBox(
      notFound ? "Claim not found in supplied extract" : "Human review required",
      result.summary,
      notFound ? "not-found" : "",
    ),
  );
  if (!notFound) {
    container.append(element(
      "p",
      "owner-note",
      "Proposed review owner: Claims Operations / Commercial Finance. Named reviewer and decision authority remain subject to sponsor confirmation.",
    ));
  }

  if (result.claim_records.length) {
    appendHeading(container, "Source record (as supplied)");
    for (const record of result.claim_records) {
      container.append(keyValueTable(record));
    }
  }

  if (result.checks.length) {
    appendHeading(container, "Checks and evidence");
    const list = element("ul", "check-list");
    for (const check of result.checks) list.append(checkItem(check));
    container.append(list);
  }

  if (result.limitations.length) appendLimitations(container, result.limitations);
}

function renderReportResult(container, envelope) {
  const result = envelope.result;
  const report = result.report;
  container.append(outcomeBox("Descriptive extract view", result.summary, "report-outcome"));
  container.append(element(
    "p",
    "owner-note",
    "Intended audience: Commercial Finance / Controller or CFO. This report does not assign an approver or authorize a financial action.",
  ));

  const metrics = element("div", "metric-grid");
  metrics.append(
    metric("Raw claim rows", report.row_count),
    metric("Claim value (INR)", formatAmount(report.claim_value_inr)),
    metric("Credit value (INR)", formatAmount(report.credit_value_inr)),
    metric("Missing claim date (filter scope)", report.rows_without_claim_date),
  );
  container.append(metrics);
  appendHeading(container, "Report basis");
  const basis = element("p", "result-copy");
  basis.textContent = `${report.date_basis}. Period ${report.period_start} to ${report.period_end}. Stockist filter: ${report.stockist_code || "all supplied stockists"}.`;
  container.append(basis);

  appendHeading(container, "Included source rows");
  const sourceNote = element("p", "muted-note");
  const refs = report.included_source_refs || [];
  sourceNote.textContent = `Raw rows retained; no deduplication. Showing ${Math.min(refs.length, MAX_SOURCE_REFS_TO_DISPLAY)} of ${report.row_count} included rows.`;
  container.append(sourceNote);
  const sourceList = element("ul", "source-list");
  for (const ref of refs.slice(0, MAX_SOURCE_REFS_TO_DISPLAY)) {
    sourceList.append(element("li", "", `${ref.source_file}, row ${ref.source_row}`));
  }
  if (refs.length > MAX_SOURCE_REFS_TO_DISPLAY || report.source_refs_truncated) {
    sourceList.append(element("li", "", "Additional source rows are omitted from this response display."));
  }
  if (sourceList.childElementCount) container.append(sourceList);

  if (report.exact_full_row_duplicate_groups.length) {
    appendHeading(container, "Exact full-row repeat candidates");
    const duplicateList = element("ul", "source-list");
    for (const group of report.exact_full_row_duplicate_groups) {
      duplicateList.append(element(
        "li",
        "",
        group.map((ref) => `${ref.source_file}, row ${ref.source_row}`).join(" • "),
      ));
    }
    container.append(duplicateList);
  }

  appendLimitations(container, result.limitations);
}

function renderGuideResult(container, envelope) {
  const result = envelope.result;
  const noContext = envelope.status === "guide_no_context";
  container.append(outcomeBox(
    noContext ? "No matching synthetic guide material" : "Synthetic guide answer",
    result.answer,
    noContext ? "" : "report-outcome",
  ));
  if (result.citations.length) {
    appendHeading(container, "Retrieved synthetic sources");
    const sources = element("ul", "source-list");
    for (const citation of result.citations) {
      sources.append(element(
        "li",
        "",
        `${citation.document_id} — ${citation.title} · ${citation.source_file} · synthetic`,
      ));
    }
    container.append(sources);
  }
  appendLimitations(container, result.limitations);
}

function formatAmount(summary) {
  const amount = new Intl.NumberFormat("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Number(summary.sum_of_non_missing_values));
  return `${amount}${summary.complete ? "" : " *"}`;
}

function metric(label, value) {
  const card = element("div", "metric");
  card.append(element("span", "metric-label", label));
  card.append(element("span", "metric-value", value));
  if (typeof value === "string" && value.endsWith(" *")) {
    card.append(element("span", "metric-note", "Partial: some values are missing"));
  }
  return card;
}

function formatRef(ref) {
  return `${ref.source_file}, row ${ref.source_row}`;
}

function checkItem(check) {
  const item = element("li", "check-item");
  const top = element("div", "check-top");
  top.append(element("span", "check-name", check.check_id.replaceAll("_", " ")));
  const badge = element("span", "badge", check.status.replaceAll("_", " "));
  badge.dataset.status = check.status;
  top.append(badge);
  item.append(top);
  item.append(element("p", "check-detail", check.detail));
  if (check.evidence.length) {
    const refs = element("ul", "source-list");
    for (const ref of check.evidence) refs.append(element("li", "", formatRef(ref)));
    item.append(refs);
  }
  return item;
}

function keyValueTable(record) {
  const table = element("table", "data-table");
  const body = element("tbody");
  for (const [key, value] of Object.entries(record)) {
    const row = element("tr");
    const label = key === "status" ? "status (as recorded)" : key.replaceAll("_", " ");
    row.append(element("th", "", label));
    row.append(element("td", "", value || "Not recorded"));
    body.append(row);
  }
  table.append(body);
  return table;
}

function appendLimitations(container, limitations) {
  if (!limitations.length) return;
  appendHeading(container, "Limitations");
  const list = element("ul", "limitation-list");
  for (const limitation of limitations) list.append(element("li", "", limitation));
  container.append(list);
}

function appendHeading(container, text) {
  container.append(element("h4", "", text));
}

function outcomeBox(title, message, variant) {
  const box = element("div", `outcome ${variant}`.trim());
  box.append(element("strong", "", title));
  box.append(element("p", "", message));
  return box;
}

function setStatus(statusElement, text, kind = "") {
  statusElement.textContent = text;
  statusElement.dataset.kind = kind;
}

function element(tagName, className = "", text = "") {
  const node = document.createElement(tagName);
  if (className) node.className = className;
  if (text !== "") node.textContent = String(text);
  return node;
}
