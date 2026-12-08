const byId = id => document.getElementById(id);
const form = byId("upload");
const message = byId("message");
const results = byId("results");
let originalUrl;
let exportUrl;
let activeReview;
const approvalButton = byId("approve");
const confirmation = byId("confirm-original");
const approvalMessage = byId("approval-message");
const fileInput = byId("file");
const dropzone = byId("dropzone");
const submit = byId("submit");
const VIEW_NAMES = {
  needs_review: "Needs human review",
  ready_for_clerk_check: "Ready for clerk check",
  approved: "Approved by clerk",
};
let historyPage = null;
let historyRequest = 0;
let uploading = false;
let requestKey;
let previewPage = 1;
const FIELD_LABELS = {
  vendor: "Vendor", number: "Invoice number", issued: "Invoice date", due: "Due date",
  currency: "Currency", subtotal: "Subtotal", tax: "Tax", total: "Total",
};
const ITEM_LABELS = {description: "Description", quantity: "Quantity", unit_price: "Unit price", amount: "Amount"};



function node(tag, value, className) {
  const item = document.createElement(tag);
  if (value !== undefined) item.textContent = value;
  if (className) item.className = className;
  return item;
}

function setChildren(target, ...children) {
  target.textContent = "";
  target.append(...children);
}

function setFileLabel() {
  const file = fileInput.files[0];
  byId("file-label").textContent = file ? file.name : "Choose or drop an invoice";
  submit.disabled = uploading || !file;
  submit.textContent = "Review invoice";
  requestKey = file ? Array.from(crypto.getRandomValues(new Uint8Array(16)),
    value => value.toString(16).padStart(2, "0")).join("") : null;
}

fileInput.addEventListener("change", setFileLabel);
dropzone.addEventListener("dragover", event => {
  event.preventDefault();
  dropzone.classList.add("dragging");
});
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragging"));
dropzone.addEventListener("drop", event => {
  event.preventDefault();
  dropzone.classList.remove("dragging");
  if (uploading) return;
  const files = event.dataTransfer.files;
  if (files.length !== 1) {
    message.className = "error";
    message.textContent = "Drop one invoice file at a time.";
    return;
  }
  fileInput.files = files;
  setFileLabel();
  message.textContent = "";
});

function historyRow(entry) {
  const row = node("tr");
  const name = node("td");
  name.append(node("strong", entry.vendor || entry.filename, "history-file"));
  if (entry.vendor) name.append(node("small", entry.filename, "history-meta"));
  if (entry.invoice_number) name.append(node("small", entry.invoice_number, "history-meta"));
  const amount = node("td", entry.total || "—");
  if (entry.currency) amount.append(node("small", entry.currency, "history-meta"));
  const stamp = node("td", new Date(entry.uploaded_at).toLocaleString(), "history-time");
  const outcome = node("td", undefined, "history-outcome");
  outcome.append(node("span", VIEW_NAMES[entry.status], `status-badge badge-${entry.status}`));
  const details = node("td", undefined, "history-detail");
  if (entry.issues.length) {
    const disclosure = node("details");
    const list = node("ul");
    list.append(...entry.issues.map(issue => node("li", issue)));
    disclosure.append(node("summary", "View checks"), list);
    details.append(disclosure);
  } else if (entry.approved_at) {
    details.textContent = `Approved ${new Date(entry.approved_at).toLocaleString()}`;
  } else {
    details.textContent = "Awaiting clerk confirmation";
  }
  if (entry.correction_count) {
    const correction = node("details");
    correction.append(node("summary", `Clerk rechecks (${entry.correction_count})`));
    renderChanges(correction, entry.latest_correction, true);
    details.append(correction);
  }
  row.append(name, amount, stamp, outcome, details);
  return row;
}

function renderHistory() {
  if (!historyPage) return;
  const status = byId("history-filter").value;
  const query = byId("history-search").value.trim().toLowerCase();
  const matches = historyPage.entries.filter(entry => (
    (!status || entry.status === status) &&
    (!query || [entry.filename, entry.vendor, entry.invoice_number]
      .some(value => value && value.toLowerCase().includes(query)))
  ));
  setChildren(byId("history-rows"), ...matches.map(historyRow));
  byId("history-table").hidden = matches.length === 0;
  byId("history-message").className = "hint";
  if (!historyPage.total) {
    byId("history-message").textContent = "Your first reviewed invoice will appear here.";
  } else if (!matches.length) {
    byId("history-message").textContent = "No matching uploads. Try a different search or status.";
  } else {
    const recent = historyPage.total > historyPage.entries.length ? " most recent" : "";
    byId("history-message").textContent = `Showing ${matches.length} of ${historyPage.entries.length}${recent} uploads.`;
  }
}

