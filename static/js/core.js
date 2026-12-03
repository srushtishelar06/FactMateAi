// Shared helpers. All dynamic text goes through textContent, never innerHTML.
export const $ = (selector, root = document) => root.querySelector(selector);
export const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

export const VERDICTS = {
  "TRUE": { css: "v-true", icon: "check" },
  "PARTIALLY TRUE": { css: "v-partial", icon: "half" },
  "FALSE": { css: "v-false", icon: "x" },
  "UNVERIFIABLE": { css: "v-unverifiable", icon: "question" },
};

/** el("a.btn", {href: "/"}, "text", childNode) */
export function el(spec, props = {}, ...children) {
  const [tag, ...classes] = spec.split(".");
  const node = document.createElement(tag || "div");
  if (classes.length) node.className = classes.join(" ");
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

export function svg(tag, props = {}, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(props)) if (value !== null && value !== undefined) node.setAttribute(key, value);
  node.append(...children);
  return node;
}

export const icon = (name) => svg("svg", { class: "icon", "aria-hidden": "true" }, svg("use", { href: `#i-${name}` }));
export const verdictChip = (v) => el(`span.chip.${VERDICTS[v].css}`, {}, icon(VERDICTS[v].icon), v);

export async function api(url, { method = "POST", json, form } = {}) {
  let response;
  try {
    response = await fetch(url, {
      method,
      headers: { "X-CSRFToken": $("meta[name=csrf]").content, ...(json ? { "Content-Type": "application/json" } : {}) },
      body: json ? JSON.stringify(json) : form,
    });
  } catch {
    throw new Error("Could not reach FactMate AI. Check that the server is running.");
  }
  if (response.status === 401) location.reload();
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "Something went wrong. Please try again.");
  return data;
}

export function toast(message, kind = "ok") {
  const node = el(`div.toast.${kind}`, {}, icon(kind === "error" ? "alert" : "check"), el("span", {}, message));
  $(".toasts").append(node);
  setTimeout(() => node.remove(), kind === "error" ? 8000 : 4000);
}

export function busy(button, on) {
  if (on) {
    button.dataset.html = "1";
    button._children = [...button.childNodes];
    button.replaceChildren(icon("spin"), ...(button.classList.contains("icon-only") ? [] : ["Working"]));
  } else if (button._children) {
    button.replaceChildren(...button._children);
  }
  button.disabled = on;
  button.setAttribute("aria-busy", on);
}

export function confirmBox(title, text, action) {
  return new Promise((resolve) => {
    const box = el("dialog", { "aria-labelledby": "confirm-title" },
      el("h2", { id: "confirm-title" }, title), el("p", {}, text),
      el("div.row", {}, el("button.btn", { onclick: () => box.close() }, "Cancel"), el("button.btn.danger", { onclick: () => { resolve(true); box.close(); } }, action)));
    box.addEventListener("close", () => { resolve(false); box.remove(); });
    document.body.append(box);
    box.showModal();
  });
}

/** Set sizes from data attributes (the security policy blocks inline styles). */
export function grow(root = document) {
  $$("[data-grow]", root).forEach((n) => { n.style.flexGrow = n.dataset.grow; });
}

export function localTimes(root = document) {
  const today = new Date().toDateString();
  $$("time[datetime]", root).forEach((node) => {
    const when = new Date(node.dateTime);
    if (Number.isNaN(+when)) return;
    const date = when.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
    const clock = when.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
    node.textContent = node.dataset.style === "date" ? date : when.toDateString() === today ? `Today, ${clock}` : date;
    node.title = `${date}, ${clock}`;
  });
}

grow();
localTimes();
$$(".toasts > .toast").forEach((n) => setTimeout(() => n.remove(), 4500));
document.addEventListener("click", (event) => {
  const menu = $(".account[open]");
  if (menu && !menu.contains(event.target)) menu.open = false;
  const reveal = event.target.closest("[data-reveal]");
  if (reveal) {
    const input = document.getElementById(reveal.dataset.reveal);
    input.type = input.type === "password" ? "text" : "password";
    reveal.textContent = input.type === "password" ? "Show" : "Hide";
  }
});
