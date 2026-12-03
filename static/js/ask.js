import { $, $$, api, busy, confirmBox, el, icon, toast, verdictChip } from "./core.js";

const thread = $("#thread"), form = $("#ask"), input = $("#question");
const state = JSON.parse($("#chat-data").textContent);

/** Small safe subset of Markdown: paragraphs, bullets, **bold** and [1] citations. */
function inline(text, sources) {
  return text.split(/(\*\*.+?\*\*|\[\d+\])/g).filter(Boolean).map((part) => {
    if (part.startsWith("**") && part.length > 4) return el("strong", {}, inline(part.slice(2, -2), sources));
    const source = /^\[\d+\]$/.test(part) && sources.find((s) => s.number === +part.slice(1, -1));
    return source ? el("a.cite", { href: source.url, target: "_blank", rel: "noopener", title: source.title }, String(source.number)) : part;
  });
}
function prose(text, sources) {
  const out = el("div.prose");
  let list = null;
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) { list = null; continue; }
    const bullet = line.match(/^(?:[-*•]|\d+\.)\s+(.*)/);
    if (bullet) {
      if (!list) out.append(list = el("ul"));
      list.append(el("li", {}, inline(bullet[1], sources)));
    } else {
      list = null;
      out.append(line.startsWith("#") ? el("h3", {}, inline(line.replace(/^#+\s*/, ""), sources)) : el("p", {}, inline(line, sources)));
    }
  }
  return out;
}

function question(text) { thread.append(el("div.mine", {}, text)); }

function reply(m, last) {
  const line = el("div.verify-line");
  if (m.report) watch(line, m.report);
  else line.append(el("button.btn", { type: "button", onclick: (e) => verify(e.currentTarget, line, m.id) }, icon("graph"), "Verify this answer"));
  thread.append(el("article.reply", {}, prose(m.answer, m.sources),
    m.caveat && el("p.notice", {}, icon("alert"), el("span", {}, inline(m.caveat, m.sources))),
    line,
    el("ul.refs", { "aria-label": "Sources" }, m.sources.map((s) => el("li", {}, el("a", { href: s.url, target: "_blank", rel: "noopener" },
      el("span.cite", {}, String(s.number)), el("b", {}, s.title), el("small", {}, [s.domain, s.published_on].filter(Boolean).join(", ")))))),
    last && m.followups?.length > 0 && el("div.follow", {}, m.followups.map((f) => el("button.btn", { type: "button", onclick: () => ask(f) }, f)))));
}

async function verify(button, line, id) {
  busy(button, true);
  try { watch(line, await api(`/api/messages/${id}/verify`)); }
  catch (error) { toast(error.message, "error"); busy(button, false); }
}

async function watch(line, report) {
  line.replaceChildren(el("span.thinking", {}, dots(), "Checking each claim in this answer"), el("a", { href: report.url }, "Watch"));
  for (;;) {
    let s;
    try { s = await api(`/api/reports/${report.id}/status`, { method: "GET" }); }
    catch { return line.replaceChildren(el("span.muted", {}, "The verification report was deleted.")); }
    if (s.status === "done") return line.replaceChildren(verdictChip(s.verdict), el("a.btn", { href: report.url }, icon("graph"), "See the evidence"));
    if (s.status === "failed") return line.replaceChildren(el("span.soft", {}, s.error), el("a", { href: report.url }, "Open"));
    await new Promise((r) => setTimeout(r, 2000));
  }
}

const dots = () => el("span.pulse", { "aria-hidden": "true" }, el("i"), el("i"), el("i"));

async function ask(text) {
  const button = $(".btn.primary", form);
  if (button.disabled || text.trim().length < 3) return;
  $("#starters")?.remove();
  $$(".follow", thread).forEach((n) => n.remove());
  question(text);
  const waiting = el("div.thinking", {}, dots(), "Searching the web and reading sources");
  thread.append(waiting);
  input.value = "";
  resize();
  waiting.scrollIntoView({ block: "center", behavior: "smooth" });
  busy(button, true);
  try {
    const data = await api("/api/ask", { json: { question: text, conversation: state.id, verify: $("#auto").checked } });
    waiting.remove();
    if (!state.id) {
      state.id = data.conversation;
      history.replaceState(null, "", data.url);
      $("#chat-title").textContent = data.title;
      $("#chat-title").classList.add("small-title");
      $("#chat-pdf").href = `${data.url}/pdf`;
      $("#chat-pdf").hidden = $("#chat-new").hidden = false;
      input.placeholder = "Ask a follow-up";
    }
    reply({ ...data, id: data.message }, true);
    thread.lastChild.scrollIntoView({ block: "start", behavior: "smooth" });
  } catch (error) {
    waiting.remove();
    thread.lastChild.remove();
    input.value = text;
    resize();
    toast(error.message, "error");
  } finally {
    busy(button, false);
    input.focus({ preventScroll: true });
  }
}

function resize() { input.style.height = "auto"; input.style.height = `${input.scrollHeight}px`; }
input.addEventListener("input", resize);
input.addEventListener("keydown", (event) => { if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); form.requestSubmit(); } });
form.addEventListener("submit", (event) => { event.preventDefault(); ask(input.value); });
$("#starters")?.addEventListener("click", (event) => { const b = event.target.closest("button"); if (b) ask(b.textContent); });

const panel = $("#history"), toggle = $(".history-toggle");
toggle.addEventListener("click", (event) => { event.stopPropagation(); toggle.setAttribute("aria-expanded", panel.classList.toggle("open")); });
document.addEventListener("click", (event) => { if (!panel.contains(event.target)) panel.classList.remove("open"); });
panel.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-delete]");
  if (!button || !(await confirmBox("Delete this conversation?", "Its questions and answers will be removed. Saved reports are kept.", "Delete"))) return;
  try {
    const data = await api(button.dataset.delete, { method: "DELETE" });
    if (state.id && button.dataset.delete.endsWith(state.id)) location.href = data.url;
    else button.closest("li").remove();
  } catch (error) { toast(error.message, "error"); }
});

state.messages.forEach((m, i) => (m.role === "user" ? question(m.answer) : reply(m, i === state.messages.length - 1)));
resize();
