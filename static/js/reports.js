import { $ } from "./core.js";

const form = $("#filters");
let timer;
function apply() {
  const params = new URLSearchParams([...new FormData(form)].filter(([, value]) => value));
  location.search = params;
}
form.addEventListener("submit", (event) => { event.preventDefault(); apply(); });
form.addEventListener("change", (event) => { if (event.target.matches("select")) apply(); });
$("input", form).addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(apply, 700); });
const search = $("input", form);
if (search.value) { search.focus(); search.setSelectionRange(search.value.length, search.value.length); }
