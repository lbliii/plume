document.documentElement.classList.add("js");
const toggle = document.querySelector("#toggle");
toggle?.addEventListener("click", () => {
  toggle.setAttribute("aria-expanded", String(toggle.getAttribute("aria-expanded") !== "true"));
});
const copy = document.querySelector("#copy");
copy?.addEventListener("click", async () => {
  const code = document.querySelector("#commands");
  try {
    await navigator.clipboard.writeText(code.textContent);
    copy.textContent = "Copied ✓";
  } catch {
    const range = document.createRange();
    range.selectNodeContents(code);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    copy.textContent = "Use copy shortcut";
  }
  setTimeout(() => { copy.textContent = "Copy"; }, 2000);
});
document.addEventListener("click", event => {
  const menu = document.querySelector("details[open]");
  if (menu && !menu.contains(event.target)) menu.open = false;
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape") document.querySelector("details")?.removeAttribute("open");
});
