const flash = document.getElementById("flash");

document.addEventListener("click", (event) => {
  const opener = event.target.closest("[data-open]");
  if (opener) document.getElementById(opener.dataset.open).showModal();
  if (event.target.closest("[data-close]")) event.target.closest("dialog").close();
  const sample = event.target.closest("[data-question]");
  if (sample && !sample.form.classList.contains("htmx-request")) {
    sample.form.elements.question.value = sample.textContent;
    sample.form.requestSubmit();
  }
});

document.body.addEventListener("htmx:afterSwap", (event) => {
  if (event.detail.target.id === "details") document.getElementById("details-dialog").showModal();
});

document.body.addEventListener("htmx:afterSwap", (event) => {
  if (event.detail.target.id !== "assistant-log") return;
  const form = document.getElementById("assistant-form");
  form.reset();
  form.querySelector(".error").textContent = "";
  event.detail.target.lastElementChild.scrollIntoView({ block: "nearest" });
  form.elements.question.focus({ preventScroll: true });
});

document.body.addEventListener("operation-saved", (event) => {
  document.querySelector("dialog[open]")?.close();
  flash.textContent = event.detail.value;
  flash.scrollIntoView({ block: "center" });
});

for (const name of ["htmx:responseError", "htmx:sendError"]) {
  document.body.addEventListener(name, () => {
    const place = document.querySelector("dialog[open] .error") ?? flash;
    place.textContent =
      place.dataset.failure ?? "Сервер не ответил. Обновите страницу и проверьте, записана ли операция.";
  });
}
