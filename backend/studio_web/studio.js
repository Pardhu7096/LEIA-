const byId = (id) => document.getElementById(id);
const workspace = byId("workspace");
const login = byId("login");
const jobs = byId("jobs");
const details = byId("job-details");
const drafts = byId("draft");
const upload = byId("upload");
const contact = byId("contact");
const marketing = "/staff/marketing";
const csrf = { "X-LEIA-CSRF": "1" };
const pageSize = 20;
let token = null;
let nextPage = null;
let busy = false;

function message(text, isError = false) {
  const notice = byId("notice");
  notice.textContent = text;
  notice.dataset.error = String(isError);
  notice.hidden = !text;
}

async function request(path, options = {}) {
  const headers = new Headers(options.headers);
  if (options.auth !== false && token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(path, { ...options, headers, cache: "no-store" });
  const body = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && options.auth !== false) {
      showLogin();
      throw new Error("Your session expired. Sign in again.");
    }
    throw new Error(typeof body?.detail === "string" ? body.detail : `Request failed (${response.status}).`);
  }
  return body;
}

function postJson(path, data, options = {}) {
  return request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
    ...options,
  });
}

function showLogin() {
  token = null;
  nextPage = null;
  jobs.replaceChildren();
  details.replaceChildren();
  details.hidden = true;
  drafts.options.length = 1;
  drafts.value = "";
  upload.reset();
  contact.reset();
  workspace.hidden = true;
  byId("sign-out").hidden = true;
  login.hidden = false;
}

async function showWorkspace(session) {
  token = session.access_token;
  const user = await request("/auth/staff/me");
  if (user.role !== "admin") {
    await request("/auth/staff/logout", { method: "POST", headers: csrf });
    showLogin();
    throw new Error("A LEIA admin account is required to open Digital Studio.");
  }
  login.hidden = true;
  workspace.hidden = false;
  byId("sign-out").hidden = false;
  await refreshWorkspace();
}

function element(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}

const labelStatus = (status) => status.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
const jobTitle = (job) => job.property_title || "Untitled listing";

async function loadJobs(append = false) {
  const query = new URLSearchParams({ limit: String(pageSize) });
  if (append && nextPage) query.set("before", nextPage);
  const page = await request(`${marketing}/jobs?${query}`);
  if (!append) jobs.replaceChildren();
  for (const job of page) {
    const item = element("li");
    const button = element("button", jobTitle(job));
    button.type = "button";
    button.className = "secondary";
    button.append(element("span", labelStatus(job.status)));
    button.addEventListener("click", () => run(button, async () => {
      await renderJob(await request(`${marketing}/jobs/${encodeURIComponent(job.id)}`));
    }));
    item.append(button);
    jobs.append(item);
  }
  byId("empty").hidden = jobs.children.length > 0;
  nextPage = page.length === pageSize ? page.at(-1).id : null;
  byId("more").hidden = !nextPage;
}

async function reloadJob(jobId) {
  await renderJob(await request(`${marketing}/jobs/${encodeURIComponent(jobId)}`));
  await Promise.all([loadJobs(), loadMetrics()]);
}

function actionButton(label, handler, secondary = false) {
  const button = element("button", label);
  button.type = "button";
  if (secondary) button.className = "secondary";
  button.addEventListener("click", () => run(button, handler));
  return button;
}

async function openLink(render, purpose, card) {
  const link = await postJson(`${marketing}/renders/${encodeURIComponent(render.id)}/link`, { purpose });
  if (purpose === "download") {
    const anchor = element("a");
    anchor.href = link.url;
    anchor.download = link.filename;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    message(`Download started: ${link.filename}. The link expires in ${Math.round(link.ttl_seconds / 60)} minutes.`);
    return;
  }
  card.querySelector("video")?.remove();
  const video = element("video");
  video.controls = true;
  video.playsInline = true;
  video.preload = "metadata";
  video.src = link.url;
  video.className = "preview";
  card.append(video);
  message(`Preview link expires in ${Math.round(link.ttl_seconds / 60)} minutes.`);
}

