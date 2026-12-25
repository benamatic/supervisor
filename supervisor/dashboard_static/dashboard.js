"use strict";

const $ = (id) => document.getElementById(id);
const formatNumber = (value) =>
  typeof value === "number" && Number.isFinite(value)
    ? value.toLocaleString(undefined, { maximumFractionDigits: 1 })
    : "—";
const pct = (value) => (value == null ? "—" : `${formatNumber(value)}%`);
const duration = (seconds) =>
  seconds == null
    ? "—"
    : seconds >= 3600
      ? `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`
      : seconds >= 60
        ? `${Math.floor(seconds / 60)}m ${Math.floor(seconds % 60)}s`
        : `${Math.floor(seconds)}s`;
const title = (s) =>
  String(s || "unavailable")
    .replaceAll("_", " ")
    .replace(/^./, (ch) => ch.toUpperCase());
const dateTime = (s) =>
  s && Number.isFinite(Date.parse(s))
    ? new Date(s).toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "—";
const tones = {
  delivered: "success",
  accepted: "success",
  pass: "success",
  active: "active",
  executing: "active",
  validating: "active",
  assigned: "active",
  running: "active",
  in_progress: "active",
  prepared: "active",
  blocked: "warning",
  awaiting_verification: "warning",
  paused: "warning",
  failed: "danger",
  regressed: "danger",
  fail: "danger",
  quarantined: "danger",
  interrupted: "warning",
  superseded: "muted-status",
  transferred: "muted-status",
};
const labels = {
  accepted: "Successful",
  in_progress: "In progress",
  awaiting_verification: "Awaiting verification",
  no_work: "Waiting for work",
  transferred: "Transferred proposal",
  quarantined: "Quarantined",
  validating: "Verifying",
};
let data = null;
let currentSection = "overview";
let loading = false;
const chartJobs = [];

