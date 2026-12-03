// Claim-to-evidence graph. Every node is a stored piece of evidence.
// Overview: each claim with its sources in orbit. Focus: one claim, sources laid out by stance.
import { $$, VERDICTS, el, icon, svg } from "./core.js";

const STANCE = { supports: "supports", contradicts: "contradicts", inconclusive: "is inconclusive on", unclassified: "was cited for" };
const SIZE = { strong: 34, fair: 29, weak: 24 };
const CARD_H = 64;

export class EvidenceGraph {
  constructor(stage, data, onSelect) {
    Object.assign(this, { stage, data, onSelect, focus: data.claims.length === 1 ? 1 : 0, nodes: new Map() });
    this.links = svg("svg", { class: "links", "aria-hidden": "true" });
    stage.append(this.links);
    this.source = new Map(data.sources.map((s) => [s.number, s]));
    for (const claim of data.claims) this.build(claim);
    new ResizeObserver(() => { if (stage.clientWidth !== this.width) this.layout(false); }).observe(stage);
  }

  build(claim) {
    const meta = VERDICTS[claim.verdict];
    const core = el(`button.core.${meta.css}`, { type: "button", "data-level": claim.confidence, "aria-label": `Claim ${claim.n}: ${claim.text}. ${claim.verdict}`,
      onclick: () => this.select({ claim }) }, icon(meta.icon), claim.conflicts.length > 0 && el("span.badge", { title: "Sources disagree" }, "≠"));
    const caption = el("div.caption", { onclick: () => this.select({ claim }) }, claim.text);
    const evidence = claim.evidence.map((e) => {
      const s = this.source.get(e.source);
      return el(`button.ev.${e.stance}.q-${e.quality}`, { type: "button", "data-source": e.source, "data-group": e.group,
        "aria-label": `${s.domain} ${STANCE[e.stance]} claim ${claim.n}`, onclick: () => this.select({ claim, evidence: e }),
        onpointerenter: () => this.twin(e.source, true), onpointerleave: () => this.twin(e.source, false) },
      el("b", {}, String(e.source)), el("span.body", {}, el("strong", {}, s.domain), el("span", {}, e.value || e.quote || e.reason || s.title)));
    });
    const conflicts = claim.conflicts.map((conflict) => {
      const [a, b] = [conflict.a, conflict.b].map((id) => claim.evidence.find((e) => e.id === id));
      const label = a.value && b.value && a.value !== b.value ? `${a.value} ≠ ${b.value}` : `S${a.source} ≠ S${b.source}`;
      return el(`button.clash.${conflict.nature}`, { type: "button", onclick: () => this.select({ claim, conflict }) }, el("span", {}, label));
    });
    this.stage.append(core, caption, ...evidence, ...conflicts);
    this.nodes.set(claim.n, { claim, core, caption, evidence, conflicts });
  }

  /** Light up the same source wherever it appears. */
  twin(number, on) {
    const same = $$(`.ev[data-source="${number}"]`, this.stage);
    if (same.length > 1) same.forEach((n) => n.classList.toggle("twin", on));
  }

  select(target) {
    if (!this.focus && target.claim) this.show(target.claim.n, true);
    $$(".selected", this.stage).forEach((n) => n.classList.remove("selected"));
    const set = this.nodes.get(target.claim.n);
    if (target.evidence) set.evidence[target.claim.evidence.indexOf(target.evidence)].classList.add("selected");
    else if (target.conflict) set.conflicts[target.claim.conflicts.indexOf(target.conflict)].classList.add("selected");
    this.onSelect(target, this.focus);
  }

  /** n = 0 shows every claim. */
  show(n, silent) {
    this.focus = n;
    $$(".selected", this.stage).forEach((x) => x.classList.remove("selected"));
    this.layout(true);
    if (!silent) this.onSelect(n ? { claim: this.nodes.get(n).claim } : null, n);
  }

