"use strict";
const sessionToken = "__TERRAMIND_LOCAL_TOKEN__";
const q = (id) => document.getElementById(id);
let plan = null,
  report = null,
  review = null,
  busy = false;
function text(id, value) {
  q(id).textContent = value == null ? "" : String(value);
}
function status(message, error = false) {
  text("status", message);
  q("status").className = error ? "error" : "";
}
function buttons() {
  q("plan").disabled = busy;
  q("run").disabled =
    busy || !plan || !plan.plan.native_plan || !q("approval").checked;
  q("replay").disabled = busy || !report;
  q("review").disabled = busy || !report || !q("review-consent").checked;
}
function list(id, entries) {
  const el = q(id);
  el.replaceChildren();
  for (const [k, v] of entries) {
    let dt = document.createElement("dt"),
      dd = document.createElement("dd");
    dt.textContent = k;
    dd.textContent = v ?? "—";
    el.append(dt, dd);
  }
}
async function api(path, data) {
  const resp = await fetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-TerraMind-Token": sessionToken,
    },
    body: JSON.stringify(data),
  });
  const result = await resp.json();
  if (!resp.ok) throw new Error(result.error || "Request failed");
  return result;
}
async function operate(message, fn) {
  if (busy) return;
  busy = true;
  buttons();
  status(message);
  try {
    await fn();
  } catch (e) {
    status(e.message, true);
  } finally {
    busy = false;
    buttons();
  }
}
q("approval").addEventListener("change", buttons);
q("review-consent").addEventListener("change", buttons);
q("plan").onclick = () => {
  if (!q("consent").checked) {
    status(
      "Confirm the question is public before sharing it with Gemini.",
      true,
    );
    return;
  }
  operate("Waiting for Gemini to interpret the question…", async () => {
    plan = null;
    report = null;
    clearReview();
    q("review-card").hidden = true;
    q("proposal").hidden = true;
    q("result").hidden = true;
    q("approval").checked = false;
    plan = await api("/api/plan", {
      question: q("question").value,
      public_question: true,
    });
    const p = plan.plan,
      g = p.gemini.proposal;
    text(
      "model",
      (p.gemini.served_model ||
        p.gemini.requested_model + " (served version unavailable)") +
        " · untested",
    );
    list("details", [
      ["Route", g.route],
      ["Native question", p.native_question || p.question],
      ["Proposed hypothesis", g.hypothesis],
      ["Expected direction", g.direction],
      ["Clarification", g.clarification],
      ["Frozen plan SHA-256", plan.plan_sha256],
      ["Native plan", p.native_plan],
    ]);
    q("proposal").hidden = false;
    status(
      p.native_plan
        ? "Plan frozen. Review it before running."
        : "No experiment is available for this proposal.",
    );
  });
};
function render() {
  const r = report.report,
    s = r.native_summary;
  text("verdict", r.verdict.replaceAll("_", " "));
  text("limits", r.scope + " " + s.scope);
  const metrics = q("metrics");
  metrics.replaceChildren();
  const a = (s.association || [])[0];
  let entries = [];
  if (a)
    entries = [
      ["Training pairs", a.training_pairs],
      ["Selected lag (days)", a.selected_lag],
      ["Calibration ρ", a.calibration?.scores?.[a.selected_lag]],
      ["Holdout ρ", a.holdout?.scores?.[a.selected_lag]],
      ["Holdout control margin", a.holdout?.control_margin],
    ];
  else if (s.planned_source_jobs != null)
    entries = [
      ["Planned sources", s.planned_source_jobs],
      ["Replayed receipts", s.replayed_source_receipts],
      ["Unarchived sources", s.unarchived_source_jobs],
    ];
  for (const [k, v] of entries) {
    let box = document.createElement("div");
    box.className = "metric";
    const b = document.createElement("b");
    b.textContent =
      v == null
        ? "Not scored"
        : typeof v === "string" && !Number.isNaN(Number(v))
          ? Number(v).toFixed(3)
          : String(v);
    const caption = document.createElement("span");
    caption.textContent = k;
    box.append(b, caption);
    metrics.append(box);
  }
  list("evidence", [
    ["Plan", r.plan],
    ["Native report", r.native_report],
    ["Report SHA-256", report.report_sha256],
    ["Acquisition", r.acquisition_mode],
    ["Scientific discovery", r.scientific_discovery],
  ]);
  text("raw", JSON.stringify(s, null, 2));
  q("result").hidden = false;
  q("review-card").hidden = false;
}
q("run").onclick = () =>
  operate(
    "Acquiring verified sources, screening a frozen candidate and replaying the report. This can take several minutes…",
    async () => {
      clearReview();
      report = await api("/api/run", {
        address: plan.plan_sha256,
        confirmed: q("approval").checked,
      });
      render();
      status("Native report replayed successfully.");
      q("result").scrollIntoView({ behavior: "smooth" });
    },
  );
q("replay").onclick = () =>
  operate(
    "Replaying archived evidence without Gemini or new downloads…",
    async () => {
      const r = await api("/api/replay", { address: report.report_sha256 });
      report.report = r.report;
      render();
      status("Exact report reproduced.");
    },
  );
function clearReview() {
  review = null;
  q("review-consent").checked = false;
  q("review-result").hidden = true;
}
q("review").onclick = () =>
  operate("Gemini is reviewing the replayed evidence…", async () => {
    review = await api("/api/review", {
      address: report.report_sha256,
      public_evidence: q("review-consent").checked,
    });
    const r = review.review,
      p = r.gemini.proposal;
    text("review-model", r.gemini.served_model || r.gemini.requested_model);
    list(
      "review-comments",
      p.observations.map((row) => [
        row.evidence_id + ": " + JSON.stringify(r.packet.facts[row.evidence_id]),
        row.comment,
      ]),
    );
    text("followup", "Suggested follow-up: " + p.followup.replaceAll("_", " "));
    text("review-scope", r.scope);
    list("review-evidence", [
      ["Reviewed report", r.report],
      ["Review SHA-256", review.review_sha256],
    ]);
    q("review-result").hidden = false;
    status("Gemini review received; native evidence verdict unchanged.");
    q("review-card").scrollIntoView({ behavior: "smooth" });
  });
q("download").onclick = () => {
  if (!report) return;
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(review ? { ...report, evidence_review: review } : report, null, 2)], { type: "application/json" }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = "terramind-" + report.report_sha256.slice(0, 12) + ".json";
  a.click();
  URL.revokeObjectURL(url);
};
buttons();
