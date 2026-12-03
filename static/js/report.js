import { $, $$, VERDICTS, api, busy, confirmBox, el, icon, svg, toast, verdictChip } from "./core.js";
import { EvidenceGraph } from "./graph.js";

const page = $("#report"), id = page.dataset.id;
const STANCES = [["contradicts", "Contradicts"], ["supports", "Supports"], ["inconclusive", "Inconclusive"], ["unclassified", "Cited, not classified"]];
const LEVELS = { high: ["High confidence", 3], moderate: ["Moderate confidence", 2], low: ["Low confidence", 1], none: ["Not enough evidence", 0] };
const NATURE = { genuine: "Sources disagree", context: "Different context, not a contradiction", unresolved: "Possible disagreement" };

/* ---------- actions available in every state ---------- */
$("#delete")?.addEventListener("click", async () => {
  if (!(await confirmBox("Delete this report?", "The report and its evidence will be permanently removed.", "Delete"))) return;
  try { location.href = (await api(`/api/reports/${id}`, { method: "DELETE" })).url; } catch (error) { toast(error.message, "error"); }
});
$("#retry")?.addEventListener("click", async (event) => {
  busy(event.currentTarget, true);
  try { await api(`/api/reports/${id}/retry`); location.reload(); } catch (error) { toast(error.message, "error"); busy($("#retry"), false); }
});

/* ---------- running ---------- */
const live = $("#live");
if (live) follow();
async function follow() {
  const order = $$("[data-stage]", live).map((n) => n.dataset.stage);
  for (;;) {
    let s;
    try { s = await api(`/api/reports/${id}/status`, { method: "GET" }); } catch { await new Promise((r) => setTimeout(r, 3000)); continue; }
    if (s.status === "done" || s.status === "failed") return location.reload();
    const p = s.progress || {}, now = order.indexOf(p.stage);
    $$("[data-stage]", live).forEach((n, i) => { n.classList.toggle("done", i < now); n.classList.toggle("now", i === now); });
    const total = p.claims?.length || 0;
    $("[data-stage=retrieve] small", live).textContent = total ? `${p.searched} of ${total} claims` : "";
    $("[data-stage=classify] small", live).textContent = p.sources ? `${p.classified} of ${total} claims, ${p.sources} sources` : "";
    const list = $("#found");
    (p.claims || []).slice(list.children.length).forEach((text) => list.append(el("li", {}, text)));
    list.hidden = !list.children.length;
    await new Promise((r) => setTimeout(r, 1200));
  }
}

/* ---------- finished report ---------- */
const raw = $("#report-data");
if (raw) ready(JSON.parse(raw.textContent));