async function loadHistory() {
  const refresh = byId("history-refresh");
  const request = ++historyRequest;
  refresh.disabled = true;
  byId("history-message").className = "hint";
  byId("history-message").textContent = "Loading upload history…";
  try {
    const response = await fetch("/api/history");
    if (!response.ok) throw new Error("Could not load upload history. Try Refresh.");
    const page = await response.json();
    if (request !== historyRequest) return;
    historyPage = page;
    byId("history-total").textContent = historyPage.total;
    byId("history-ready").textContent = historyPage.counts.ready_for_clerk_check || "0";
    byId("history-held").textContent = historyPage.counts.needs_review || "0";
    byId("history-approved").textContent = historyPage.counts.approved || "0";
    byId("history-stats").hidden = false;
    renderHistory();
  } catch (error) {
    if (request !== historyRequest) return;
    byId("history-message").className = "hint error";
    byId("history-message").textContent = error.message;
  } finally {
    if (request === historyRequest) refresh.disabled = false;
  }
}

function selectView(history, focus) {
  byId("review-view").hidden = history;
  byId("history-view").hidden = !history;
  byId(history ? "nav-history" : "nav-review").setAttribute("aria-current", "page");
  byId(history ? "nav-review" : "nav-history").removeAttribute("aria-current");
  if (focus) {
    window.scrollTo(0, 0);
    byId(history ? "history-title" : "review-title").focus();
  }
  if (history) loadHistory();
}

byId("nav-review").addEventListener("click", () => { location.hash = "review"; });
byId("nav-history").addEventListener("click", () => { location.hash = "history"; });
window.addEventListener("hashchange", () => selectView(location.hash === "#history", true));
byId("history-search").addEventListener("input", renderHistory);
byId("history-filter").addEventListener("change", renderHistory);
byId("history-refresh").addEventListener("click", loadHistory);
selectView(location.hash === "#history", false);

function renderFields(target, labels, fields, evidence) {
  setChildren(byId(target), ...labels.map(([key, label]) => {
    const row = node("div", undefined, "field");
    const value = node("dd", fields[key] ?? "Missing", fields[key] ? "" : "missing");
    if (evidence[key]) {
      const source = evidence[key];
      const disclosure = node("details", undefined, "field-source");
      disclosure.append(node("summary", source.page ? `Page ${source.page} · ${source.source}` : source.source),
        node("div", source.text, "source-line"));
      if (source.page) disclosure.querySelector("summary").addEventListener("click", () => setPreview(source.page));
      value.append(disclosure);
    }
    row.append(node("dt", label), value);
    return row;
  }));
}

function renderChecks(checks, revision) {
  const groups = [
    ["history", "Upload history", "No match in local history", "Check for a prior upload"],
    ["fields", "Invoice details", "Required fields and dates passed", "Compare flagged fields with the original"],
    ["totals", "Items and totals", "Arithmetic checks passed", "Check the item table or amounts"],
    ["source", "Document source", revision ? "Clerk checked against original" : "Read from PDF text",
      "Compare extracted values with the original"],
  ];
  setChildren(byId("checks"), ...groups.map(([key, title, passed, flagged]) => {
    const needsReview = checks[key].length > 0;
    const listItem = node("li", undefined, needsReview ? "check check-review" : "check");
    const heading = node("div", undefined, "check-heading");
    heading.append(node("strong", title),
      node("span", needsReview ? "Review" : "Clear", "check-status"));
    listItem.append(heading, node("span", needsReview ? flagged : passed, "check-detail"));
    return listItem;
  }));
}

