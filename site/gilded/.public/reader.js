for (const el of all(".guideMenu")) {
  const side = el.closest(".reader").querySelector(".side");
  el.setAttribute("aria-expanded", "false");
  el.onclick = () =>
    el.setAttribute("aria-expanded", side.classList.toggle("expanded"));
}
function guideState() {
  for (const el of all(".guideMenu")) el.setAttribute("aria-expanded", "false");
  for (const el of all(".toc a"))
    el.classList.toggle("here", el.hash === location.hash);
}
window.addEventListener("hashchange", () => {
  collapseGuide();
  guideState();
});
guideState();
function collapseGuide() {
  const open = $(".side.expanded");
  if (!open) return;
  open.classList.remove("expanded");
  open.parentElement
    .querySelector(".guideMenu")
    .setAttribute("aria-expanded", "false");
}
document.addEventListener("click", (ev) => {
  if (!ev.target.closest(".side,.guideMenu")) collapseGuide();
});
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && $(".side.expanded") && !$("dialog[open]")) {
    $(".side.expanded").parentElement.querySelector(".guideMenu").focus();
    collapseGuide();
  }
});