function el(tag, cls, content) {
  const element = document.createElement(tag);
  if (cls) element.className = cls;
  if (content != null) element.textContent = String(content);
  return element;
}
function chip(state) {
  return el(
    "span",
    `chip ${tones[state] || "neutral"}`,
    labels[state] || title(state),
  );
}
function empty(message) {
  return el("div", "empty", message);
}
function put(id, children) {
  $(id).replaceChildren(...children);
}
function metric(label, value, detail, accent = false) {
  const card = el("article", `metric${accent ? " accent" : ""}`);
  card.append(
    el("div", "metric-label", label),
    el("div", "metric-value", value),
    el("div", "metric-detail", detail),
  );
  return card;
}
function panel(heading, subtitle) {
  const card = el("article", "panel");
  const head = el("div", "panel-head"),
    labels = el("div");
  labels.append(el("h3", null, heading), el("p", null, subtitle));
  head.append(labels);
  card.append(head);
  return card;
}
function progress(value, cls = "") {
  const bar = el("progress", `progress ${cls}`);
  bar.max = 100;
  bar.value = value == null ? 0 : Math.max(0, Math.min(100, value));
  bar.setAttribute(
    "aria-label",
    value == null ? "Progress unavailable" : `${value}% complete`,
  );
  return bar;
}
function contentDetails(key, heading, subtitle, state, build) {
  const card = el("details", "panel details-panel");
  card.dataset.key = key;
  const summary = el("summary"),
    label = el("div", "detail-title", heading);
  if (subtitle) label.append(el("small", null, subtitle));
  summary.append(label);
  if (state) summary.append(chip(state));
  card.append(summary);
  const body = el("div", "detail-body");
  build(body);
  card.append(body);
  return card;
}
function table(headers, values) {
  if (!values.length) return empty("No recorded entries.");
  const wrap = el("div", "table-wrap"),
    t = el("table"),
    thead = el("thead"),
    header = el("tr");
  headers.forEach((h) => header.append(el("th", null, h)));
  thead.append(header);
  t.append(thead);
  const tbody = el("tbody");
  values.forEach((items) => {
    const row = el("tr");
    items.forEach((item) => {
      const td = el("td");
      if (item instanceof Node) td.append(item);
      else td.textContent = item ?? "—";
      row.append(td);
    });
    tbody.append(row);
  });
  t.append(tbody);
  wrap.append(t);
  return wrap;
}
function meta(parent, pairs) {
  const row = el("div", "detail-meta");
  pairs.forEach(([label, value]) => {
    const cell = el("div", null, label);
    cell.append(el("strong", null, value ?? "—"));
    row.append(cell);
  });
  parent.append(row);
}
function requirementTable(requirements) {
  return table(
    ["Requirement", "Acceptance criterion", "State"],
    requirements.map((r) => [r.id, r.text || "—", chip(r.status)]),
  );
}
function sprintLink(s) {
  const link = el("a", null, "Evidence summary ↗");
  link.href = `/api/evidence/${encodeURIComponent(s.id)}`;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

function overview() {
  const m = data.metrics,
    f = formatNumber,
    t = m.tokens;
  put("overview-metrics", [
    metric(
      "Project completion",
      pct(m.completion),
      `${f(m.delivered)} of ${f(m.requirements)} verified requirements`,
      true,
    ),
    metric(
      "Current cycle",
      f(m.sprint),
      `${f(m.completed_sprints)} completed sprints`,
    ),
    metric(
      "Requirements",
      f(m.requirements),
      `${f(m.pending)} pending · ${f(m.blocked)} blocked`,
    ),
    metric(
      "Active assignments",
      f(m.active_assignments),
      `${title(data.status)} supervisor`,
    ),
    metric(
      "Completed tasks",
      f(m.completed_tasks),
      `${f(m.remaining_tasks)} remaining of ${f(m.tasks)}`,
    ),
    metric(
      "Test pass rate",
      pct(m.test_rate),
      `${f(m.test_passed)} passed · ${f(m.test_failed)} failed command runs ? latest 200 cycles`,
      true,
    ),
    metric(
      "Regressed requirements",
      f(m.regressed),
      "Current canonical ledger",
    ),
    metric(
      "Engineering velocity",
      m.velocity == null ? "—" : `${f(m.velocity)}/d`,
      "Distinct accepted tasks per recorded day",
    ),
    metric(
      "Integration attempts",
      f(m.integration),
      `${f(m.break_fix)} break-fix attempts`,
    ),
    metric(
      "Observed operating time",
      duration(m.operating_seconds),
      "Union of recorded active intervals",
    ),
    metric("Model calls", f(m.model_calls), "Lifecycle launches"),
    metric(
      "Reported tokens",
      t.input_tokens == null && t.output_tokens == null
        ? "—"
        : f((t.input_tokens || 0) + (t.output_tokens || 0)),
      `${f(t.input_tokens)} input · ${f(t.output_tokens)} output · ${f(t.cached_input_tokens)} cached`,
    ),
  ]);
  const delivery = el("div");
  const top = el("div", "delivery-top");
  top.append(
    el("div", "delivery-number", pct(m.completion)),
    el(
      "div",
      "delivery-label",
      `${f(m.delivered)} delivered of ${f(m.requirements)} active requirements`,
    ),
  );
  delivery.append(top, progress(m.completion));
  const legend = el("div", "legend-grid");
  [
    ["Delivered", m.delivered, "success"],
    ["Pending", m.pending, "neutral"],
    ["Blocked", m.blocked, "warning"],
    ["Regressed", m.regressed, "danger"],
    [
      "Superseded",
      data.requirements.filter((r) => r.status === "superseded").length,
      "muted-status",
    ],
  ].forEach(([name, v, tone]) => {
    const cell = el("div", "legend-cell");
    cell.append(
      el("span", `dot ${tone}`),
      el("span", null, name),
      el("strong", null, f(v)),
    );
    legend.append(cell);
  });
  delivery.append(legend);
  put("delivery-content", [delivery]);
  const workload = el("div");
  const total = m.integration == null || m.break_fix == null ? null : m.integration + m.break_fix;
  [
    ["Integration", m.integration, "integration"],
    ["Break-fix", m.break_fix, "break-fix"],
  ].forEach(([name, v, cls]) => {
    const row = el("div", "workload-row");
    row.append(el("span", null, name), el("strong", null, f(v)));
    workload.append(row, progress(total ? (100 * v) / total : null, cls));
  });
  workload.append(
    el(
      "p",
      "muted",
      `${f(total)} classified attempts · ${f(m.repairs_accepted)} successful repairs`,
    ),
  );
  put("workload-content", [workload]);
  put("recent-sprints", [
    table(
      ["Cycle", "Task", "Status", "Duration"],
      data.sprints
        .slice(0, 5)
        .map((s) => [
          s.id.split("-")[1],
          s.task || "—",
          chip(s.status),
          duration(s.seconds),
        ]),
    ),
  ]);
  put(
    "recent-roles",
    data.roles.map((r) => {
      const row = el("div", "list-row"),
        name = el("div");
      name.append(el("strong", null, r.name));
      if (r.assignments.length)
        name.append(el("small", null, r.assignments.join(", ")));
      row.append(name, chip(r.status));
      return row;
    }),
  );
}

function roadmap() {
  const items = [];
  if (data.milestones.length) {
    const active = data.milestones.find(
      (m) =>
        m.tasks.some((id) =>
          data.tasks.some((t) => t.id === id && t.status === "in_progress"),
        ) ||
        m.requirements.some((id) =>
          data.requirements.some(
            (r) => r.id === id && r.status === "in_progress",
          ),
        ),
    );
    const info = panel(
      "Approved roadmap",
      active
        ? `Current phase: ${active.title}`
        : "Current phase is unavailable without an active mapped milestone.",
    );
    info.append(
      el(
        "p",
        "muted",
        "Milestone progress is available when the approved roadmap explicitly references requirement or task IDs.",
      ),
    );
    items.push(info);
    data.milestones.forEach((m, i) =>
      items.push(
        contentDetails(
          `milestone-${i}`,
          m.title,
          m.percent == null
            ? "No explicit requirement mapping"
            : `${pct(m.percent)} verified`,
          m.blocked
            ? "blocked"
            : m.percent === 100
              ? "delivered"
              : m.percent == null
                ? null
                : "pending",
          (body) => {
            if (m.percent != null) body.append(progress(m.percent));
            body.append(
              requirementTable(
                data.requirements.filter((r) => m.requirements.includes(r.id)),
              ),
            );
            if (m.tasks.length)
              body.append(el("p", null, `Tasks: ${m.tasks.join(", ")}`));
          },
        ),
      ),
    );
  } else items.push(empty("No approved roadmap is recorded for this profile."));
  items.push(el("h3", "section-subtitle", "Feature work and deliverables"));
  data.tasks.forEach((t) =>
    items.push(
      contentDetails(
        `task-${t.id}`,
        t.title || t.id,
        `${t.id} · ${title(t.queue)}`,
        t.status,
        (body) => {
          const selected = data.requirements.filter((r) =>
            t.requirements.includes(r.id),
          );
          const c = selected.filter((r) => r.status === "delivered").length;
          meta(body, [
            ["Requirements", `${c}/${selected.length} verified`],
            [
              "Dependencies",
              t.dependencies.length
                ? t.dependencies.join(", ")
                : "None recorded",
            ],
            ["Blocker", t.blocker || "None recorded"],
          ]);
          body.append(
            progress(selected.length ? (100 * c) / selected.length : null),
            requirementTable(selected),
          );
        },
      ),
    ),
  );
  if (!data.tasks.length) items.push(empty("No planned engineering tasks."));
  put("roadmap-content", items);
}

function sprints() {
  const filter = $("sprint-filter").value;
  const filtered = data.sprints.filter(
    (s) =>
      filter === "all" ||
      s.status === filter ||
      (filter === "active" &&
        ["assigned", "executing", "validating", "prepared"].includes(
          s.status,
        )) ||
      (filter === "failed" &&
        ["failed", "blocked", "quarantined"].includes(s.status)),
  );
  const items = filtered.map((s) =>
    contentDetails(
      `sprint-${s.id}`,
      s.objective || s.task || s.id,
      `${s.id} · ${dateTime(s.started)}`,
      s.status,
      (body) => {
        meta(body, [
          ["Task", s.task || "—"],
          ["Queue", title(s.queue)],
          ["Duration", duration(s.seconds)],
          ["QA", s.qa ? title(s.qa) : "—"],
          ["Model calls", formatNumber(s.model_calls)],
          ["Failed checks", formatNumber(s.checks_failed)],
          ["Blocker", s.blocker || (s.blocked ? "Recorded" : "None recorded")],
        ]);
        if (s.proposal)
          body.append(el("p", "muted", `Engineering proposal: ${s.proposal}`));
        body.append(
          el("p", "detail-label", "Assigned requirements"),
          el("p", null, s.requirements.join(", ") || "Unavailable"),
        );
        if (s.verified_requirements.length)
          body.append(
            el("p", "detail-label", "Verified deliverables"),
            el("p", null, s.verified_requirements.join(", ")),
          );
        body.append(
          table(
            ["Role", "Phase", "Status", "Elapsed"],
            s.contributions.map((p) => [
              p.role,
              p.phase,
              p.active
                ? chip("active")
                : p.finished
                  ? "Finished"
                  : "Unresolved",
              duration(p.seconds),
            ]),
          ),
          sprintLink(s),
        );
      },
    ),
  );
  put(
    "sprints-content",
    items.length ? items : [empty("No sprints match this view.")],
  );
}

function activity() {
  put(
    "activity-content",
    data.roles.map((r) => {
      const card = panel(
        r.name,
        r.name === "Supervisor"
          ? "Control-plane state"
          : "Recorded lifecycle activity",
      );
      card.classList.add("role-card");
      card.append(chip(r.status));
      const info = el("dl", "role-meta");
      [
        ["Assignment", r.assignments.join(", ") || "—"],
        ["Elapsed", duration(r.seconds)],
        ["Last recorded task", r.last?.task || "—"],
        ["Last phase", r.last?.phase || "—"],
        ["Requested model", r.last?.requested_model || "—"],
        ["Reasoning effort", r.last?.reasoning_effort ? title(r.last.reasoning_effort) : "—"],
        ["Reported model", r.last?.observed_model || "—"],
        ["Last finished", dateTime(r.last?.finished)],
        [
          "Last sprint result",
          r.last?.sprint_status ? title(r.last.sprint_status) : "—",
        ],
      ].forEach(([k, v]) => {
        const field = el("div");
        field.append(el("dt", null, k), el("dd", null, v));
        info.append(field);
      });
      card.append(info);
      return card;
    }),
  );
}

function quality() {
  const m = data.metrics,
    f = formatNumber;
  put("quality-metrics", [
    metric(
      "Observed test success",
      pct(m.test_rate),
      `${f(m.test_passed)} passed · ${f(m.test_failed)} failed test check runs`,
      true,
    ),
    metric("Protected assertions", f(m.assertions_passed), `${f(m.assertions_failed)} failed reported assertions`),
    metric("Regressed requirements", f(m.regressed), "Canonical ledger"),
    metric(
      "Candidate regressions",
      f(m.candidate_regressions),
      "Failures of previously delivered criteria",
    ),
    metric(
      "Accepted repairs",
      f(m.repairs_accepted),
      "Verified break-fix sprints",
    ),
    metric(
      "Candidate rejections",
      f(m.rejected_sprints),
      "Failed or blocked attempts",
    ),
    metric("Retry rate", pct(m.retry_rate), "Tasks retried after failure"),
    metric(
      "First-pass acceptance",
      pct(m.first_pass_rate),
      "Among tasks with accepted attempts",
    ),
    metric(
      "Task acceptance",
      pct(m.acceptance_rate),
      "Accepted revisions / observed behavioral revisions",
    ),
  ]);
  const items = [];
  if (data.native_qa) {
    const n = data.native_qa;
    const native = panel("Native QA", "Recorded capability and checkpoint evidence");
    native.append(table(["Measure", "Observed"], [
      ["Registered platforms", n.capabilities.join(", ") || "None"],
      ["Unavailable setup", n.unavailable.join(", ") || "None recorded"],
      ["Checkpoint", n.recorded_checkpoint?.candidate_id || "None"],
      ["Required checks", n.required.map(x => x.platform + ": " + x.id).join(" | ") || "None"],
      ["Latest checks", n.checks.map(x => x.id + ": " + x.status + (x.reused ? " (reused)" : "")).join(" | ") || "No recorded results"],
        ["Applicable / selected / executed / reused", n.counts ? [n.counts.applicable_count, n.counts.selected_count, n.counts.executed_count, n.counts.reused_count].join(" / ") : "No recorded counts"],
        ["Setup seconds", Object.entries(n.setup_seconds || {}).map(([k,v]) => k + ": " + v).join(" | ") || "None recorded"],
        ["Interaction seconds", n.checks.filter(x => !x.reused && x.timings?.interaction_seconds != null).map(x => x.id + ": " + x.timings.interaction_seconds).join(" | ") || "None recorded"],
      ["Active resources", n.leases.map(x => x.platform + ": " + x.state + " (" + x.memory_mb + " MB)").join(" | ") || "None"],
    ]));
    items.push(native);
  }
  if (data.change_qa) {
    const c = data.change_qa;
    const impact = panel("Change-aware verification", "Latest accepted candidate");
    impact.append(table(["Measure", "Observed"], [
      ["Impacted requirements", c.impacted.join(", ") || "None"],
      ["Fresh protected checks", f(c.executed)],
      ["Carried-forward checks", f(c.reused)],
      ["Fallback", c.fallback || "None"],
      ["Check decisions", c.checks.map(x => `#${x.index}: ${x.status} (${x.reasons.join(", ")})`).join(" | ")]
    ]));
    items.push(impact);
  }
  if (data.independent_qa) {
    const q = data.independent_qa;
    const audit = panel("Independent QA", "Checkpoint oversight · protected checks are reported separately");
    audit.append(table(["Measure", "Observed"], [
      ["Active assignment", q.active?.task_id || "None"],
      ["Last audited checkpoint", q.last_review?.checkpoint?.candidate_id || "None"],
      ["Last completed review", q.last_completed_review
        ? `${dateTime(q.last_completed_review.at)} · ${title(q.last_completed_review.status)}` : "None"],
      ["Last review", dateTime(q.last_review?.at)],
      ["Sprints awaiting audit", f(q.coverage_lag)],
      ["Active development since review", duration(q.active_seconds_since_review)],
      ["Time since review", duration(q.seconds_since_review)],
      ["Findings by severity", Object.entries(q.findings_by_severity).map(([k, v]) => `${k}: ${f(v)}`).join(" · ")],
      ["Finding status", Object.entries(q.finding_statuses).map(([k, v]) => `${k}: ${f(v)}`).join(" · ")],
      ["QA break-fix assignments", f(q.break_fix_assignments)],
      ["QA model calls", f(q.model_calls)],
      ["Diagnostic probes", (q.diagnostics?.probes || []).map(p => p.requirement_id + ": " + p.command_id).join(", ") || "None"],
      ["Requested expansion", Object.keys(q.diagnostics?.expansions || {}).join(", ") || "None"],
      ["QA tokens", Object.entries(q.tokens).map(([k, v]) => `${title(k)}: ${f(v)}`).join(" · ")],
      ["QA operating time", duration(q.operating_seconds)],
      ["Release readiness", q.release_ready ? "Final review applicable" : "Final review required or findings outstanding"],
    ]));
    items.push(audit);
  }
  const classifications = Object.entries(m.rejection_classes || {});
  if (classifications.length) {
    const outcomes = panel("Rejection classifications", "All recorded rejections");
    outcomes.append(table(["Classification", "Count"], classifications.map(([key, value]) => [key, f(value)])));
    items.push(outcomes);
  }
  const resources = Object.entries(m.resources || {});
  if (resources.length) {
    const panelResources = panel("Resource measurements", "All cycles with recorded measurements");
    panelResources.append(table(["Measurement", "Total"], resources.map(([key, value]) => [key, f(value)])));
    items.push(panelResources);
  }
  if (m.repair_streak >= 3)
    items.push(
      el(
        "div",
        "callout",
        `${m.repair_streak} terminal break-fix attempts since the last first-time integration acceptance. Review feature delivery and the regression floor.`,
      ),
    );
  const failed = panel(
    "Failed checks and rejections",
    "Recent recorded sprints with failed checks or blocked acceptance",
  );
  failed.append(
    table(
      [
        "Sprint",
        "Task",
        "State",
        "Failed checks",
        "Unpassed protected assertions",
        "Evidence",
      ],
      data.sprints
        .filter(
          (s) =>
            s.checks_failed > 0 ||
            ["failed", "blocked", "quarantined"].includes(s.status),
        )
        .map((s) => [
          s.id,
          s.task || "—",
          chip(s.status),
          formatNumber(s.checks_failed),
          s.failed_assertions?.join(", ") || "—",
          sprintLink(s),
        ]),
    ),
  );
  items.push(failed);
  const defects = panel("Outstanding defects", "Unaccepted break-fix tasks");
  defects.append(
    table(
      ["Task", "Description", "State"],
      data.tasks
        .filter((t) => t.queue === "break-fix" && t.status !== "delivered")
        .map((t) => [t.id, t.title || "—", chip(t.status)]),
    ),
  );
  items.push(defects);
  const floor = panel(
    "Protected requirements",
    "Current requirement verification state",
  );
  floor.append(requirementTable(data.requirements));
  items.push(floor);
  const promotion = panel("Promotion history", "Accepted lifecycle attempts");
  promotion.append(
    table(
      ["Sprint", "Task", "Accepted at", "Evidence"],
      data.sprints
        .filter((s) => s.status === "accepted")
        .map((s) => [s.id, s.task || "—", dateTime(s.finished), sprintLink(s)]),
    ),
  );
  items.push(promotion);
  put("quality-content", items);
}

function checklist() {
  const filter = $("requirement-filter").value;
  const list = data.requirements.filter(
    (r) => filter === "all" || r.status === filter,
  );
  put(
    "requirements-content",
    list.length
      ? list.map((r) =>
          contentDetails(`req-${r.id}`, r.id, r.text, r.status, (body) => {
            meta(body, [
              ["Version", r.version || "—"],
              ["Linked tasks", r.tasks.join(", ") || "None recorded"],
              ["Invariant", r.invariant ? "Yes" : "No"],
            ]);
            body.append(
              el(
                "p",
                "requirement-text",
                r.text || "Acceptance criterion unavailable",
              ),
            );
            body.append(el("p", "detail-label", "Protected assertions"));
            if (r.protected_tests?.length) {
              const tests = el("ul");
              r.protected_tests.forEach(test => tests.append(el("li", null, test)));
              body.append(tests);
            } else body.append(el("p", "muted", "No explicit protected test identity recorded."));
            if (r.status === "delivered")
              body.append(
                el("p", "muted", "Verified against the recorded checkpoint."),
              );
          }),
        )
      : [empty("No requirements match this view.")],
  );
}

function chart(
  heading,
  subtitle,
  points,
  key,
  color,
  formatter = formatNumber,
  ceiling = null,
  bar = false,
) {
  const card = panel(heading, subtitle);
  card.classList.add("chart");
  const samples = points.map((p) => ({ label: p.label, value: p[key] })),
    available = samples.filter((p) => p.value != null);
  card.append(
    el(
      "div",
      "chart-value",
      available.length ? formatter(available.at(-1).value) : "—",
    ),
  );
  if (!available.length) {
    card.append(empty("Not enough recorded evidence."));
    return card;
  }
  const canvas = el("canvas");
  canvas.setAttribute("role", "img");
  canvas.setAttribute(
    "aria-label",
    `${heading}: ${available.length} observations, latest ${formatter(available.at(-1).value)}`,
  );
  card.append(canvas);
  card.append(
    el(
      "div",
      "chart-note",
      `${available.length} observed sprint values · gaps indicate unavailable evidence`,
    ),
  );
  const detail = el("details", "chart-note"),
    summary = el("summary", null, "View recorded values");
  detail.append(
    summary,
    table(
      ["Cycle", "Value"],
      samples
        .slice(-25)
        .map((p) => [p.label, p.value == null ? "—" : formatter(p.value)]),
    ),
  );
  card.append(detail);
  chartJobs.push(() =>
    drawChart(canvas, samples, color, formatter, ceiling, bar),
  );
  return card;
}
function drawChart(canvas, points, color, formatter, ceiling, bar) {
  if (!canvas.isConnected || canvas.clientWidth === 0) return;
  const width = canvas.clientWidth,
    height = 170,
    ratio = Math.min(2, window.devicePixelRatio || 1);
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  const pad = { left: 46, right: 12, top: 10, bottom: 25 },
    w = Math.max(1, width - pad.left - pad.right),
    h = height - pad.top - pad.bottom;
  const max =
    ceiling ||
    Math.max(1, ...points.filter((p) => p.value != null).map((p) => p.value));
  const y = (v) => pad.top + h * (1 - v / max),
    x = (i) =>
      pad.left +
      (points.length === 1 ? w / 2 : (w * i) / Math.max(1, points.length - 1));
  ctx.font = "10px Segoe UI, sans-serif";
  ctx.textAlign = "right";
  ctx.fillStyle = "#718096";
  for (let i = 0; i <= 4; i++) {
    const v = (max * i) / 4,
      yy = y(v);
    ctx.strokeStyle = "#e8edf3";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(pad.left, yy);
    ctx.lineTo(width - pad.right, yy);
    ctx.stroke();
    ctx.fillText(formatter(v), pad.left - 6, yy + 3);
  }
  ctx.strokeStyle = color;
  ctx.fillStyle = color;
  ctx.lineWidth = 2;
  let previous = null;
  points.forEach((p, i) => {
    if (p.value == null) {
      previous = null;
      return;
    }
    const xx = x(i),
      yy = y(p.value);
    if (bar) {
      const bw = Math.max(
        2,
        Math.min(14, (w / Math.max(1, points.length)) * 0.6),
      );
      ctx.fillRect(xx - bw / 2, yy, bw, Math.max(1, y(0) - yy));
    } else {
      if (previous) {
        ctx.beginPath();
        ctx.moveTo(...previous);
        ctx.lineTo(xx, yy);
        ctx.stroke();
      }
      ctx.beginPath();
      ctx.arc(xx, yy, 3, 0, Math.PI * 2);
      ctx.fill();
      previous = [xx, yy];
    }
  });
  ctx.textAlign = "center";
  ctx.fillStyle = "#718096";
  const step = Math.max(1, Math.ceil(points.length / 5));
  points.forEach((p, i) => {
    if (i % step === 0 || i === points.length - 1)
      ctx.fillText(p.label.replace(/^0+(?=\d)/, ""), x(i), height - 6);
  });
}
function analytics() {
  chartJobs.length = 0;
  const total = data.metrics.requirements;
  const h = data.history.map((p, i, all) => ({
    ...p,
      burndown: p.verified == null || total == null ? null : Math.max(0, total - p.verified),
    velocity:
      p.accepted == null
        ? null
        : all.slice(Math.max(0, i - 4), i + 1).filter((v) => v.accepted === 1)
            .length,
    integration: p.queue == null ? null : p.queue === "integration" ? 1 : 0,
    break_fix: p.queue == null ? null : p.queue === "break-fix" ? 1 : 0,
    acceptance:
      p.accepted == null
        ? null
        : (all
            .slice(0, i + 1)
            .filter((v) => v.accepted != null)
            .reduce((s, v) => s + v.accepted, 0) *
            100) /
          all.slice(0, i + 1).filter((v) => v.accepted != null).length,
  }));
  const teal = "#0b9182",
    blue = "#3479b6",
    amber = "#cf943e",
    red = "#c45f61";
  put("analytics-content", [
    chart(
      "Requirements completion",
      "Verified IDs matching current scope at accepted checkpoints",
      h,
      "verified",
      teal,
      formatNumber,
      total || null,
    ),
    chart(
      "Project burndown",
      "Current-scope requirements remaining at accepted checkpoints",
      h,
      "burndown",
      blue,
      formatNumber,
      total || null,
    ),
    chart(
      "Engineering velocity",
      "Accepted sprints within the last five recorded attempts",
      h,
      "velocity",
      teal,
      formatNumber,
      5,
      true,
    ),
    chart(
      "Integration workload",
      "Recorded integration attempts by cycle",
      h,
      "integration",
      blue,
      formatNumber,
      1,
      true,
    ),
    chart(
      "Break-fix workload",
      "Recorded break-fix attempts by cycle",
      h,
      "break_fix",
      amber,
      formatNumber,
      1,
      true,
    ),
    chart(
      "Test success rate",
      "Passed / completed test and protected checks by sprint",
      h,
      "test_rate",
      teal,
      pct,
      100,
    ),
    chart(
      "Candidate regression trend",
      "Failed criteria previously observed as delivered",
      h,
      "regressions",
      red,
      formatNumber,
      null,
      true,
    ),
    chart(
      "Sprint duration",
      "Elapsed terminal attempt time",
      h,
      "seconds",
      blue,
      duration,
      null,
      true,
    ),
    chart(
      "Token consumption",
      "Reported input plus output tokens per attempt",
      h,
      "tokens",
      blue,
      (v) =>
        v == null
          ? "—"
          : new Intl.NumberFormat(undefined, {
              notation: "compact",
              maximumFractionDigits: 1,
            }).format(v),
      null,
      true,
    ),
    chart(
      "Task acceptance trend",
      "Cumulative accepted / accepted or failed attempts",
      h,
      "acceptance",
      teal,
      pct,
      100,
    ),
  ]);
  requestAnimationFrame(() => chartJobs.forEach((draw) => draw()));
}

let agentSettings = null;
let settingsBusy = false;
let settingsRows = [];

function presetControls(preset, label) {
  const modelLabel = el("label", "settings-field");
  modelLabel.append(el("span", null, "Model"));
  const model = el("input");
  model.type = "text";
  model.setAttribute("list", "agent-models");
  model.setAttribute("aria-label", label + " model");
  model.required = true;
  model.maxLength = 128;
  model.pattern = "[a-zA-Z0-9][a-zA-Z0-9_.:\\-]{0,127}";
  model.value = preset.model;
  modelLabel.append(model);
  const effortLabel = el("label", "settings-field");
  effortLabel.append(el("span", null, "Reasoning effort"));
  const effort = el("select");
  effort.setAttribute("aria-label", label + " reasoning effort");
  for (const value of agentSettings.efforts) {
    const option = el("option", null, title(value));
    option.value = value;
    effort.append(option);
  }
  effort.value = preset.reasoning_effort;
  effortLabel.append(effort);
  return {
    model, effort, fields: [modelLabel, effortLabel],
    value: () => ({model: model.value.trim(), reasoning_effort: effort.value}),
  };
}

function renderAgentSettings(settings) {
  const models = el("datalist");
  models.id = "agent-models";
  for (const value of agentSettings.models) {
    const option = el("option");
    option.value = value;
    models.append(option);
  }
  const defaultRow = el("div", "settings-row settings-default");
  const defaultHeading = el("div");
  defaultHeading.append(el("h3", null, "Default preset"), el("p", "muted", "Applies to every area using the default."));
  const defaults = presetControls(settings.default, "Default");
  defaultRow.append(defaultHeading, ...defaults.fields);
  settingsRows = [{controls: defaults}];
  const rows = [models, defaultRow, el("h3", "settings-subheading", "Agent areas")];
  for (const area of agentSettings.areas) {
    const row = el("div", "settings-row");
    const heading = el("div");
    heading.append(el("strong", null, area.name));
    const inheritLabel = el("label", "settings-inherit");
    const inherit = el("input");
    inherit.type = "checkbox";
    inherit.checked = !settings.areas[area.id];
    inheritLabel.append(inherit, "Use default preset");
    heading.append(inheritLabel);
    const controls = presetControls(settings.areas[area.id] || settings.default, area.name);
    function syncDefault() {
      controls.model.disabled = controls.effort.disabled = inherit.checked;
      if (inherit.checked) {
        controls.model.value = defaults.model.value;
        controls.effort.value = defaults.effort.value;
      }
    }
    inherit.addEventListener("change", syncDefault);
    defaults.model.addEventListener("input", syncDefault);
    defaults.effort.addEventListener("change", syncDefault);
    syncDefault();
    row.append(heading, ...controls.fields);
    rows.push(row);
    settingsRows.push({area: area.id, inherit, controls});
  }
  rows.push(el("p", "muted settings-help", "Choose a suggested model or enter a Codex model ID. Available models and efforts depend on your Codex account and CLI."));
  put("agent-settings-content", rows);
}

function settingsStatus(message, error = false) {
  $("settings-status").textContent = message;
  $("settings-status").classList.toggle("settings-error", error);
}

function setSettingsBusy(busy) {
  settingsBusy = busy;
  $("reload-settings").disabled = busy;
  $("save-settings").disabled = busy || !agentSettings;
  $("reset-settings").disabled = busy || !agentSettings;
  $("agent-settings-content").inert = busy;
}

async function loadAgentSettings() {
  if (settingsBusy) return;
  setSettingsBusy(true);
  settingsStatus("Loading presets…");
  try {
    const response = await fetch("/api/agent-settings", {cache: "no-store"});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    agentSettings = result;
    renderAgentSettings(result.settings);
    settingsStatus("");
  } catch (error) {
    settingsStatus(error.message || "Unable to load presets.", true);
  } finally {
    setSettingsBusy(false);
  }
}

async function saveAgentSettings() {
  if (settingsBusy || !agentSettings) return;
  const settings = {default: settingsRows[0].controls.value(), areas: {}};
  for (const row of settingsRows) {
    if (row.inherit?.checked) continue;
    if (!row.controls.model.reportValidity()) return;
    if (row.area) settings.areas[row.area] = row.controls.value();
  }
  setSettingsBusy(true);
  settingsStatus("Saving…");
  try {
    const response = await fetch("/api/agent-settings", {
      method: "PUT",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({settings, revision: agentSettings.revision}),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    agentSettings = result;
    renderAgentSettings(result.settings);
    settingsStatus("Saved. New agent sessions will use these presets.");
  } catch (error) {
    settingsStatus(error.message || "Unable to save presets.", true);
  } finally {
    setSettingsBusy(false);
  }
}

const renderers = {
  overview,
  roadmap,
  sprints,
  activity,
  quality,
  analytics,
  checklist,
  settings: () => {},
};
function renderSection() {
  if (currentSection === "settings" || !data?.available) return;
  const section = $(currentSection),
    opened = new Set(
      [...section.querySelectorAll("details[open][data-key]")].map(
        (e) => e.dataset.key,
      ),
    );
  renderers[currentSection]();
  section.querySelectorAll("details[data-key]").forEach((e) => {
    if (opened.has(e.dataset.key)) e.open = true;
  });
}
function navigate(section) {
  if (!renderers[section]) return;
  currentSection = section;
  document.querySelectorAll(".page-section").forEach((p) => {
    p.hidden = p.id !== section;
  });
  document.querySelectorAll(".nav-button").forEach((b) => {
    b.classList.toggle("selected", b.dataset.section === section);
    if (b.dataset.section === section) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  $("breadcrumb").textContent = document
    .querySelector(`[data-section="${section}"]`)
    .textContent.trim()
    .replace(/^\S+\s/, "");
  renderSection();
  if (section === "settings" && !agentSettings) loadAgentSettings();
}
function showState(view) {
  data = view;
  const live = view.available && !view.stale;
  $("side-dot").className = `connection-dot ${live ? "live" : "stale"}`;
  $("refresh-dot").className = `connection-dot ${live ? "live" : "stale"}`;
  $("side-status").textContent = live ? "Connected" : "Waiting / stale";
  $("refresh-status").textContent = view.observed_at
    ? `${view.stale ? "Last read" : "Updated"} ${new Date(view.observed_at).toLocaleTimeString()}`
    : "Waiting for records";
  $("notice").hidden =
    !view.notice && !view.reconciliation_required && !view.history_truncated;
  $("notice").textContent =
    view.notice ||
    (view.reconciliation_required
      ? "Supervisor requires reconciliation. Previously verified delivery may need review."
      : "Historical evidence view is limited to the latest 200 attempts.");
  if (!view.available) {
    put("overview-metrics", [empty("No verified state available yet.")]);
    return;
  }
  $("project-name").textContent = view.project;
  $("checkpoint").textContent = view.checkpoint
    ? `Checkpoint ${view.checkpoint}`
    : "Checkpoint unavailable";
  $("project-status").replaceWith(chip(view.status));
  document.querySelector(".project-header > .chip").id = "project-status";
  renderSection();
}
async function refresh() {
  if (loading) return;
  loading = true;
  $("refresh-button").disabled = true;
  try {
    const response = await fetch("/api/snapshot", { cache: "no-store" });
    if (!response.ok) throw new Error();
    showState(await response.json());
  } catch {
    showState(
      data
        ? {
            ...data,
            stale: true,
            notice:
              "Dashboard connection unavailable. Showing the last recorded snapshot.",
          }
        : {
            available: false,
            stale: true,
            notice: "Dashboard connection unavailable. Retrying automatically.",
          },
    );
  } finally {
    loading = false;
    $("refresh-button").disabled = false;
  }
}
document
  .querySelectorAll("[data-section]")
  .forEach((b) =>
    b.addEventListener("click", () => navigate(b.dataset.section)),
  );
document
  .querySelectorAll("[data-go]")
  .forEach((b) => b.addEventListener("click", () => navigate(b.dataset.go)));
$("sprint-filter").addEventListener("change", renderSection);
$("requirement-filter").addEventListener("change", renderSection);
$("refresh-button").addEventListener("click", refresh);
$("reload-settings").addEventListener("click", loadAgentSettings);
$("save-settings").addEventListener("click", saveAgentSettings);
$("reset-settings").addEventListener("click", () => {
  renderAgentSettings({default: agentSettings.recommended, areas: {}});
  settingsStatus("Defaults restored. Save to apply them.");
});
window.addEventListener("resize", () => {
  if (currentSection === "analytics") chartJobs.forEach((draw) => draw());
});
refresh();
setInterval(refresh, 5000);
