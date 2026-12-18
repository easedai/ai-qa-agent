"use strict";

const $ = (id) => document.getElementById(id);
const ALL_TYPES = ["functional", "negative", "boundary", "ui", "api", "security", "performance", "accessibility"];
let current = { feature: "", test_cases: [] };

const SAMPLE = {
  feature: "Checkout payment",
  requirement:
    "As a customer, I want to pay for my cart by card at checkout so that my order is confirmed. " +
    "The total must include taxes and delivery. Payment errors must be shown clearly.",
  criteria: [
    "Valid card payment confirms the order and issues a receipt",
    "Declined card shows an error and does not create an order",
    "Checkout total includes taxes and delivery correctly",
    "Submitting payment twice does not charge the customer twice",
  ].join("\n"),
};

// API key (FEATURE_AUTH): sessionStorage only, sent as X-API-Key.
function apiFetch(url, options = {}) {
  const apiKey = sessionStorage.getItem("qaAgentApiKey") || "";
  const headers = {...(options.headers || {}),
    ...(apiKey ? {"X-API-Key": apiKey} : {})};
  return fetch(url, {...options, headers});
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[ch]));
}

function buildTypeChips() {
  $("testTypes").innerHTML = ALL_TYPES.map((type) => `
    <label><input type="checkbox" value="${type}" checked /> ${type}</label>`).join("");
  $("typeFilter").innerHTML =
    '<option value="">All types</option>' +
    ALL_TYPES.map((type) => `<option value="${type}">${type}</option>`).join("");
}

async function checkHealth() {
  try {
    const data = await (await apiFetch("/api/health")).json();
    $("engineBadge").textContent = data.llm_configured
      ? `Engine: LLM (${data.llm_provider})`
      : "Engine: offline demo (configure an LLM provider)";
  } catch {
    $("engineBadge").textContent = "Engine: unavailable";
  }
}

function selectedTypes() {
  return [...document.querySelectorAll("#testTypes input:checked")].map((el) => el.value);
}

