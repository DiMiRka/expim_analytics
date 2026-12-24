const flash = document.getElementById("flash");

document.addEventListener("click", (event) => {
  const opener = event.target.closest("[data-open]");
  if (opener) document.getElementById(opener.dataset.open).showModal();
  if (event.target.closest("[data-close]")) event.target.closest("dialog").close();
});

document.body.addEventListener("htmx:afterSwap", (event) => {
  if (event.detail.target.id === "details") document.getElementById("details-dialog").showModal();
});

document.body.addEventListener("operation-saved", (event) => {
  document.querySelector("dialog[open]")?.close();
  flash.textContent = event.detail.value;
  flash.scrollIntoView({ block: "center" });
});

for (const name of ["htmx:responseError", "htmx:sendError"]) {
  document.body.addEventListener(name, () => {
    const place = document.querySelector("dialog[open] .error") ?? flash;
    place.textContent = "Сервер не ответил. Обновите страницу и проверьте, записана ли операция.";
  });
}
