(function () {
  "use strict";

  const isLocalStatic =
    window.location.protocol === "file:" ||
    window.location.port === "5500" ||
    window.location.port === "8080" ||
    window.location.port === "4173";

  function getApiBase() {
    const saved = localStorage.getItem("loglens_api_base");
    if (saved && saved.trim()) return saved.trim().replace(/\/+$/, "");
    if (window.API_BASE_URL) return String(window.API_BASE_URL).replace(/\/+$/, "");
    return isLocalStatic ? "http://localhost:8000" : "";
  }

  const navItems = document.querySelectorAll(".nav-item");
  const views = {
    analyze: document.getElementById("view-analyze"),
    history: document.getElementById("view-history"),
    samples: document.getElementById("view-samples"),
    evaluation: document.getElementById("view-evaluation"),
    settings: document.getElementById("view-settings"),
  };
  const pageTitle = document.getElementById("page-title");
  const providerLabel = document.getElementById("provider-label");
  const themeToggleBtn = document.getElementById("theme-toggle-btn");
  const resetBtn = document.getElementById("reset-btn");
  const toastContainer = document.getElementById("toast-container");

  const sampleSelect = document.getElementById("sample-select");
  const fileInput = document.getElementById("file-input");
  const fileMeta = document.getElementById("file-meta");
  const logInput = document.getElementById("log-input");
  const serviceInput = document.getElementById("service-input");
  const windowSelect = document.getElementById("window-select");
  const topNInput = document.getElementById("topn-input");
  const analyzeBtn = document.getElementById("analyze-btn");
  const condenseOnlyBtn = document.getElementById("condense-only-btn");
  const stageIndicator = document.getElementById("stage-indicator");
  const stageText = document.getElementById("stage-text");
  const errorBanner = document.getElementById("error-banner");
  const warningsBanner = document.getElementById("warnings-banner");

  const resultMeta = document.getElementById("result-meta");
  const resultActions = document.getElementById("result-actions");
  const exportJsonBtn = document.getElementById("export-json-btn");
  const exportCsvBtn = document.getElementById("export-csv-btn");
  const resultEmpty = document.getElementById("result-empty");
  const resultSkeleton = document.getElementById("result-skeleton");
  const resultContent = document.getElementById("result-content");
  const validationBox = document.getElementById("validation-box");
  const statsBar = document.getElementById("stats-bar");
  const timelineList = document.getElementById("timeline-list");
  const causesList = document.getElementById("causes-list");
  const stepsList = document.getElementById("steps-list");
  const condensedJsonPre = document.getElementById("condensed-json-pre");
  const expandTimelineBtn = document.getElementById("expand-timeline-btn");
  const collapseTimelineBtn = document.getElementById("collapse-timeline-btn");

  const historySearch = document.getElementById("history-search");
  const historyStatus = document.getElementById("history-status");
  const historySort = document.getElementById("history-sort");
  const historyTbody = document.getElementById("history-tbody");
  const refreshHistoryBtn = document.getElementById("refresh-history-btn");

  const samplesGrid = document.getElementById("samples-grid");
  const evalNote = document.getElementById("eval-note");
  const evalSummaryBar = document.getElementById("eval-summary-bar");
  const evalTbody = document.getElementById("eval-tbody");
  const refreshEvalBtn = document.getElementById("refresh-eval-btn");

  const apiBaseInput = document.getElementById("api-base-input");
  const saveSettingsBtn = document.getElementById("save-settings-btn");
  const checkHealthBtn = document.getElementById("check-health-btn");
  const healthOutput = document.getElementById("health-output");

  let selectedFile = null;
  let currentAnalysisId = null;
  let stageTimer = null;

  function clearEl(el) {
    while (el.firstChild) el.removeChild(el.firstChild);
  }

  function toast(msg) {
    const el = document.createElement("div");
    el.className = "toast";
    el.textContent = msg;
    toastContainer.appendChild(el);
    setTimeout(function () {
      if (el.parentNode) el.parentNode.removeChild(el);
    }, 3200);
  }

  function applyTheme(theme) {
    if (theme === "dark") {
      document.documentElement.setAttribute("data-theme", "dark");
      themeToggleBtn.textContent = "Switch to Light Mode";
    } else {
      document.documentElement.removeAttribute("data-theme");
      themeToggleBtn.textContent = "Switch to Dark Mode";
    }
    localStorage.setItem("loglens_theme", theme);
  }

  function switchView(name) {
    Object.keys(views).forEach(function (k) {
      views[k].classList.toggle("hidden", k !== name);
    });
    navItems.forEach(function (btn) {
      btn.classList.toggle("active", btn.getAttribute("data-view") === name);
    });
    const titles = {
      analyze: "Analyze Incident",
      history: "Analysis History",
      samples: "Sample Incidents",
      evaluation: "Evaluation Benchmark",
      settings: "Settings",
    };
    pageTitle.textContent = titles[name] || "LogLens";
    if (name === "history") loadHistory();
    if (name === "samples") loadSampleCards();
    if (name === "evaluation") loadEvaluation();
  }

  function showError(msg) {
    errorBanner.textContent = msg;
    errorBanner.classList.remove("hidden");
  }

  function clearAlerts() {
    errorBanner.textContent = "";
    errorBanner.classList.add("hidden");
    warningsBanner.textContent = "";
    warningsBanner.classList.add("hidden");
  }

  function showWarnings(warnings) {
    if (!Array.isArray(warnings) || warnings.length === 0) {
      warningsBanner.classList.add("hidden");
      return;
    }
    warningsBanner.textContent = warnings.join(" ");
    warningsBanner.classList.remove("hidden");
  }

  function startStages() {
    const stages = [
      "Parsing logs...",
      "Clustering patterns...",
      "Condensing...",
      "Asking the model...",
      "Validating response...",
    ];
    let idx = 0;
    stageText.textContent = stages[0];
    stageIndicator.classList.remove("hidden");
    if (stageTimer) clearInterval(stageTimer);
    stageTimer = setInterval(function () {
      if (idx < stages.length - 1) {
        idx += 1;
        stageText.textContent = stages[idx];
      }
    }, 850);
  }

  function stopStages() {
    if (stageTimer) {
      clearInterval(stageTimer);
      stageTimer = null;
    }
    stageIndicator.classList.add("hidden");
  }

  function sevClass(sev) {
    const s = String(sev || "INFO").toUpperCase();
    if (s === "ERROR") return "error";
    if (s === "WARN") return "warn";
    return "info";
  }

  function renderStats(stats) {
    clearEl(statsBar);
    const items = [
      { label: "Raw tokens (approx)", value: String(stats.raw_tokens) },
      { label: "Condensed tokens", value: String(stats.condensed_tokens) },
      { label: "Reduction", value: String(stats.reduction_pct) + "%" },
      { label: "Patterns kept", value: String(stats.patterns_kept) + " / " + String(stats.unique_patterns) },
      { label: "Pre-process time", value: String(stats.processing_ms) + " ms" },
    ];
    items.forEach(function (item) {
      const cell = document.createElement("div");
      cell.className = "stat-cell";
      const lbl = document.createElement("span");
      lbl.className = "stat-lbl";
      lbl.textContent = item.label;
      const val = document.createElement("span");
      val.className = "stat-val";
      val.textContent = item.value;
      cell.appendChild(lbl);
      cell.appendChild(val);
      statsBar.appendChild(cell);
    });
  }

  function renderValidation(val) {
    clearEl(validationBox);
    validationBox.className =
      "validation-box " + (val.status === "GROUNDED" ? "validation-grounded" : "validation-review");

    const title = document.createElement("strong");
    title.textContent = "Rule-based validation: " + val.status;
    validationBox.appendChild(title);

    const issues = (val.errors || []).concat(val.warnings || []);
    if (issues.length > 0) {
      const ul = document.createElement("ul");
      ul.className = "evidence-list";
      issues.forEach(function (issue) {
        const li = document.createElement("li");
        li.textContent = issue;
        ul.appendChild(li);
      });
      validationBox.appendChild(ul);
    }
  }

  function renderTimeline(entries) {
    clearEl(timelineList);
    (entries || []).forEach(function (ev, idx) {
      const sc = sevClass(ev.severity);
      const li = document.createElement("li");
      li.className = "timeline-item";

      const dot = document.createElement("span");
      dot.className = "timeline-dot dot-" + sc;
      li.appendChild(dot);

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "timeline-btn";
      btn.setAttribute("aria-expanded", idx === 0 ? "true" : "false");

      const head = document.createElement("div");
      head.className = "timeline-head";

      const ts = document.createElement("span");
      ts.className = "timeline-time";
      ts.textContent = ev.time || "";

      const sev = document.createElement("span");
      sev.className = "sev-badge sev-" + sc;
      sev.textContent = String(ev.severity || "INFO").toUpperCase();

      head.appendChild(ts);
      head.appendChild(sev);

      const toggleLbl = document.createElement("span");
      toggleLbl.className = "timeline-time";
      toggleLbl.textContent = idx === 0 ? "[-]" : "[+]";

      btn.appendChild(head);
      btn.appendChild(toggleLbl);

      const detail = document.createElement("div");
      detail.className = idx === 0 ? "timeline-detail" : "timeline-detail hidden";
      detail.textContent = ev.event || "";

      btn.addEventListener("click", function () {
        const open = btn.getAttribute("aria-expanded") === "true";
        btn.setAttribute("aria-expanded", open ? "false" : "true");
        detail.classList.toggle("hidden", open);
        toggleLbl.textContent = open ? "[+]" : "[-]";
      });

      li.appendChild(btn);
      li.appendChild(detail);
      timelineList.appendChild(li);
    });
  }

  function renderCauses(causes) {
    clearEl(causesList);
    (causes || []).forEach(function (rc) {
      const li = document.createElement("li");
      li.className = "cause-card";

      const top = document.createElement("div");
      top.className = "cause-top";

      const title = document.createElement("span");
      title.className = "cause-title";
      title.textContent = String(rc.rank) + ". " + String(rc.hypothesis || "");

      const conf = String(rc.confidence || "Medium");
      const confKey = conf.toLowerCase();
      const badge = document.createElement("span");
      badge.className =
        "conf-badge conf-" + (confKey === "high" || confKey === "low" ? confKey : "medium");
      badge.textContent = conf;

      top.appendChild(title);
      top.appendChild(badge);
      li.appendChild(top);

      if (Array.isArray(rc.evidence) && rc.evidence.length > 0) {
        const ul = document.createElement("ul");
        ul.className = "evidence-list";
        rc.evidence.forEach(function (evStr) {
          const evLi = document.createElement("li");
          evLi.textContent = evStr;
          ul.appendChild(evLi);
        });
        li.appendChild(ul);
      }

      causesList.appendChild(li);
    });
  }

  function renderNextSteps(steps) {
    clearEl(stepsList);
    (steps || []).forEach(function (step) {
      const li = document.createElement("li");
      li.className = "step-row";

      const label = document.createElement("label");
      label.className = "step-label";

      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.addEventListener("change", function () {
        li.classList.toggle("checked", cb.checked);
      });

      const txt = document.createElement("span");
      txt.textContent = step;

      label.appendChild(cb);
      label.appendChild(txt);
      li.appendChild(label);
      stepsList.appendChild(li);
    });
  }

  function renderFullResult(data) {
    currentAnalysisId = data.id;
    resultEmpty.classList.add("hidden");
    resultSkeleton.classList.add("hidden");
    resultContent.classList.remove("hidden");
    resultActions.classList.remove("hidden");

    resultMeta.textContent =
      "ID: " +
      String(data.id) +
      " · Provider: " +
      String(data.provider) +
      " (" +
      String(data.model_used) +
      ")";

    showWarnings(data.warnings);
    renderValidation(data.validation);
    renderStats(data.stats);
    renderTimeline(data.timeline);
    renderCauses(data.root_causes);
    renderNextSteps(data.next_steps);
    condensedJsonPre.textContent = JSON.stringify(data.condensed, null, 2);
  }

  async function runAnalyze() {
    clearAlerts();
    const rawLogs = logInput.value;
    const serviceFilter = serviceInput.value.trim();
    const windowVal = windowSelect.value;
    const topN = Number(topNInput.value || 15);

    if (!selectedFile && (!rawLogs || !rawLogs.trim())) {
      showError("Paste raw logs or upload a .log/.txt file before analyzing.");
      return;
    }

    analyzeBtn.disabled = true;
    resultEmpty.classList.add("hidden");
    resultContent.classList.add("hidden");
    resultSkeleton.classList.remove("hidden");
    startStages();

    try {
      let res;
      if (selectedFile) {
        const fd = new FormData();
        fd.append("file", selectedFile);
        if (serviceFilter) fd.append("service_filter", serviceFilter);
        if (windowVal) fd.append("time_window_minutes", windowVal);
        fd.append("top_n", String(topN));
        res = await fetch(getApiBase() + "/api/analyze/upload", { method: "POST", body: fd });
      } else {
        res = await fetch(getApiBase() + "/api/analyze", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            raw_logs: rawLogs,
            service_filter: serviceFilter || null,
            time_window_minutes: windowVal ? Number(windowVal) : null,
            top_n: topN,
          }),
        });
      }

      const data = await res.json().catch(function () {
        return { detail: "Server returned non-JSON response." };
      });
      if (!res.ok) {
        resultSkeleton.classList.add("hidden");
        resultEmpty.classList.remove("hidden");
        showError(data.detail || "Analysis failed (HTTP " + res.status + ").");
        return;
      }

      renderFullResult(data);
      toast("Analysis completed (" + data.validation.status + ")");
    } catch (_err) {
      resultSkeleton.classList.add("hidden");
      resultEmpty.classList.remove("hidden");
      showError("Network error calling backend API.");
    } finally {
      analyzeBtn.disabled = false;
      stopStages();
    }
  }

  async function runCondensePreview() {
    clearAlerts();
    const rawLogs = logInput.value;
    if (!rawLogs || !rawLogs.trim()) {
      showError("Paste logs to preview pre-processing condensation.");
      return;
    }
    try {
      const res = await fetch(getApiBase() + "/api/preprocess", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          raw_logs: rawLogs,
          service_filter: serviceInput.value.trim() || null,
          time_window_minutes: windowSelect.value ? Number(windowSelect.value) : null,
          top_n: Number(topNInput.value || 15),
        }),
      });
      const data = await res.json().catch(function () {
        return { detail: "Invalid response." };
      });
      if (!res.ok) {
        showError(data.detail || "Pre-processing failed.");
        return;
      }
      resultEmpty.classList.add("hidden");
      resultSkeleton.classList.add("hidden");
      resultContent.classList.remove("hidden");
      resultActions.classList.add("hidden");
      clearEl(validationBox);
      validationBox.className = "validation-box";
      validationBox.textContent = "Pre-processing preview (LLM not called).";
      renderStats(data.stats);
      clearEl(timelineList);
      clearEl(causesList);
      clearEl(stepsList);
      condensedJsonPre.textContent = JSON.stringify(data.condensed, null, 2);
      showWarnings(data.warnings);
      toast("Condensed to " + data.stats.reduction_pct + "% fewer tokens");
    } catch (_err) {
      showError("Could not reach /api/preprocess.");
    }
  }

  async function loadSampleDropdown() {
    try {
      const res = await fetch(getApiBase() + "/api/samples");
      if (!res.ok) return;
      const samples = await res.json();
      samples.forEach(function (s) {
        const opt = document.createElement("option");
        opt.value = s.id;
        opt.textContent = s.title + " [Generated]";
        sampleSelect.appendChild(opt);
      });
    } catch (_err) {}
  }

  async function loadSampleIntoEditor(id) {
    if (!id) return;
    clearAlerts();
    try {
      const res = await fetch(getApiBase() + "/api/samples/" + encodeURIComponent(id));
      if (!res.ok) {
        showError("Failed to load sample incident.");
        return;
      }
      const data = await res.json();
      selectedFile = null;
      fileInput.value = "";
      fileMeta.classList.add("hidden");
      logInput.value = data.raw_logs || "";
      serviceInput.value = data.service_hint || "";
      windowSelect.value = "60";
      toast("Loaded generated sample: " + data.title);
    } catch (_err) {
      showError("Failed to connect to backend.");
    }
  }

  async function loadSampleCards() {
    clearEl(samplesGrid);
    try {
      const res = await fetch(getApiBase() + "/api/samples");
      if (!res.ok) return;
      const samples = await res.json();
      samples.forEach(function (s) {
        const card = document.createElement("div");
        card.className = "sample-card";

        const tag = document.createElement("span");
        tag.className = "sample-tag";
        tag.textContent = "Generated sample data · " + String(s.line_count) + " lines";

        const title = document.createElement("h3");
        title.className = "card-title";
        title.textContent = s.title;

        const desc = document.createElement("p");
        desc.className = "card-subtitle";
        desc.textContent = s.description;

        const gt = document.createElement("div");
        gt.className = "muted-meta";
        gt.textContent = "Planted cause: " + s.root_cause_label;

        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn-secondary btn-sm";
        btn.textContent = "Load in Console";
        btn.addEventListener("click", async function () {
          switchView("analyze");
          sampleSelect.value = s.id;
          await loadSampleIntoEditor(s.id);
        });

        card.appendChild(tag);
        card.appendChild(title);
        card.appendChild(desc);
        card.appendChild(gt);
        card.appendChild(btn);
        samplesGrid.appendChild(card);
      });
    } catch (_err) {}
  }

  async function loadHistory() {
    clearEl(historyTbody);
    const params = new URLSearchParams();
    if (historySearch.value.trim()) params.set("q", historySearch.value.trim());
    if (historyStatus.value) params.set("status", historyStatus.value);
    if (historySort.value) params.set("sort", historySort.value);

    try {
      const res = await fetch(getApiBase() + "/api/analyses?" + params.toString());
      if (!res.ok) return;
      const rows = await res.json();
      if (rows.length === 0) {
        const tr = document.createElement("tr");
        const td = document.createElement("td");
        td.colSpan = 7;
        td.textContent = "No saved analyses match your filters.";
        tr.appendChild(td);
        historyTbody.appendChild(tr);
        return;
      }

      rows.forEach(function (r) {
        const tr = document.createElement("tr");

        const tdTime = document.createElement("td");
        tdTime.className = "mono";
        tdTime.textContent = r.created_at;

        const tdSvc = document.createElement("td");
        tdSvc.className = "mono";
        tdSvc.textContent = r.service;

        const tdHyp = document.createElement("td");
        tdHyp.textContent = r.top_hypothesis;

        const tdTok = document.createElement("td");
        tdTok.className = "mono";
        tdTok.textContent = String(r.raw_tokens) + " / " + String(r.condensed_tokens);

        const tdRed = document.createElement("td");
        tdRed.className = "mono";
        tdRed.textContent = String(r.reduction_pct) + "%";

        const tdStatus = document.createElement("td");
        tdStatus.className = "mono";
        tdStatus.textContent = r.status;

        const tdAct = document.createElement("td");
        const viewBtn = document.createElement("button");
        viewBtn.type = "button";
        viewBtn.className = "btn-secondary btn-sm";
        viewBtn.textContent = "View";
        viewBtn.addEventListener("click", async function () {
          const detailRes = await fetch(getApiBase() + "/api/analyses/" + encodeURIComponent(r.id));
          if (detailRes.ok) {
            const detail = await detailRes.json();
            switchView("analyze");
            renderFullResult(detail.result);
          }
        });

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn-link";
        delBtn.textContent = "Delete";
        delBtn.addEventListener("click", async function () {
          await fetch(getApiBase() + "/api/analyses/" + encodeURIComponent(r.id), { method: "DELETE" });
          toast("Deleted analysis " + r.id);
          loadHistory();
        });

        tdAct.appendChild(viewBtn);
        tdAct.appendChild(delBtn);

        tr.appendChild(tdTime);
        tr.appendChild(tdSvc);
        tr.appendChild(tdHyp);
        tr.appendChild(tdTok);
        tr.appendChild(tdRed);
        tr.appendChild(tdStatus);
        tr.appendChild(tdAct);
        historyTbody.appendChild(tr);
      });
    } catch (_err) {}
  }

  async function loadEvaluation() {
    clearEl(evalSummaryBar);
    clearEl(evalTbody);
    try {
      const res = await fetch(getApiBase() + "/api/evaluation");
      if (!res.ok) return;
      const rep = await res.json();
      evalNote.textContent = rep.note || "";

      const summaryItems = [
        { label: "Mean Reduction (X)", value: String(rep.x_mean_reduction_pct) + "%" },
        {
          label: "Top-1 Accuracy (Y / Z)",
          value:
            (rep.y_top1_correct === null ? "Not run" : String(rep.y_top1_correct)) +
            " / " +
            String(rep.z_total_incidents),
        },
        {
          label: "Top-3 Accuracy",
          value:
            (rep.top3_correct === null ? "Not run" : String(rep.top3_correct)) +
            " / " +
            String(rep.z_total_incidents),
        },
        {
          label: "Signal Survived",
          value: String(rep.signal_survived_count) + " / " + String(rep.z_total_incidents),
        },
        { label: "Live Evaluated", value: rep.live_evaluated ? "Yes" : "No" },
      ];
      summaryItems.forEach(function (it) {
        const cell = document.createElement("div");
        cell.className = "stat-cell";
        const lbl = document.createElement("span");
        lbl.className = "stat-lbl";
        lbl.textContent = it.label;
        const val = document.createElement("span");
        val.className = "stat-val";
        val.textContent = it.value;
        cell.appendChild(lbl);
        cell.appendChild(val);
        evalSummaryBar.appendChild(cell);
      });

      (rep.incidents || []).forEach(function (r) {
        const tr = document.createElement("tr");
        const cells = [
          r.id,
          r.planted_cause,
          r.predicted_top_cause,
          r.correct_top1 === null ? "N/A" : r.correct_top1 ? "Yes" : "No",
          r.in_top3 === null ? "N/A" : r.in_top3 ? "Yes" : "No",
          r.signal_survived_compression ? "Yes" : "No",
          String(r.raw_tokens),
          String(r.condensed_tokens),
          String(r.reduction_pct) + "%",
          String(r.latency_ms) + " ms",
        ];
        cells.forEach(function (c, i) {
          const td = document.createElement("td");
          if (i >= 6) td.className = "mono";
          td.textContent = c;
          tr.appendChild(td);
        });
        evalTbody.appendChild(tr);
      });
    } catch (_err) {
      evalNote.textContent = "Could not load evaluation report from backend.";
    }
  }

  async function checkHealth() {
    try {
      const res = await fetch(getApiBase() + "/api/health");
      const data = await res.json();
      providerLabel.textContent =
        "Provider: " + String(data.provider) + " · Model: " + String(data.model);
      healthOutput.textContent = JSON.stringify(data, null, 2);
      healthOutput.classList.remove("hidden");
    } catch (_err) {
      healthOutput.textContent = "Health check failed: backend unreachable.";
      healthOutput.classList.remove("hidden");
    }
  }

  navItems.forEach(function (btn) {
    btn.addEventListener("click", function () {
      switchView(btn.getAttribute("data-view"));
    });
  });

  themeToggleBtn.addEventListener("click", function () {
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    applyTheme(isDark ? "light" : "dark");
  });

  sampleSelect.addEventListener("change", function () {
    loadSampleIntoEditor(sampleSelect.value);
  });

  fileInput.addEventListener("change", function () {
    clearAlerts();
    const f = fileInput.files && fileInput.files[0];
    if (!f) {
      selectedFile = null;
      fileMeta.classList.add("hidden");
      return;
    }
    selectedFile = f;
    fileMeta.textContent =
      "Selected file: " + f.name + " (" + (f.size / 1024).toFixed(1) + " KB)";
    fileMeta.classList.remove("hidden");
  });

  logInput.addEventListener("input", function () {
    if (selectedFile) {
      selectedFile = null;
      fileInput.value = "";
      fileMeta.classList.add("hidden");
    }
  });

  analyzeBtn.addEventListener("click", runAnalyze);
  condenseOnlyBtn.addEventListener("click", runCondensePreview);

  resetBtn.addEventListener("click", function () {
    clearAlerts();
    logInput.value = "";
    selectedFile = null;
    fileInput.value = "";
    fileMeta.classList.add("hidden");
    sampleSelect.value = "";
    serviceInput.value = "payments-api";
    windowSelect.value = "60";
    topNInput.value = "15";
    currentAnalysisId = null;
    resultContent.classList.add("hidden");
    resultActions.classList.add("hidden");
    resultEmpty.classList.remove("hidden");
  });

  expandTimelineBtn.addEventListener("click", function () {
    timelineList.querySelectorAll(".timeline-btn").forEach(function (b) {
      b.setAttribute("aria-expanded", "true");
      b.parentElement.querySelector(".timeline-detail").classList.remove("hidden");
      b.lastChild.textContent = "[-]";
    });
  });

  collapseTimelineBtn.addEventListener("click", function () {
    timelineList.querySelectorAll(".timeline-btn").forEach(function (b) {
      b.setAttribute("aria-expanded", "false");
      b.parentElement.querySelector(".timeline-detail").classList.add("hidden");
      b.lastChild.textContent = "[+]";
    });
  });

  exportJsonBtn.addEventListener("click", function () {
    if (!currentAnalysisId) return;
    window.location.href =
      getApiBase() + "/api/analyses/" + encodeURIComponent(currentAnalysisId) + "/export/json";
  });

  exportCsvBtn.addEventListener("click", function () {
    if (!currentAnalysisId) return;
    window.location.href =
      getApiBase() + "/api/analyses/" + encodeURIComponent(currentAnalysisId) + "/export/csv";
  });

  refreshHistoryBtn.addEventListener("click", loadHistory);
  historySearch.addEventListener("input", loadHistory);
  historyStatus.addEventListener("change", loadHistory);
  historySort.addEventListener("change", loadHistory);
  refreshEvalBtn.addEventListener("click", loadEvaluation);

  saveSettingsBtn.addEventListener("click", function () {
    localStorage.setItem("loglens_api_base", apiBaseInput.value.trim());
    toast("Settings saved.");
    checkHealth();
  });
  checkHealthBtn.addEventListener("click", checkHealth);

  applyTheme(localStorage.getItem("loglens_theme") || "light");
  apiBaseInput.value = getApiBase();
  loadSampleDropdown();
  checkHealth();
})();
