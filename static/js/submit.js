// Starts a verification from the Check AI Answer and PDF pages.
import { $, api, busy, toast } from "./core.js";

const check = $("#check"), pdf = $("#pdf");

async function start(form, request) {
  const button = $(".btn.primary", form);
  busy(button, true);
  try {
    location.href = (await request()).url;
  } catch (error) {
    toast(error.message, "error");
    busy(button, false);
  }
}

check?.addEventListener("submit", (event) => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(check));
  start(check, () => api("/api/verify", { json: data }));
});

if (pdf) {
  const drop = $(".drop", pdf), input = $("input[type=file]", pdf), [title, hint] = [$("strong", drop), $("span", drop)];
  const [emptyTitle, emptyHint] = [title.textContent, hint.textContent];
  input.addEventListener("change", () => {
    const file = input.files[0];
    const problem = !file ? null : !/\.pdf$/i.test(file.name) ? "Only PDF files can be checked." : file.size > 12 * 1024 * 1024 ? "That file is larger than 12 MB." : null;
    if (problem) { toast(problem, "error"); input.value = ""; }
    const ok = file && !problem;
    title.textContent = ok ? file.name : emptyTitle;
    hint.textContent = ok ? file.size < 1048576 ? `${Math.ceil(file.size / 1024)} KB` : `${(file.size / 1048576).toFixed(1)} MB` : emptyHint;
  });
  ["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, () => drop.classList.add("over")));
  ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, () => drop.classList.remove("over")));
  pdf.addEventListener("submit", (event) => {
    event.preventDefault();
    start(pdf, () => api("/api/pdf", { form: new FormData(pdf) }));
  });
}