async function showRenders(job) {
  const renders = await request(`${marketing}/jobs/${encodeURIComponent(job.id)}/renders`);
  const section = element("section");
  section.className = "renders";
  section.append(element("h4", "Renders"));
  if (!renders.length) {
    const note = element("p", ["queued", "processing"].includes(job.status)
      ? "Waiting for the render worker. Refresh in a moment." : "No renders yet.");
    note.className = "muted";
    section.append(note);
  }
  const hasApproved = renders.some((render) => render.review_status === "approved");
  for (const render of renders) {
    const card = element("article");
    card.className = "render";
    const state = render.review_status || render.status;
    const seconds = render.seconds ? ` · ${render.seconds.toFixed(1)} s` : "";
    card.append(element("p", `Attempt ${render.attempt_no} · ${labelStatus(state)}${seconds}`));
    if (render.qc_verdict) {
      const verdict = element("p", render.qc_verdict);
      verdict.className = render.publishable ? "muted" : "warning";
      card.append(verdict);
    }
    if (render.error) card.append(element("p", render.error));
    if (render.review_note) card.append(element("p", `Review note: ${render.review_note}`));
    const actions = element("div");
    actions.className = "actions";
    const available = render.status === "succeeded" && !render.purged
      && ["pending_review", "approved"].includes(render.review_status);
    if (available) {
      actions.append(
        actionButton("Preview", () => openLink(render, "preview", card), true),
        actionButton("Download", () => openLink(render, "download", card), true),
      );
    }
    if (render.review_status === "pending_review" && job.status === "awaiting_review") {
      actions.append(
        actionButton(hasApproved ? "Approve as replacement" : "Approve", async () => {
          if (hasApproved && !window.confirm("Replace the currently approved reel with this one?")) return;
          await postJson(`${marketing}/renders/${encodeURIComponent(render.id)}/approve`,
            { version: job.version, replace: hasApproved });
          message("Reel approved. Posting stays manual.");
          await reloadJob(job.id);
        }),
        actionButton("Reject", () => reject(job, render, false), true),
        actionButton("Reject and regenerate", () => reject(job, render, true), true),
      );
    }
    card.append(actions);
    section.append(card);
  }
  if (job.status === "approved") {
    section.append(actionButton("Regenerate", async () => {
      if (!window.confirm("Render a new version? The approved reel stays available until you approve a replacement.")) return;
      await postJson(`${marketing}/jobs/${encodeURIComponent(job.id)}/regenerate`, { version: job.version });
      await reloadJob(job.id);
    }, true));
  }
  details.append(section);
}

async function reject(job, render, regenerate) {
  const note = window.prompt("Reason for rejecting (optional):", "") ?? null;
  if (note === null) return;
  await postJson(`${marketing}/renders/${encodeURIComponent(render.id)}/reject`,
    { version: job.version, regenerate, note: note.trim() || null });
  message(regenerate ? "Rejected. A new render is queued." : "Render rejected.");
  await reloadJob(job.id);
}

async function loadMetrics() {
  const data = await request(`${marketing}/studio/metrics`);
  const rate = data.renders_7d.failure_rate;
  byId("metrics").textContent = [
    `Queue ${data.queue.queued_due ?? 0}`,
    `Rendering ${data.queue.processing ?? 0}`,
    `Awaiting review ${data.queue.awaiting_review ?? 0}`,
    `Failure rate (7 days) ${rate === null ? "–" : `${Math.round(rate * 100)}%`}`,
    `Narration this month ₹${data.narration_month.estimated_inr}`,
  ].join(" · ");
}

async function showVerification(job) {
  const path = `${marketing}/jobs/${encodeURIComponent(job.id)}/verification`;
  const state = await request(path);
  const section = element("section");
  section.append(element("h4", "Publication check"));
  const status = element("p", state.verified
    ? `Real listing confirmed by ${state.verified_by}. New renders can be published after approval.`
    : `Reels stay internal tests: ${state.problem}.`);
  status.className = state.verified ? "muted" : "warning";
  section.append(status);
  if (state.verified) {
    section.append(actionButton("Withdraw confirmation", async () => {
      if (!window.confirm("Withdraw it? Reels made without the test banner can no longer be opened.")) return;
      await request(path, { method: "DELETE" });
      await reloadJob(job.id);
    }, true));
  } else if (state.can_verify) {
    const form = element("form");
    const boxes = [
      ["property_is_real", "This is a real property, and we may market it."],
      ["media_is_authentic", "The photos and video show this property."],
      ["facts_checked", "I checked the price, area, location and other facts."],
    ].map(([name, text]) => {
      const label = element("label");
      label.className = "check";
      const box = element("input");
      box.type = "checkbox";
      box.name = name;
      box.required = true;
      label.append(box, ` ${text}`);
      form.append(label);
      return box;
    });
    const label = element("label", "How was it checked? ");
    const evidence = element("select");
    evidence.required = true;
    for (const [value, text] of [["", "Choose"], ["site_visit", "Site visit"], ["owner_documents", "Owner documents"],
      ["site_visit_and_documents", "Site visit and documents"]]) {
      const option = element("option", text);
      option.value = value;
      evidence.append(option);
    }
    label.append(evidence);
    const button = element("button", "Confirm real listing");
    form.append(label, button);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      run(button, async () => {
        const body = Object.fromEntries(boxes.map((box) => [box.name, box.checked]));
        await request(path, {
          method: "PUT", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...body, evidence: evidence.value }),
        });
        message("Listing confirmed. Render the reel again to remove the test banner.");
        await reloadJob(job.id);
      });
    });
    section.append(form);
  }
  details.append(section);
}