function renderComparison(comparison) {
  const target = byId("amount-comparison");
  target.hidden = !comparison || Number(comparison.difference) === 0;
  if (target.hidden) return;
  const format = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD"});
  const label = node("span", "Subtotal + tax");
  const calculated = node("strong", format.format(comparison.calculated_total));
  const stated = node("strong", format.format(comparison.invoice_total));
  const difference = node("strong", format.format(Math.abs(Number(comparison.difference))));
  const calculatedPair = node("div");
  const statedPair = node("div");
  const differencePair = node("div");
  calculatedPair.append(label, calculated);
  statedPair.append(node("span", "Stated invoice total"), stated);
  differencePair.append(node("span", "Difference"), difference);
  setChildren(target, calculatedPair, statedPair, differencePair);
}

function updateExport(invoice) {
  const summary = {status: invoice.status, fields: invoice.fields,
    line_items: invoice.line_items, issues: invoice.issues, evidence: invoice.evidence,
    checks: invoice.checks, amount_comparison: invoice.amount_comparison};
  if (invoice.approved_at) summary.approved_at = invoice.approved_at;
  if (invoice.revision) summary.clerk_recheck = {revision: invoice.revision, changes: invoice.corrections};
  if (invoice.duplicate_match) summary.duplicate_match = invoice.duplicate_match;
  if (exportUrl) URL.revokeObjectURL(exportUrl);
  exportUrl = URL.createObjectURL(new Blob([JSON.stringify(summary, null, 2)], {type: "application/json"}));
  byId("export").href = exportUrl;
}

function showApproval(invoice) {
  byId("clerk-review").hidden = !invoice.approval_token;
  byId("approval-controls").hidden = false;
  confirmation.checked = false;
  confirmation.disabled = false;
  approvalButton.disabled = true;
  approvalMessage.textContent = "";
  approvalMessage.className = "";
}

confirmation.addEventListener("change", () => {
  approvalButton.disabled = !confirmation.checked;
});

approvalButton.addEventListener("click", async () => {
  const invoice = activeReview;
  if (!invoice || !invoice.approval_token || !confirmation.checked) return;
  approvalButton.disabled = true;
  confirmation.disabled = true;
  approvalMessage.className = "";
  approvalMessage.textContent = "Saving approval…";
  try {
    const response = await fetch("/api/approve", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({token: invoice.approval_token, confirmed: true}),
    });
    const decision = await response.json();
    if (activeReview !== invoice) return;
    if (!response.ok) throw new Error(typeof decision.detail === "string" ? decision.detail : "Could not record approval.");
    invoice.status = decision.status;
    invoice.approved_at = decision.approved_at;
    byId("edit-fields").hidden = true;
    toggleCorrection(false);
    byId("approval-controls").hidden = true;
    byId("decision").textContent = "Approved by clerk";
    setChildren(byId("reasons"), node("p", "Approval recorded in this review desk."));
    approvalMessage.textContent = `Recorded at ${new Date(decision.approved_at).toLocaleString()}.`;
    updateExport(invoice);
    if (!byId("history-view").hidden) loadHistory();
  } catch (error) {
    if (activeReview !== invoice) return;
    approvalMessage.className = "error";
    approvalMessage.textContent = error.message || "Could not record approval.";
    confirmation.disabled = false;
    approvalButton.disabled = !confirmation.checked;
  }
});

function setPreview(page) {
  const images = activeReview ? activeReview.previews || [] : [];
  const image = byId("preview-image");
  image.hidden = !images.length;
  byId("preview-pages").hidden = !images.length;
  byId("preview-unavailable").hidden = images.length > 0;
  if (!images.length) {
    image.removeAttribute("src");
    return;
  }
  previewPage = Math.max(1, Math.min(page, images.length));
  const source = `data:image/jpeg;base64,${images[previewPage - 1]}`;
  if (image.getAttribute("src") !== source) image.src = source;
  image.alt = `Original invoice, page ${previewPage}`;
  byId("preview-position").textContent = `${previewPage} / ${images.length}`;
  byId("preview-prev").disabled = previewPage === 1;
  byId("preview-next").disabled = previewPage === images.length;
}

byId("preview-prev").addEventListener("click", () => setPreview(previewPage - 1));
byId("preview-next").addEventListener("click", () => setPreview(previewPage + 1));