async function generate() {
  const payload = {
    feature: $("feature").value.trim(),
    requirement: $("requirement").value.trim(),
    acceptance_criteria: $("criteria").value.trim(),
    test_types: selectedTypes(),
    max_cases: Number($("maxCases").value),
    engine: "auto",
  };
  if (!payload.feature || payload.requirement.length < 10) {
    $("status").textContent = "Add a feature name and a requirement of at least a sentence.";
    return;
  }
  if (!payload.test_types.length) {
    $("status").textContent = "Select at least one test type.";
    return;
  }
  $("generateBtn").disabled = true;
  $("status").textContent = "Generating…";
  try {
    const response = await apiFetch("/api/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) throw new Error(`Request failed (${response.status})`);
    current = await response.json();
    localStorage.setItem("lastGeneration", JSON.stringify(current));
    loadHistory();
    render();
    $("status").textContent =
      `Generated ${current.test_cases.length} test cases with the ${current.engine} engine.` +
      (current.warning ? ` ${current.warning}` : "");
  } catch (error) {
    $("status").textContent = `Could not generate test cases: ${error.message}`;
  } finally {
    $("generateBtn").disabled = false;
  }
}

function renderSummary() {
  if (!current.test_cases.length) return;
  const byType = Object.entries(current.coverage.by_type)
    .map(([type, count]) => `${type}: ${count}`).join(" · ");
  const byPriority = Object.entries(current.coverage.by_priority)
    .map(([priority, count]) => `${priority}: ${count}`).join(" · ");
  const gaps = (current.risks_and_gaps || [])
    .map((gap) => `<li>${escapeHtml(gap)}</li>`).join("");
  $("summary").innerHTML = `
    <strong>${current.coverage.total} test cases</strong> for ${escapeHtml(current.feature)}<br />
    By type: ${escapeHtml(byType)}<br />By priority: ${escapeHtml(byPriority)}
    ${gaps ? `<br /><strong>Risks &amp; gaps to clarify:</strong><ul>${gaps}</ul>` : ""}`;
}

function visibleCases() {
  const query = $("search").value.trim().toLowerCase();
  const type = $("typeFilter").value;
  const priority = $("priorityFilter").value;
  return current.test_cases.filter((tc) =>
    (!type || tc.type === type) &&
    (!priority || tc.priority === priority) &&
    (!query || JSON.stringify(tc).toLowerCase().includes(query)));
}

function render() {
  renderSummary();
  const cases = visibleCases();
  $("results").innerHTML = cases.length ? cases.map((tc) => `
    <article class="card">
      <button class="remove" data-remove="${escapeHtml(tc.id)}" type="button">Remove</button>
      <h3>${escapeHtml(tc.id)} — ${escapeHtml(tc.title)}</h3>
      <div class="meta">
        <span class="tag">${escapeHtml(tc.type)}</span>
        <span class="tag priority-${escapeHtml(tc.priority)}">${escapeHtml(tc.priority)} priority</span>
        ${(tc.tags || []).map((tag) => `<span class="tag">${escapeHtml(tag)}</span>`).join("")}
        ${tc.status ? `<span class="tag status-${escapeHtml(tc.status)}">${escapeHtml(tc.status)}${tc.reviewer ? ` by ${escapeHtml(tc.reviewer)}` : ""} · v${tc.version || 1}</span>` : ""}
      </div>
      <p><strong>Preconditions:</strong> ${escapeHtml(tc.preconditions)}</p>
      <p><strong>Steps:</strong></p>
      <ol>${(tc.steps || []).map((step) => `<li>${escapeHtml(step)}</li>`).join("")}</ol>
      <p><strong>Test data:</strong> ${escapeHtml(tc.test_data)}</p>
      <p><strong>Expected result:</strong> ${escapeHtml(tc.expected_result)}</p>
      ${current.run_id && tc.db_id ? `<div class="actions">
        <button data-review="approved" data-case="${tc.db_id}" type="button">Approve</button>
        <button data-review="rejected" data-case="${tc.db_id}" type="button">Reject</button>
      </div>` : ""}
    </article>`).join("")
    : "<p>No test cases match the current filters.</p>";

  document.querySelectorAll("[data-review]").forEach((button) => {
    button.addEventListener("click", () => reviewCase(button.dataset.case, button.dataset.review));
  });
  document.querySelectorAll("[data-remove]").forEach((button) => {
    button.addEventListener("click", () => {
      current.test_cases = current.test_cases.filter((tc) => tc.id !== button.dataset.remove);
      current.coverage.total = current.test_cases.length;
      render();
    });
  });
}

async function runAgent() {
  const payload = {
    feature: $("feature").value.trim(),
    requirement: $("requirement").value.trim(),
    acceptance_criteria: $("criteria").value.trim(),
    test_types: selectedTypes(),
    max_cases: Number($("maxCases").value),
    engine: "auto",
    goal: "Generate reviewed test cases with coverage analysis, security and API checks, and Playwright automation",
  };
  if (!payload.feature || payload.requirement.length < 10) {
    $("status").textContent = "Add a feature name and a requirement of at least a sentence.";
    return;
  }
  $("agentBtn").disabled = true;
  $("status").textContent = "QA agent is planning and running its skills…";
  try {
    const response = await apiFetch("/api/agent/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) throw new Error(`Request failed (${response.status})`);
    const agent = await response.json();
    current = {
      feature: agent.feature, engine: agent.engine, test_cases: agent.test_cases,
      coverage: agent.coverage, risks_and_gaps: agent.risks_and_gaps,
      run_id: agent.run_id, project_id: agent.project_id,
    };
    loadHistory();
    localStorage.setItem("lastGeneration", JSON.stringify(current));
    render();
    renderAgent(agent);
    $("status").textContent =
      `Agent finished ${agent.trace.length} steps and generated ${agent.test_cases.length} test cases.`;
  } catch (error) {
    $("status").textContent = `Agent run failed: ${error.message}`;
  } finally {
    $("agentBtn").disabled = false;
  }
}

function renderAgent(agent) {
  const panel = $("agentPanel");
  const playwright = (agent.skill_results || [])
    .find((result) => result.skill === "playwright_generation");
  const trace = agent.trace.map((step) => `
    <li><span class="skill-name">${escapeHtml(step.skill.replaceAll("_", " "))}</span>
      — ${escapeHtml(step.summary)} <em>(${step.duration_ms} ms)</em></li>`).join("");
  const recommendations = (agent.recommendations || [])
    .map((item) => `<li>${escapeHtml(item)}</li>`).join("");
  panel.innerHTML = `
    <h3>QA agent trace</h3>
    <p><strong>Plan:</strong> ${agent.plan.map((s) => escapeHtml(s.replaceAll("_", " "))).join(" → ")}</p>
    <ol>${trace}</ol>
    ${recommendations ? `<p><strong>Recommendations:</strong></p><ul>${recommendations}</ul>` : ""}
    ${playwright ? `<p><strong>Playwright spec:</strong> ${escapeHtml(playwright.artefacts.filename)}</p>
      <pre>${escapeHtml(playwright.artefacts.code)}</pre>
      <button id="downloadSpec" type="button">Download Playwright spec</button>` : ""}`;
  panel.hidden = false;
  const download = $("downloadSpec");
  if (download && playwright) {
    download.addEventListener("click", () => {
      const blob = new Blob([playwright.artefacts.code], { type: "text/typescript" });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = playwright.artefacts.filename.split("/").pop();
      link.click();
      URL.revokeObjectURL(link.href);
    });
  }
}



async function generateFromOpenAPI() {
  const spec = $("openapiSpec").value.trim();
  if (!spec) {
    $("status").textContent = "Paste an OpenAPI 3.x JSON spec first.";
    return;
  }
  $("openapiBtn").disabled = true;
  $("status").textContent = "Generating API tests from OpenAPI spec…";
  try {
    const response = await apiFetch("/api/openapi/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ spec, max_cases: 100 }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
    current = data;
    localStorage.setItem("lastGeneration", JSON.stringify(current));
    loadHistory();
    render();
    const panel = $("agentPanel");
    panel.innerHTML = `
      <h3>Playwright API suite</h3>
      <p><strong>${escapeHtml(data.operations.length)} operation(s)</strong> ·
        ${escapeHtml(data.playwright.filename)}</p>
      <pre>${escapeHtml(data.playwright.code)}</pre>
      <p class="hint">${escapeHtml(data.playwright.run_instructions)}</p>
      <button id="downloadApiSpec" type="button">Download Playwright API spec</button>`;
    panel.hidden = false;
    $("downloadApiSpec").addEventListener("click", () => {
      const blob = new Blob([data.playwright.code], { type: "text/typescript" });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = data.playwright.filename.split("/").pop();
      link.click();
      URL.revokeObjectURL(link.href);
    });
    $("status").textContent =
      `Generated ${data.test_cases.length} API test cases for ${data.operations.length} operation(s).`;
  } catch (error) {
    $("status").textContent = `OpenAPI generation failed: ${error.message}`;
  } finally {
    $("openapiBtn").disabled = false;
  }
}

async function reviewCase(caseId, status) {
  const reviewer = $("reviewer").value.trim();
  try {
    const response = await apiFetch(`/api/cases/${caseId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status, reviewer }),
    });
    if (!response.ok) throw new Error(`Request failed (${response.status})`);
    const updated = await response.json();
    current.test_cases = current.test_cases.map((tc) =>
      tc.db_id === updated.db_id ? { ...tc, ...updated } : tc);
    localStorage.setItem("lastGeneration", JSON.stringify(current));
    render();
    $("status").textContent = `Case ${updated.id} ${status}${reviewer ? ` by ${reviewer}` : ""} (v${updated.version}).`;
  } catch (error) {
    $("status").textContent = `Review failed: ${error.message}`;
  }
}

async function loadAnalytics() {
  try {
    const [summaryResponse, flakyResponse] = await Promise.all([
      apiFetch("/api/analytics/summary"), apiFetch("/api/analytics/flaky?limit=10"),
    ]);
    if (!summaryResponse.ok) throw new Error("analytics off");
    const summary = await summaryResponse.json();
    const flaky = await flakyResponse.json();
    const rows = flaky.tests.map((item) => `
      <tr><td>${escapeHtml(item.title)}</td><td>${item.flakiness_score}/100</td>
      <td>${item.flaky}/${item.runs}</td>
      <td>${item.quarantine_recommended ? "Quarantine" : "Monitor"}</td></tr>`).join("");
    $("analytics").innerHTML = summary.total_results ? `
      <p><strong>${summary.total_results} result(s)</strong> ·
        pass rate ${summary.pass_rate ?? "n/a"}% · ${summary.flaky} flaky ·
        ${summary.failed} failed · ${summary.quarantine_candidates} quarantine candidate(s)</p>
      ${rows ? `<table><thead><tr><th>Test</th><th>Score</th><th>Flaky/runs</th>
        <th>Action</th></tr></thead><tbody>${rows}</tbody></table>`
        : "<p>No flaky tests detected.</p>"}`
      : "No Playwright results ingested yet — paste a JSON report above.";
  } catch {
    $("analytics").textContent = "Analytics is off (FEATURE_ANALYTICS).";
  }
}

async function ingestAnalytics() {
  const raw = $("analyticsReport").value.trim();
  if (!raw) {
    $("status").textContent = "Paste a Playwright JSON report first.";
    return;
  }
  let report;
  try {
    report = JSON.parse(raw);
  } catch {
    $("status").textContent = "Analytics report is not valid JSON.";
    return;
  }
  $("analyticsBtn").disabled = true;
  try {
    const response = await apiFetch("/api/analytics/ingest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ report, run_label: $("analyticsLabel").value.trim() }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
    $("status").textContent = `Ingested ${data.ingested} test result(s).`;
    await loadAnalytics();
  } catch (error) {
    $("status").textContent = `Analytics ingest failed: ${error.message}`;
  } finally {
    $("analyticsBtn").disabled = false;
  }
}

async function loadHistory() {
  try {
    const response = await apiFetch("/api/runs?limit=10");
    if (!response.ok) throw new Error("persistence off");
    const data = await response.json();
    $("history").innerHTML = data.runs.length ? data.runs.map((run) => `
      <button data-run="${run.id}" type="button">
        #${run.id} ${escapeHtml(run.feature)} · ${escapeHtml(run.kind)} ·
        ${run.case_count} cases · ${escapeHtml(run.created_at)}
      </button>`).join("")
      : "No saved runs yet — generate test cases to create one.";
    document.querySelectorAll("[data-run]").forEach((button) => {
      button.addEventListener("click", () => loadRun(button.dataset.run));
    });
  } catch {
    $("history").textContent = "Persistence is off (FEATURE_PERSISTENCE).";
  }
}

async function loadRun(runId) {
  try {
    const run = await (await apiFetch(`/api/runs/${runId}`)).json();
    current = {
      feature: run.feature, engine: run.engine, test_cases: run.test_cases,
      coverage: run.coverage, risks_and_gaps: run.risks_and_gaps,
      run_id: run.id, project_id: run.project_id,
    };
    localStorage.setItem("lastGeneration", JSON.stringify(current));
    render();
    $("status").textContent = `Loaded saved run #${run.id} (${run.test_cases.length} cases).`;
  } catch (error) {
    $("status").textContent = `Could not load run: ${error.message}`;
  }
}

async function exportCases(format) {
  if (!current.test_cases.length) {
    $("status").textContent = "Generate test cases before exporting.";
    return;
  }
  const response = await apiFetch("/api/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ format, feature: current.feature, test_cases: current.test_cases }),
  });
  if (!response.ok) {
    $("status").textContent = "Export failed.";
    return;
  }
  const extension = format === "markdown" ? "md" : format;
  const blob = await response.blob();
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = `${(current.feature || "test-cases").toLowerCase().replace(/[^a-z0-9]+/g, "-")}.${extension}`;
  link.click();
  URL.revokeObjectURL(link.href);
}

async function pushCases(integration) {
  if (!current.test_cases.length) {
    $("status").textContent = "Generate test cases before pushing.";
    return;
  }
  const body = current.run_id
    ? { run_id: current.run_id }
    : { test_cases: current.test_cases };
  const response = await apiFetch(`/api/integrations/${integration}/push`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  $("status").textContent = response.ok
    ? `Pushed ${data.pushed} case(s) to ${integration}.`
    : `Push to ${integration} failed: ${data.detail || response.status}`;
}

async function checkDuplicates() {
  if (!current.test_cases.length) {
    $("status").textContent = "Generate test cases before checking duplicates.";
    return;
  }
  const response = await apiFetch("/api/cases/duplicates", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      test_cases: current.test_cases,
      project_id: current.project_id || null,
    }),
  });
  const data = await response.json().catch(() => ({}));
  $("status").textContent = response.ok
    ? `Duplicate check: ${data.duplicate_count} duplicate/near-duplicate pair(s) found.`
    : `Duplicate check failed: ${data.detail || response.status}`;
}

function loadSample() {
  $("feature").value = SAMPLE.feature;
  $("requirement").value = SAMPLE.requirement;
  $("criteria").value = SAMPLE.criteria;
  $("status").textContent = "Sample loaded — now generate.";
}

async function loadFeatures() {
  try {
    const [featuresData, integrationsData] = await Promise.all([
      (await apiFetch("/api/features")).json(),
      (await apiFetch("/api/integrations")).json(),
    ]);
    const configured = Object.fromEntries(
      integrationsData.integrations.map((item) => [item.name, item.configured]));
    const groups = featuresData.groups?.length
      ? featuresData.groups
      : [{ name: "all", title: "All features", description: "" }];
    $("features").innerHTML = groups.map((group) => {
      const items = featuresData.features.filter((feature) =>
        group.name === "all" || feature.group === group.name);
      if (!items.length) return "";
      return `<section class="feature-group"
          data-testid="feature-group-${escapeHtml(group.name)}">
        <h3>${escapeHtml(group.title)}</h3>
        ${group.description
          ? `<p class="hint">${escapeHtml(group.description)}</p>` : ""}
        ${items.map((feature) => `
        <label data-testid="feature-${escapeHtml(feature.name)}">
          <input type="checkbox" data-feature="${escapeHtml(feature.name)}"
            ${feature.enabled ? "checked" : ""} />
          <span class="feature-text">
            <span>${escapeHtml(feature.title)}
              <span class="state">${feature.enabled ? "on" : "off"}${
                feature.name in configured
                  ? (configured[feature.name]
                    ? " · configured" : " · not configured")
                  : ""}</span></span>
            <span class="hint">${escapeHtml(feature.description)}
              (<code>${escapeHtml(feature.env_var)}</code>)</span>
          </span>
        </label>`).join("")}
      </section>`;
    }).join("");
    document.querySelectorAll("[data-feature]").forEach((checkbox) => {
      checkbox.addEventListener("change", async () => {
        await apiFetch(`/api/features/${checkbox.dataset.feature}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ enabled: checkbox.checked }),
        });
        loadFeatures();
      });
    });
  } catch {
    $("features").textContent = "Feature toggles unavailable.";
  }
}

buildTypeChips();
$("apiKey").value = sessionStorage.getItem("qaAgentApiKey") || "";
$("apiKey").addEventListener("change", () => {
  const value = $("apiKey").value.trim();
  if (value) sessionStorage.setItem("qaAgentApiKey", value);
  else sessionStorage.removeItem("qaAgentApiKey");
  loadFeatures(); loadHistory(); loadAnalytics();
});
checkHealth();
loadFeatures();
loadHistory();
loadAnalytics();
$("maxCases").addEventListener("input", () => { $("maxCasesValue").textContent = $("maxCases").value; });
$("generateBtn").addEventListener("click", generate);
$("agentBtn").addEventListener("click", runAgent);
$("openapiBtn").addEventListener("click", generateFromOpenAPI);
$("analyticsBtn").addEventListener("click", ingestAnalytics);
$("analyticsRefreshBtn").addEventListener("click", loadAnalytics);
$("sampleBtn").addEventListener("click", loadSample);
document.querySelectorAll("[data-export]").forEach((button) =>
  button.addEventListener("click", () => exportCases(button.dataset.export)));
document.querySelectorAll("[data-push]").forEach((button) =>
  button.addEventListener("click", () => pushCases(button.dataset.push)));
$("duplicatesBtn").addEventListener("click", checkDuplicates);
["search", "typeFilter", "priorityFilter"].forEach((id) =>
  $(id).addEventListener("input", render));

try {
  const saved = JSON.parse(localStorage.getItem("lastGeneration") || "null");
  if (saved && saved.test_cases && saved.test_cases.length) {
    current = saved;
    render();
    $("status").textContent = "Restored your last generated set.";
  }
} catch { /* ignore corrupt local storage */ }


// Product shell navigation: one view per task.
document.querySelectorAll("[data-nav]").forEach((button) => {
  button.addEventListener("click", () => {
    document.querySelectorAll("[data-nav]").forEach((item) =>
      item.classList.toggle("active", item === button));
    document.querySelectorAll("[data-view]").forEach((view) => {
      view.hidden = view.dataset.view !== button.dataset.nav;
    });
  });
});