async function renderJob(job) {
  const snapshot = job.property_snapshot;
  const attached = snapshot.media?.some((file) => file.kind === "walkthrough");
  details.replaceChildren(
    element("h3", jobTitle(job)),
    element("p", `${labelStatus(job.status)} · Listing version ${job.property_version}`),
    element("p", `Walkthrough: ${attached ? "Attached" : "Missing"}`),
    element("p", `Verified agent phone: ${snapshot.agent?.phone || "Missing"}`),
  );
  if (job.last_error) details.append(element("p", job.last_error));
  const action = job.status === "failed" ? "retry"
    : ["queued", "awaiting_review", "approved"].includes(job.status) ? "cancel" : null;
  if (action) {
    const button = element("button", action === "retry" ? "Retry job" : "Cancel job");
    button.type = "button";
    button.addEventListener("click", () => run(button, async () => {
      if (action === "cancel" && !window.confirm("Cancel this marketing job?")) return;
      await postJson(`${marketing}/jobs/${encodeURIComponent(job.id)}/${action}`, { version: job.version });
      await reloadJob(job.id);
    }));
    details.append(button);
  }
  await showVerification(job);
  await showRenders(job);
  details.hidden = false;
}

function syncDraftSelection() {
  upload.querySelector("button").disabled = !drafts.value;
  contact.querySelector("button").disabled = !drafts.value;
}

async function loadDrafts() {
  const selected = drafts.value;
  const properties = await request("/staff/properties");
  drafts.options.length = 1;
  for (const property of properties.filter((item) => item.status === "draft")) {
    const option = element("option", [property.title, property.locality].filter(Boolean).join(" · "));
    option.value = property.id;
    option.dataset.version = property.version;
    drafts.append(option);
  }
  drafts.value = [...drafts.options].some((item) => item.value === selected) ? selected : "";
  syncDraftSelection();
}

async function refreshWorkspace() {
  details.hidden = true;
  await Promise.all([loadJobs(), loadDrafts(), loadMetrics()]);
}

async function run(button, work) {
  if (busy) return;
  busy = true;
  workspace.inert = true;
  button.disabled = true;
  message("");
  try {
    await work();
  } catch (error) {
    message(error.message, true);
  } finally {
    busy = false;
    workspace.inert = false;
    button.disabled = false;
    syncDraftSelection();
  }
}

byId("sign-in").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const values = new FormData(form);
  void run(form.querySelector("button"), async () => {
    try {
      const session = await postJson("/auth/staff/login",
        { email: values.get("email"), password: values.get("password") }, { auth: false });
      await showWorkspace(session);
    } finally {
      form.reset();
    }
  });
});
byId("sign-out").addEventListener("click", (event) => run(event.currentTarget, async () => {
  await request("/auth/staff/logout", { method: "POST", headers: csrf });
  showLogin();
}));
byId("refresh").addEventListener("click", (event) => run(event.currentTarget, refreshWorkspace));
byId("more").addEventListener("click", (event) => run(event.currentTarget, () => loadJobs(true)));
drafts.addEventListener("change", () => {
  contact.reset();
  upload.reset();
  syncDraftSelection();
});

upload.addEventListener("submit", (event) => {
  event.preventDefault();
  const draft = drafts.selectedOptions[0];
  const file = new FormData(upload).get("walkthrough");
  void run(upload.querySelector("button"), async () => {
    if (!draft?.value || !file?.size) throw new Error("Choose a draft and an MP4 file.");
    if (file.size > 100 * 1024 * 1024) throw new Error("Choose an MP4 under 100 MiB.");
    const query = new URLSearchParams({ version: draft.dataset.version });
    const saved = await request(`${marketing}/properties/${encodeURIComponent(draft.value)}/walkthrough?${query}`, {
      method: "PUT", headers: { "Content-Type": "video/mp4" }, body: file,
    });
    draft.dataset.version = saved.version;
    upload.reset();
    message("Walkthrough uploaded.");
  });
});

contact.addEventListener("submit", (event) => {
  event.preventDefault();
  const draftId = drafts.value;
  const values = new FormData(contact);
  void run(contact.querySelector("button"), async () => {
    if (!draftId || !values.has("confirmed")) throw new Error("Choose the listing and confirm the agent’s consent.");
    // The staff list returns summaries without the owner, so read the draft itself.
    const { created_by: agent } = await request(`/staff/properties/${encodeURIComponent(draftId)}`);
    if (!agent) throw new Error("This listing has no owning agent.");
    await request(`${marketing}/agents/${encodeURIComponent(agent)}/verified-contact`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ phone: values.get("phone").trim() }),
    });
    contact.reset();
    message("Verified agent phone saved.");
  });
});

async function showEnvironment() {
  const banner = byId("environment");
  try {
    const { environment, label } = await request(`${marketing}/studio/environment`, { auth: false });
    banner.textContent = label;
    banner.dataset.environment = environment;
    banner.hidden = false;
    if (environment !== "production") document.title = `[${environment.toUpperCase()}] LEIA Digital Studio`;
  } catch {
    banner.textContent = "Environment unknown. Check which server this is before reviewing.";
    banner.dataset.environment = "unlabelled";
    banner.hidden = false;
  }
}

void showEnvironment();
showLogin();