function renderDuplicate(invoice) {
  const match = invoice.duplicate_match;
  byId("duplicate-section").hidden = !match;
  if (!match) return;
  const current = {vendor: invoice.fields.vendor, invoice_number: invoice.fields.number,
    total: invoice.fields.total, currency: invoice.fields.currency, status: invoice.status};
  const rows = [
    ["Vendor", "vendor"], ["Invoice number", "invoice_number"], ["Total", "total"],
    ["Currency", "currency"], ["Status", "status"],
  ];
  setChildren(byId("duplicate-comparison"), ...[["This upload", current], ["Matching upload", match]].map(([title, record]) => {
    const pane = node("div", undefined, "duplicate-pane");
    const values = node("dl");
    for (const [label, key] of rows) {
      values.append(node("dt", label), node("dd", (key === "status" ? VIEW_NAMES[record.status] : record[key]) || "—"));
    }
    pane.append(node("h3", title), values);
    if (record.filename) pane.append(node("small", record.filename, "hint"));
    return pane;
  }));
}

function editInput(label, value, key, maxLength = 180) {
  const control = node("label", undefined, "edit-input");
  const input = node("input");
  input.name = key;
  input.value = value || "";
  input.maxLength = maxLength;
  control.append(node("span", label), input);
  return control;
}

function addEditItem(item = {}) {
  const row = node("div", undefined, "edit-item");
  for (const [key, label] of Object.entries(ITEM_LABELS)) {
    const control = editInput(label, item[key], key, key === "description" ? 500 : 180);
    control.querySelector("input").required = true;
    row.append(control);
  }
  const remove = node("button", "Remove", "secondary");
  remove.type = "button";
  remove.addEventListener("click", () => row.remove());
  row.append(remove);
  byId("edit-items").append(row);
}

function toggleCorrection(showForm) {
  byId("edit-fields").setAttribute("aria-expanded", String(showForm));
  byId("correction-panel").hidden = !showForm;
  if (!showForm || !activeReview) return;
  setChildren(byId("correction-fields"), ...Object.entries(FIELD_LABELS).map(([key, label]) =>
    editInput(label, activeReview.fields[key], key)));
  setChildren(byId("edit-items"));
  activeReview.line_items.forEach(addEditItem);
  byId("confirm-correction").checked = false;
  byId("correction-message").textContent = "";
  byId("correction-panel").scrollIntoView({block: "nearest"});
}

function renderChanges(target, changes, append = false) {
  const list = node("ul", undefined, "change-list");
  for (const change of changes) {
    const label = FIELD_LABELS[change.field] || "Line items";
    const display = value => Array.isArray(value)
      ? value.map(item => `${item.description} · ${item.quantity} × ${item.unit_price} = ${item.amount}`).join(" | ") || "None"
      : value || "Missing";
    const entry = node("li");
    entry.append(node("strong", `${label}: `),
      node("span", display(change.before)), node("span", " → "), node("span", display(change.after)));
    list.append(entry);
  }
  const output = changes.length ? list : node("p", "The clerk confirmed the extracted values.");
  if (append) target.append(output);
  else setChildren(target, output);
}

byId("edit-fields").addEventListener("click", () => toggleCorrection(byId("correction-panel").hidden));
byId("cancel-correction").addEventListener("click", () => toggleCorrection(false));
byId("add-item").addEventListener("click", () => addEditItem());

byId("correction-form").addEventListener("submit", async event => {
  event.preventDefault();
  const invoice = activeReview;
  const button = byId("recheck");
  if (!invoice || button.disabled) return;
  const notice = byId("correction-message");
  const fromInputs = container => Object.fromEntries(Array.from(container.querySelectorAll("input"),
    input => [input.name, input.value]));
  const fields = fromInputs(byId("correction-fields"));
  const items = Array.from(byId("edit-items").children, fromInputs);
  button.disabled = true;
  notice.className = "";
  notice.textContent = "Rechecking fields, amounts and duplicates…";
  try {
    const response = await fetch("/api/recheck", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({token: invoice.review_token, revision: invoice.revision,
        confirmed: byId("confirm-correction").checked, fields, line_items: items}),
    });
    const update = await response.json();
    if (activeReview !== invoice) return;
    if (!response.ok) throw new Error(typeof update.detail === "string" ? update.detail : "Could not recheck the edited fields.");
    const evidence = {...invoice.evidence};
    for (const change of update.corrections) {
      if (change.field !== "line_items") evidence[change.field] = {
        page: evidence[change.field] && evidence[change.field].page,
        source: "Clerk correction",
        text: `Value before this edit: ${change.before || "Missing"}`,
      };
    }
    show({...invoice, ...update, evidence, approval_token: update.approval_token});
    toggleCorrection(false);
  } catch (error) {
    if (activeReview !== invoice) return;
    notice.className = "error";
    notice.textContent = error.message || "The edits could not be saved.";
  } finally {
    button.disabled = false;
  }
});