function ready(data) {
  const sources = new Map(data.sources.map((s) => [s.number, s]));

  /** Turn [S3] into a link to the source. */
  const cited = (text) => (text || "").split(/(\[S\d+\])/g).filter(Boolean).map((part) => {
    const s = part.match(/^\[S(\d+)\]$/) && sources.get(+part.slice(2, -1));
    return s ? el("a.cite", { href: s.url, target: "_blank", rel: "noopener", title: `${s.domain}: ${s.title}` }, `S${s.number}`) : part;
  });
  const meter = (level) => el("span.meter", {}, el("span", { "aria-hidden": "true" }, [1, 2, 3].map((n) => el(n <= LEVELS[level][1] ? "i.on" : "i"))), LEVELS[level][0]);
  const factors = (list) => el("ul.factors", {}, list.map((f) => el("li", {}, el(`b.${f.effect > 0 ? "up" : f.effect < 0 ? "down" : "flat"}`, {}, f.effect > 0 ? `+${f.effect}` : f.effect < 0 ? `−${-f.effect}` : "0"), el("span", {}, el("strong", {}, f.label), ` ${f.detail}`))));
  const more = (title, ...content) => el("details.more", {}, el("summary", {}, title, icon("down")), ...content);
  const sourceLine = (s) => el("a.source-link", { href: s.url, target: "_blank", rel: "noopener" }, el("span", {}, s.title), icon("link"));
  const dated = (s) => (s.date ? `${s.date} (${s.date_basis})` : "No date found");

  function evidenceView(e) {
    const s = sources.get(e.source);
    return el(`article.evidence.${e.stance}`, {},
      el("header", {}, el("span.cite", {}, `S${s.number}`), el("strong", {}, s.domain), el("span.muted.small", {}, [s.type !== "website" && s.type, s.date].filter(Boolean).join(", "))),
      e.quote && el("blockquote", {}, e.quote), e.reason && el("p.soft", {}, e.reason), sourceLine(s));
  }
  function conflictView(claim, c) {
    const side = (eid) => {
      const e = claim.evidence.find((x) => x.id === eid), s = sources.get(e.source);
      return el(`div.${e.stance}`, {}, el("strong", {}, e.value || (e.stance === "supports" ? "Supports the claim" : "Contradicts the claim")), el("span", {}, `${s.domain}${s.date ? `, ${s.date}` : ""}`), e.context && el("small.muted", {}, e.context));
    };
    return el(`div.versus.${c.nature}`, {}, el("h3", {}, icon("alert"), NATURE[c.nature]), el("div.sides", {}, side(c.a), side(c.b)), c.explanation && el("p.soft", {}, cited(c.explanation.replace(/\bS(\d+)\b/g, "[S$1]"))));
  }
  const decided = (c) => [
    c.factors.length > 0 && more("Why this confidence", factors(c.factors), el("p.muted.small", {}, "A checklist of the evidence found, not a probability.")),
    c.trace.length > 0 && more("How the verdict was reached", el("ol.trace", {}, c.trace.map((t) => el("li", {}, el("strong", {}, `${t.step}: ${t.result}`), el("span.soft", {}, t.detail))))),
    more("What was searched", el("ul.searched", {}, c.queries.map((q) => el("li", {}, q)))),
  ];

  /* graph and inspector */
  const inspector = $("#inspector"), picker = $("#picker");
  const overview = () => inspector.replaceChildren(el("h2", {}, "Reading the graph"), el("ul.key", {},
    [["supports", "Supports the claim"], ["contradicts", "Contradicts the claim"], ["inconclusive", "On topic, but settles nothing"]].map(([c, t]) => el("li", {}, el(`i.${c}`), t)),
    el("li", {}, el("i.repeat"), "Repeats the same material, counted once"), el("li", {}, el("i.conflict"), "Sources that disagree")),
  el("p.muted", {}, "Larger circles are stronger evidence. Select a claim to open it."));
  function inspect(target, focus) {
    $$("button", picker).forEach((b) => b.setAttribute("aria-pressed", String(+b.value === focus)));
    if (!target) return overview();
    const { claim, evidence: e, conflict } = target;
    if (conflict) return inspector.replaceChildren(conflictView(claim, conflict));
    if (e) {
      const s = sources.get(e.source);
      return inspector.replaceChildren(
        el("div.row", {}, el(`span.chip.${e.stance}`, {}, STANCES.find(([k]) => k === e.stance)[1].toUpperCase()), e.stance !== "unclassified" && el("span.soft.small", {}, `${e.quality} evidence`)),
        el("h2", {}, s.domain), sourceLine(s), e.quote && el("blockquote", {}, e.quote), e.reason && el("p", {}, e.reason),
        el("dl.facts", {}, e.value && el("div", {}, el("dt", {}, "States"), el("dd", {}, e.value)), e.context && el("div", {}, el("dt", {}, "Scope"), el("dd", {}, e.context)), el("div", {}, el("dt", {}, "Published"), el("dd", {}, dated(s)))),
        e.factors.length > 0 && more("Why it was rated this way", factors(e.factors)), e.passage && more("Passage that was read", el("p.passage", {}, e.passage)));
    }
    inspector.replaceChildren(el("div.row", {}, verdictChip(claim.verdict), !data.imported && meter(claim.confidence)), el("h2", {}, claim.text), el("p", {}, cited(claim.explanation)),
      ...[claim.correction && el("p.fix", {}, el("strong", {}, "Correction "), claim.correction), claim.uncertainty && el("p.muted.small", {}, claim.uncertainty), ...decided(claim)].filter(Boolean));
  }
  if (data.claims.length) {
    const graph = new EvidenceGraph($("#stage"), data, inspect);
    if (data.claims.length > 1) picker.append(el("button", { type: "button", value: "0", onclick: () => graph.show(0) }, "All claims"));
    data.claims.forEach((c) => picker.append(el(`button.${VERDICTS[c.verdict].css}`, { type: "button", value: c.n, title: c.text, onclick: () => graph.show(c.n) }, el("i"), `Claim ${c.n}`)));
    graph.layout(false);
    inspect(data.claims.length === 1 ? { claim: data.claims[0] } : null, graph.focus);
    page.addEventListener("open-claim", (event) => { tab("graph"); graph.show(event.detail); $("#stage").scrollIntoView({ block: "nearest", behavior: "smooth" }); });
  }

  /* claims */
  $("#claims").replaceChildren(
    ...data.internal_conflicts.map((c) => el("div.notice", {}, icon("alert"), el("span", {}, `Claims ${c.first} and ${c.second} contradict each other. ${c.explanation}`))),
    ...data.claims.map((c) => {
      const groups = STANCES.map(([key, label]) => [label, c.evidence.filter((e) => e.stance === key), key]).filter(([, list]) => list.length);
      return el("details.claim", { id: `claim-${c.n}`, open: data.claims.length === 1 },
        el("summary", {}, el("span.claim-n.num", {}, String(c.n)), el("span.claim-text", {}, c.text), verdictChip(c.verdict), icon("down")),
        el("div.claim-body", {},
          el("div.claim-lead", {}, el("p", {}, cited(c.explanation)), c.correction && el("p.fix", {}, el("strong", {}, "Correction "), c.correction), c.uncertainty && el("p.muted", {}, c.uncertainty),
            el("div.row", {}, !data.imported && meter(c.confidence), c.entities.length > 0 && el("span.entities", {}, c.entities.map((x) => el("span", { title: x.type }, x.name))))),
          c.conflicts.map((x) => conflictView(c, x)),
          el("div.columns", {}, groups.map(([label, list, key]) => el("section", {}, el("h3", {}, el(`span.swatch.${key}`), ` ${label} (${list.length})`), list.map(evidenceView)))),
          !data.imported && el("div.decided", {}, decided(c))));
    }));

  /* source comparison */
  const cell = (s, c) => {
    const e = c.evidence.find((x) => x.source === s.number);
    return el("td", {}, e && el(`span.dot.${e.stance}.q-${e.quality}`, { title: `${e.stance}${e.value ? `: ${e.value}` : ""}`, role: "img", "aria-label": `${e.stance}, ${e.quality}` }, icon({ supports: "check", contradicts: "x" }[e.stance] || "question")));
  };
  $("#sources").replaceChildren(el("div.scroll", { tabindex: "0", role: "region", "aria-label": "Source comparison" }, el("table", {},
    el("thead", {}, el("tr", {}, el("th", {}, "Source"), data.claims.map((c) => el("th", { title: c.text }, `Claim ${c.n}`)), el("th", {}, "Published"))),
    el("tbody", {}, data.sources.map((s) => el("tr", {}, el("th", { scope: "row" }, el("span.cite", {}, `S${s.number}`), el("a", { href: s.url, target: "_blank", rel: "noopener" }, s.title), el("small.muted", {}, s.type === "website" ? s.domain : `${s.domain}, ${s.type}`)),
      data.claims.map((c) => cell(s, c)), el("td.num.soft", {}, s.date || "Unknown")))))));

  /* submitted text */
  const text = $("#text");
  const open = (n) => page.dispatchEvent(new CustomEvent("open-claim", { detail: n }));
  if (data.kind === "pdf") showPages(text, open);
  else {
    const spans = data.claims.filter((c) => c.span).sort((a, b) => a.span[0] - b.span[0] || b.span[1] - a.span[1]);
    const original = el("div.document"), chars = data.text;
    let at = 0;
    spans.forEach((c, i) => {
      const from = Math.max(at, c.span[0]);
      if (c.span[1] <= from) return;      // already covered by a wider highlight
      original.append(chars.slice(at, from), el(`mark.${VERDICTS[c.verdict].css}`, { role: "button", tabindex: "0", title: `${c.verdict}: ${c.text}`, onclick: () => open(c.n), onkeydown: (e) => { if (e.key === "Enter") open(c.n); } }, chars.slice(from, c.span[1])));
      at = c.span[1];
    });
    original.append(chars.slice(at));
    const panels = [el("section", {}, el("div.panel-head", {}, el("h2", {}, "Submitted text")), original)];
    if (data.corrected) {
      const fixed = data.corrected.filter(([op]) => op !== "-").map(([, t]) => t).join("");
      panels.push(el("section", {}, el("div.panel-head", {}, el("h2", {}, "Corrected version"), el("button.btn.quiet", { type: "button", onclick: () => copy(fixed) }, icon("copy"), "Copy")),
        el("div.document", {}, data.corrected.map(([op, t]) => (op === "=" ? t : el(op === "-" ? "del" : "ins", {}, t))))));
    }
    text.classList.toggle("split", panels.length > 1);
    text.replaceChildren(...panels);
  }

  /* tabs */
  const tabs = $$("[role=tab]", page);
  function tab(name) {
    tabs.forEach((t) => {
      const on = t.dataset.tab === name;
      t.setAttribute("aria-selected", on);
      t.tabIndex = on ? 0 : -1;
      document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
    });
    history.replaceState(null, "", name === "graph" ? location.pathname : `#${name}`);
  }
  tabs.forEach((t, i) => {
    t.addEventListener("click", () => tab(t.dataset.tab));
    t.addEventListener("keydown", (event) => {
      const next = { ArrowRight: i + 1, ArrowLeft: i - 1 }[event.key];
      if (next === undefined) return;
      const target = tabs[(next + tabs.length) % tabs.length];
      target.focus();
      tab(target.dataset.tab);
    });
  });
  if (tabs.some((t) => `#${t.dataset.tab}` === location.hash)) tab(location.hash.slice(1));
  $("#copy").addEventListener("click", () => copy(JSON.parse($("#report-markdown").textContent)));
}

