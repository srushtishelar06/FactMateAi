import { $, api, busy, el, svg, toast } from "./core.js";

const quick = $("#quick");
quick.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $(".btn.primary", quick);
  busy(button, true);
  try {
    location.href = (await api("/api/verify", { json: { text: quick.text.value } })).url;
  } catch (error) {
    toast(error.message, "error");
    busy(button, false);
  }
});

// Verifications per day, grouped by the viewer's own time zone.
const box = $("#activity"), times = JSON.parse(box.dataset.times);
const days = Array.from({ length: 14 }, (_, i) => {
  const day = new Date();
  day.setDate(day.getDate() - 13 + i);
  return { day, count: times.filter((t) => new Date(t).toDateString() === day.toDateString()).length };
});
const top = Math.max(4, ...days.map((d) => d.count)), W = 336, H = 128, base = 104, slot = (W - 22) / 14, width = 14;
const y = (n) => base - (n / top) * 92;
const name = (d) => d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
const chart = svg("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "group", "aria-label": "Verifications per day" });
for (const tick of [0, Math.round(top / 2), top]) {
  chart.append(svg("line", { class: "grid", x1: 22, x2: W, y1: y(tick), y2: y(tick) }), svg("text", { x: 14, y: y(tick) + 4, "text-anchor": "end" }, String(tick)));
}
const tip = el("div.tip", { hidden: true });
document.body.append(tip);
days.forEach(({ day, count }, i) => {
  const x = 22 + i * slot + (slot - width) / 2, label = `${name(day)}: ${count} verification${count === 1 ? "" : "s"}`;
  const group = svg("g", { tabindex: "0", role: "img", "aria-label": label }, svg("rect", { x: 22 + i * slot, y: 8, width: slot, height: base - 8, fill: "transparent" }));
  if (count) {
    const h = base - y(count), r = Math.min(4, h);
    group.append(svg("path", { class: "col", d: `M${x},${base}v${-(h - r)}q0,${-r} ${r},${-r}h${width - 2 * r}q${r},0 ${r},${r}v${h - r}z` }));
  }
  const show = () => {
    const box = group.getBoundingClientRect();
    tip.textContent = label;
    tip.hidden = false;
    tip.style.left = `${Math.min(innerWidth - tip.offsetWidth - 12, Math.max(12, box.left + box.width / 2 - tip.offsetWidth / 2))}px`;
    tip.style.top = `${box.top - tip.offsetHeight - 8}px`;
  };
  ["pointerenter", "focus"].forEach((t) => group.addEventListener(t, show));
  ["pointerleave", "blur"].forEach((t) => group.addEventListener(t, () => { tip.hidden = true; }));
  chart.append(group);
  if (i === 0 || i === 13) chart.append(svg("text", { x: i ? W : 22, y: H - 6, "text-anchor": i ? "end" : "start" }, i ? "Today" : name(day)));
});
box.append(chart);
