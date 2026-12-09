const fileInput = document.getElementById("file-input");
const fileSettings = document.getElementById("file-settings");
const targetSelect = document.getElementById("target-select");
const analyzeButton = document.getElementById("analyze-button");
const statusMessage = document.getElementById("status-message");
const uploadPanel = document.querySelector(".upload-panel");
let selectedFile = null;

function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

function formatNumber(value) {
  return Number(value).toLocaleString();
}

function setStatus(message = "", loading = false) {
  statusMessage.textContent = message;
  statusMessage.classList.toggle("loading", loading);
}

async function getJSON(url, options) {
  const response = await fetch(url, options);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "The analysis could not be completed.");
  return payload;
}

async function inspectFile(file) {
  setStatus("");
  if (!file || !file.name.toLowerCase().endsWith(".csv")) {
    setStatus("Choose a CSV file to continue.");
    return;
  }
  if (file.size > 8 * 1024 * 1024) {
    setStatus("This file is larger than 8 MB. Try a smaller CSV.");
    return;
  }
  selectedFile = file;
  analyzeButton.disabled = true;
  targetSelect.disabled = true;
  fileSettings.hidden = false;
  document.getElementById("file-name").textContent = file.name;
  targetSelect.innerHTML = "<option>Reading columns…</option>";
  setStatus("Checking CSV columns…", true);
  const formData = new FormData();
  formData.append("file", file);
  try {
    const result = await getJSON("/api/inspect", { method: "POST", body: formData });
    targetSelect.innerHTML = result.columns.map((column) =>
      `<option value="${escapeHTML(column)}"${column === result.suggested_target ? " selected" : ""}>${escapeHTML(column)}</option>`
    ).join("");
    targetSelect.disabled = false;
    analyzeButton.disabled = false;
    setStatus(`${formatNumber(result.columns.length)} columns found. Select the prediction target and run the audit.`);
  } catch (error) {
    selectedFile = null;
    targetSelect.innerHTML = "<option>Choose a CSV first</option>";
    fileSettings.hidden = true;
    setStatus(error.message);
  }
}

async function analyzeFile() {
  if (!selectedFile) return;
  analyzeButton.disabled = true;
  setStatus("Auditing data quality, representation, and target outcomes…", true);
  const formData = new FormData();
  formData.append("file", selectedFile);
  formData.append("target", targetSelect.value);
  try {
    renderReport(await getJSON("/api/analyze", { method: "POST", body: formData }));
    setStatus("Audit complete. Findings are ready to review.");
  } catch (error) {
    setStatus(error.message);
  } finally {
    analyzeButton.disabled = false;
  }
}

async function loadDemo() {
  selectedFile = null;
  fileInput.value = "";
  fileSettings.hidden = true;
  setStatus("Generating and auditing the synthetic demo dataset…", true);
  try {
    renderReport(await getJSON("/api/demo"));
    setStatus("Demo audit complete. Try uploading your own CSV to compare.");
  } catch (error) {
    setStatus(error.message);
  }
}

function renderReport(report) {
  const score = report.health_score;
  const riskClass = score < 65 ? "elevated" : score < 85 ? "moderate" : "";
  document.getElementById("dataset-name").textContent = report.dataset.name;
  document.getElementById("report-context").textContent =
    `${report.target.kind} · target: ${report.target.name}`;
  document.getElementById("health-score").textContent = score;
  const badge = document.getElementById("risk-label");
  badge.textContent = report.risk_label;
  badge.className = `score-badge ${riskClass}`;
  const fill = document.getElementById("score-track-fill");
  fill.style.width = `${score}%`;
  fill.className = riskClass;
  document.getElementById("row-count").textContent = formatNumber(report.dataset.rows);
  document.getElementById("feature-count").textContent = `rows · ${formatNumber(report.dataset.columns)} features`;
  document.getElementById("missing-count").textContent = formatNumber(report.metrics.missing_cells);
  document.getElementById("missing-detail").textContent = `${report.metrics.missing_pct}% of all cells`;
  document.getElementById("signal-count").textContent = formatNumber(report.metrics.issue_count);
  document.getElementById("duplicate-detail").textContent =
    `${formatNumber(report.metrics.duplicate_rows)} duplicate rows`;
  document.getElementById("nav-issue-count").textContent = formatNumber(report.metrics.issue_count);
  document.getElementById("finding-total").textContent =
    `${report.metrics.issue_count} ${report.metrics.issue_count === 1 ? "signal" : "signals"}`;
  renderFindings(report.issues);
  renderGroups(report.groups, report.target);
  renderFeatures(report.features, report.target.name);
  renderPreview(report.preview);
}

function renderFindings(issues) {
  const container = document.getElementById("findings-list");
  if (!issues.length) {
    container.innerHTML = '<div class="empty-state">No screening signals found. Continue validating the dataset with domain experts.</div>';
    return;
  }
  container.innerHTML = issues.map((issue) => `
    <article class="finding ${escapeHTML(issue.severity)}">
      <span class="severity-mark" aria-hidden="true"></span>
      <div><h3 class="finding-title">${escapeHTML(issue.title)}</h3><p class="finding-detail">${escapeHTML(issue.detail)}</p></div>
      <span class="finding-metric">${escapeHTML(issue.metric)}</span>
    </article>
  `).join("");
}