async function copy(value) {
  try { await navigator.clipboard.writeText(value); toast("Copied"); } catch { toast("Your browser blocked copying.", "error"); }
}

/** PDF pages with each checked claim outlined where it appears. */
async function showPages(box, open) {
  let pages;
  try { ({ pages } = await api(`/api/reports/${id}/pages`, { method: "GET" })); } catch (error) { box.replaceChildren(el("p.notice.error", {}, error.message)); return; }
  const marked = pages.filter((p) => p.marks.length);
  const draw = (list) => list.map((p) => el("figure.pdf-page", {},
    el("div", {}, el("img", { src: `/reports/${id}/pages/${p.number}`, loading: "lazy", width: Math.round(p.width), height: Math.round(p.height), alt: `Page ${p.number}` }),
      svg("svg", { viewBox: `0 0 ${p.width} ${p.height}` }, ...p.marks.map((m) => {
        const rect = svg("rect", { class: `mark ${VERDICTS[m.verdict].css}`, x: m.x - 1, y: m.y - 1, width: m.w + 2, height: m.h + 2, rx: 2 }, svg("title", {}, `Claim ${m.claim}: ${m.verdict}`));
        rect.addEventListener("click", () => open(m.claim));
        return rect;
      }))), el("figcaption.muted", {}, `Page ${p.number}`)));
  const grid = el("div.pdf-pages", {}, draw(marked.length ? marked : pages));
  const all = marked.length > 0 && marked.length < pages.length && el("button.btn", { type: "button", onclick: () => { grid.replaceChildren(...draw(pages)); all.remove(); } }, `Show all ${pages.length} pages`);
  box.replaceChildren(...[!marked.length && el("p.notice", {}, icon("alert"), el("span", {}, "The claims could not be matched to exact positions, usually because the pages are scanned images.")), grid, all].filter(Boolean));
}