function show(invoice, file) {
  const flagged = invoice.status === "needs_review";
  if (file) byId("filename").textContent = file.name;
  byId("decision").textContent = VIEW_NAMES[invoice.status];
  byId("decision-card").classList.toggle("review", flagged);
  if (file) {
    originalUrl = URL.createObjectURL(file);
    byId("original").href = originalUrl;
  }
  activeReview = invoice;
  setPreview(file ? 1 : previewPage);
  renderDuplicate(invoice);
  toggleCorrection(false);
  byId("edit-fields").hidden = !invoice.review_token || invoice.status === "approved";
  byId("correction-result").hidden = !invoice.revision;
  if (invoice.revision) renderChanges(byId("correction-changes"), invoice.corrections);
  updateExport(invoice);
  showApproval(invoice);

  const reasons = byId("reasons");
  if (!flagged) {
    setChildren(reasons, node("p", "The automated checks passed. Compare the values with the original to record your approval."));
  } else {
    const list = node("ul");
    list.append(...invoice.issues.map(issue => node("li", issue)));
    setChildren(reasons, list);
  }

  renderChecks(invoice.checks, invoice.revision);
  renderComparison(invoice.amount_comparison);

  renderFields("fields", [["vendor", "Vendor"], ["number", "Invoice no."],
    ["issued", "Invoice date"], ["due", "Due date"], ["currency", "Currency"]], invoice.fields, invoice.evidence);
  renderFields("totals", [["subtotal", "Subtotal"], ["tax", "Tax"], ["total", "Total"]], invoice.fields, invoice.evidence);

  const rows = invoice.line_items.map(item => {
    const row = node("tr");
    row.append(...[item.description, item.quantity, item.unit_price, item.amount].map(value => node("td", value)));
    const origin = node("td");
    if (item.page) {
      const jump = node("button", `Page ${item.page}`, "page-link");
      jump.type = "button";
      jump.addEventListener("click", () => {
        setPreview(item.page);
        byId("preview-title").scrollIntoView({block: "nearest"});
      });
      origin.append(jump);
    } else {
      origin.textContent = "Clerk checked";
    }
    row.append(origin);
    return row;
  });
  if (!rows.length) {
    const emptyRow = node("tr");
    const cell = node("td", "No verified line items.");
    cell.colSpan = 5;
    emptyRow.append(cell);
    rows.push(emptyRow);
  }
  setChildren(byId("items"), ...rows);
  setChildren(byId("pages"), ...invoice.pages.map(page => {
    const block = node("section");
    block.append(node("h3", `Page ${page.number} · ${page.source}`), node("pre", page.text));
    return block;
  }));
  byId("evidence").open = false;
  results.hidden = false;
  byId("intake").classList.add("compact");
  byId("intake-guide").hidden = true;
  if (!byId("review-view").hidden) byId("decision").focus();
  else loadHistory();
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  const file = fileInput.files[0];
  if (!file || uploading) return;
  uploading = true;
  fileInput.disabled = true;
  activeReview = null;
  if (originalUrl) URL.revokeObjectURL(originalUrl);
  if (exportUrl) URL.revokeObjectURL(exportUrl);
  byId("original").removeAttribute("href");
  results.hidden = true;
  message.className = "";
  message.textContent = "Reading the invoice…";
  byId("submit").disabled = true;
  const body = new FormData();
  body.append("file", file);
  try {
    const response = await fetch("/api/review", {method: "POST", body,
      headers: requestKey ? {"Idempotency-Key": requestKey} : {}});
    if (response.status === 409) {
      fileInput.value = "";
      submit.textContent = "Review complete";
    }
    const result = await response.json();
    if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "The file could not be reviewed.");
    show(result, file);
    fileInput.value = "";
    submit.textContent = "Review complete";
    message.textContent = "";
  } catch (error) {
    message.className = "error";
    message.textContent = error.message || "The invoice could not be reviewed.";
  } finally {
    uploading = false;
    fileInput.disabled = false;
    submit.disabled = !fileInput.files.length;
  }
});