  layout(animate) {
    const W = this.width = this.stage.clientWidth;
    if (!W) return;
    this.stage.classList.toggle("focus", !!this.focus);
    this.stage.classList.toggle("still", !animate);
    const paths = [];
    let height = 0;
    const visible = (node, on) => { node.classList.toggle("gone", !on); node.tabIndex = on ? 0 : -1; };
    for (const [n, set] of this.nodes) {
      const on = !this.focus || this.focus === n;
      [set.core, set.caption, ...set.evidence].forEach((x) => visible(x, on));
      set.conflicts.forEach((x) => visible(x, this.focus === n));
      set.caption.tabIndex = -1;
    }
    if (this.focus) height = this.focused(W, this.nodes.get(this.focus), paths);
    else {
      const count = this.nodes.size, cols = Math.min(count, W >= 900 ? 3 : W >= 560 ? 2 : 1), cell = W / cols, rowH = 342;
      [...this.nodes.values()].forEach((set, i) => {
        const inRow = Math.min(cols, count - Math.floor(i / cols) * cols);
        const x = (W - inRow * cell) / 2 + (i % cols) * cell, y = Math.floor(i / cols) * rowH;
        this.orbit(x, y, cell, set, paths);
      });
      height = Math.ceil(count / cols) * rowH;
    }
    this.stage.style.height = `${height}px`;
    this.links.setAttribute("viewBox", `0 0 ${W} ${height}`);
    this.links.style.height = `${height}px`;
    const draw = () => { this.links.replaceChildren(...paths.map((p) => svg("path", p))); this.links.classList.remove("hidden"); };
    clearTimeout(this.timer);
    if (!animate) return draw();
    this.links.classList.add("hidden");
    this.timer = setTimeout(draw, 420);
  }

  place(node, cx, cy, w, h) {
    node.style.transform = `translate(${Math.round(cx - w / 2)}px, ${Math.round(cy - h / 2)}px)`;
    node.style.width = `${Math.round(w)}px`;
    node.style.height = h ? `${Math.round(h)}px` : "";
  }

  orbit(x, y, cell, set, paths) {
    const cx = x + cell / 2, cy = y + 126, rx = Math.min(126, cell / 2 - 26), ry = 98;
    this.place(set.core, cx, cy, 70, 70);
    this.place(set.caption, cx, y + 248, Math.min(cell - 34, 310), 0);
    const order = ["supports", "inconclusive", "unclassified", "contradicts"];
    const ring = set.claim.evidence.map((e, i) => ({ e, i })).sort((a, b) => order.indexOf(a.e.stance) - order.indexOf(b.e.stance) || a.e.group - b.e.group);
    // Turn the ring so supporting sources sit on the right and contradicting ones on the left.
    const step = (2 * Math.PI) / Math.max(ring.length, 6), right = ring.filter((r) => r.e.stance === "supports").length, left = ring.filter((r) => r.e.stance === "contradicts").length;
    const turn = right ? -((right - 1) / 2) * step : left ? Math.PI - (ring.length - left + (left - 1) / 2) * step : -Math.PI / 2;
    const at = new Map();
    ring.forEach(({ e, i }, k) => {
      const angle = turn + k * step, px = cx + rx * Math.cos(angle), py = cy + ry * Math.sin(angle), size = SIZE[e.quality];
      at.set(e.id, [px, py, e]);
      this.place(set.evidence[i], px, py, size, size);
      paths.push({ class: `link ${e.stance} ${e.directness}`, d: `M${px},${py}L${cx},${cy}` });
    });
    const points = [...at.values()];
    points.forEach(([px, py, e], k) => {   // sources that repeat each other
      const twin = points.slice(k + 1).find(([, , o]) => o.group === e.group);
      if (twin) paths.push({ class: "repeat", d: `M${px},${py}L${twin[0]},${twin[1]}` });
    });
    for (const c of set.claim.conflicts) {
      const [a, b] = [at.get(c.a), at.get(c.b)];
      // Bend outwards, away from the claim. Sources on opposite sides are joined over the top.
      const mx = (a[0] + b[0]) / 2 - cx, my = (a[1] + b[1]) / 2 - cy, far = Math.hypot(mx, my), over = far < ry * 0.55;
      const qx = over ? cx : cx + (mx / far) * rx * 1.5, qy = over ? cy - ry * 2 : cy + (my / far) * ry * 1.5;
      paths.push({ class: `conflict ${c.nature}`, d: `M${a[0]},${a[1]}Q${qx},${qy} ${b[0]},${b[1]}` });
    }
  }