function renderGroups(dimensions, target) {
  const container = document.getElementById("group-list");
  const rateHeader = target.kind === "classification" ? `rate · ${target.positive_label}` : "target rate";
  if (!dimensions.length) {
    container.innerHTML = '<div class="empty-state">No low-cardinality group fields were available to compare.</div>';
    return;
  }
  container.innerHTML = `<div class="group-list">${dimensions.map((dimension) => {
    const maxShare = Math.max(1, ...dimension.groups.map((group) => group.share));
    const groups = dimension.groups.map((group) => {
      const underrepresented = group.share < 5;
      const rate = group.positive_rate === null ? "—" : `${group.positive_rate}%`;
      return `<div class="group-row${underrepresented ? " underrepresented" : ""}">
        <span class="group-name" title="${escapeHTML(group.label)}">${escapeHTML(group.label)}</span>
        <span class="group-bar" aria-label="${escapeHTML(group.share)}% of rows"><span style="width:${Math.max(3, group.share / maxShare * 100)}%"></span></span>
        <span class="group-share">${escapeHTML(group.share)}%</span>
        <span class="group-rate">${escapeHTML(rate)}</span>
      </div>`;
    }).join("");
    return `<div class="group-dimension">
      <div class="group-dimension-heading"><span>${escapeHTML(dimension.name)}</span><span class="group-hint">${dimension.sensitive_name ? (dimension.binned ? "review group · binned" : "review group") : "category"}</span></div>
      <div class="group-row group-column-labels"><span></span><span></span><span>share</span><span>${escapeHTML(rateHeader)}</span></div>
      ${groups}
    </div>`;
  }).join("")}</div>`;
}

function renderFeatures(features, targetName) {
  const body = document.getElementById("feature-table");
  document.getElementById("table-caption").textContent = `${features.length} columns · target: ${targetName}`;
  body.innerHTML = features.map((feature) => {
    const typeLabel = feature.type === "numeric" ? "Numeric" : "Category";
    let profile = "—";
    if (feature.type === "numeric" && feature.mean !== null) {
      profile = `mean ${feature.mean} · ${feature.min}–${feature.max}`;
    } else if (feature.top_values?.length) {
      profile = feature.top_values.map((item) => `${item.value} (${item.count})`).join(", ");
    }
    return `<tr>
      <td>${escapeHTML(feature.name)}${feature.name === targetName ? ' <span class="target-tag">target</span>' : ""}</td>
      <td><span class="type-chip">${typeLabel}</span></td>
      <td>${formatNumber(feature.unique)}</td>
      <td class="missing-cell"><span class="missing-track"><span style="width:${feature.missing_pct}%"></span></span>${feature.missing_pct}%</td>
      <td>${escapeHTML(profile)}</td>
    </tr>`;
  }).join("");
}

function renderPreview(rows) {
  const head = document.getElementById("preview-head");
  const body = document.getElementById("preview-body");
  if (!rows.length) {
    head.innerHTML = "";
    body.innerHTML = '<tr><td class="table-empty">No rows to display.</td></tr>';
    return;
  }
  const columns = Object.keys(rows[0]);
  head.innerHTML = `<tr>${columns.map((column) => `<th>${escapeHTML(column)}</th>`).join("")}</tr>`;
  body.innerHTML = rows.map((row) =>
    `<tr>${columns.map((column) => `<td>${row[column] === null ? '<span class="null-value">null</span>' : escapeHTML(row[column])}</td>`).join("")}</tr>`
  ).join("");
}

fileInput.addEventListener("change", (event) => inspectFile(event.target.files[0]));
analyzeButton.addEventListener("click", analyzeFile);
document.getElementById("demo-button").addEventListener("click", loadDemo);
targetSelect.addEventListener("change", () => {
  analyzeButton.disabled = !selectedFile;
});

for (const eventName of ["dragenter", "dragover"]) {
  uploadPanel.addEventListener(eventName, (event) => {
    event.preventDefault();
    uploadPanel.classList.add("drag-over");
  });
}
for (const eventName of ["dragleave", "drop"]) {
  uploadPanel.addEventListener(eventName, (event) => {
    event.preventDefault();
    uploadPanel.classList.remove("drag-over");
  });
}
uploadPanel.addEventListener("drop", (event) => inspectFile(event.dataTransfer.files[0]));

const themeToggle = document.getElementById("theme-toggle");

function savedThemePreference() {
  try {
    return window.localStorage.getItem("blindspot-theme");
  } catch (error) {
    setStatus(`Theme preference could not be restored: ${error.message}`);
    return null;
  }
}

function applyTheme(theme, persist = false) {
  const isDark = theme === "dark";
  document.documentElement.dataset.theme = isDark ? "dark" : "light";
  themeToggle.setAttribute("aria-pressed", String(isDark));
  themeToggle.setAttribute("aria-label", `Switch to ${isDark ? "light" : "dark"} mode`);
  themeToggle.querySelector(".theme-icon").textContent = isDark ? "☀" : "☾";
  themeToggle.querySelector(".theme-label").textContent = isDark ? "Light mode" : "Dark mode";
  document.querySelector('meta[name="theme-color"]').content = isDark ? "#201c1a" : "#faf6f2";

  if (persist) {
    try {
      window.localStorage.setItem("blindspot-theme", isDark ? "dark" : "light");
    } catch (error) {
      setStatus(`Theme changed, but the preference could not be saved: ${error.message}`);
    }
  }
}

const savedTheme = savedThemePreference();
const systemPrefersDark = window.matchMedia?.("(prefers-color-scheme: dark)").matches === true;
applyTheme(savedTheme === "dark" || (savedTheme !== "light" && systemPrefersDark) ? "dark" : "light");
themeToggle.addEventListener("click", () => {
  applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark", true);
});

fetch("/api/health")
  .then((response) => {
    if (!response.ok) throw new Error("offline");
    return response.json();
  })
  .then(() => { document.getElementById("engine-status").textContent = "Online · Python API"; })
  .catch(() => { document.getElementById("engine-status").textContent = "API unavailable"; });