  focused(W, set, paths) {
    const wide = W >= 640, e = set.claim.evidence, pick = (...s) => e.map((x, i) => ({ x, i })).filter(({ x }) => s.includes(x.stance));
    const left = pick("contradicts"), right = pick("supports"), rest = pick("inconclusive", "unclassified");
    const cardW = wide ? Math.min(236, W * 0.31) : (W - 10) / 2, gap = 12, rows = Math.max(left.length, right.length);
    const clashes = set.conflicts.length, clashH = clashes * 44;
    let coreY, top, bottom, fork;
    const captionW = wide ? Math.min(W - 2 * cardW - 60, 270) : W - 24;
    set.caption.style.width = `${captionW}px`;
    const captionH = set.caption.scrollHeight;
    if (wide) {
      const middle = clashH + 108 + captionH;
      bottom = Math.max(rows * (CARD_H + gap), middle + 10);
      coreY = clashH + (bottom - clashH - 108 - captionH) / 2 + 46;
      top = (n) => (bottom - n * (CARD_H + gap) + gap) / 2;
      set.conflicts.forEach((c, k) => this.place(c, W / 2, 18 + k * 44, captionW, 34));
    } else {
      coreY = 44;
      fork = 106 + captionH + clashH;
      const start = fork + 30;
      set.conflicts.forEach((c, k) => this.place(c, W / 2, 125 + captionH + k * 44, Math.min(W - 20, 300), 34));
      top = () => start;
      bottom = start + rows * (CARD_H + gap);
    }
    this.place(set.core, W / 2, coreY, 78, 78);
    this.place(set.caption, W / 2, coreY + 54 + captionH / 2, captionW, captionH);
    const spots = new Map();
    const column = (items, x, dir) => items.forEach(({ x: ev, i }, k) => {
      const y = top(items.length) + k * (CARD_H + gap) + CARD_H / 2;
      this.place(set.evidence[i], x, y, cardW, CARD_H);
      spots.set(ev.id, [x + dir * cardW / 2, y]);
      const sx = wide ? x + dir * cardW / 2 : x, sy = wide ? y : y - CARD_H / 2, ex = W / 2 - (wide ? dir * 41 : 0), ey = wide ? coreY : fork, mx = (sx + ex) / 2;
      const d = wide ? `M${sx},${sy}C${mx},${sy} ${mx},${ey} ${ex},${ey}` : `M${sx},${sy}C${sx},${sy - 20} ${ex},${ey + 22} ${ex},${ey}`;
      if (wide || k === 0) paths.push({ class: `link ${ev.stance} ${ev.directness}`, d }, { class: `flow ${ev.stance}`, d });
    });
    column(left, cardW / 2, 1);
    column(right, W - cardW / 2, -1);
    if (wide) set.claim.conflicts.forEach((c, k) => [c.a, c.b].forEach((id) => {
      const [x, y] = spots.get(id), side = x < W / 2 ? -1 : 1, ex = W / 2 + side * captionW / 2, ey = 18 + k * 44;
      paths.push({ class: `conflict ${c.nature}`, d: `M${x},${y - 16}C${(x + ex) / 2},${y - 16} ${(x + ex) / 2},${ey} ${ex},${ey}` });
    }));
    const per = wide ? 3 : 2, restW = (W - gap * (per - 1)) / per;
    rest.forEach(({ i }, k) => this.place(set.evidence[i], restW / 2 + (k % per) * (restW + gap), bottom + 34 + Math.floor(k / per) * (CARD_H + gap) + CARD_H / 2, restW, CARD_H));
    return bottom + (rest.length ? 34 + Math.ceil(rest.length / per) * (CARD_H + gap) : 8);
  }
}
