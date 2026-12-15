/*
 * Переключатель валюты отправляет обычную CSRF-защищённую форму.
 * Пересчёт денежных значений выполняет Python, а не замена символа в браузере.
 * Без JavaScript остаётся кнопка отправки того же выбора.
 */
"use strict";
(() => {
  const form = document.getElementById("currency-form");
  if (!form) return;
  // Только в чеке адрес меняется без перезагрузки страницы. Для сравнения сохраняем #workspace из шаблона.
  form.addEventListener("submit", () => {
    if (document.getElementById("basket-receipt")) {
      form.elements.next.value =
        window.location.pathname + window.location.search;
    }
  });
  form
    .querySelector("select")
    .addEventListener("change", () => form.requestSubmit());
  document.documentElement.dataset.currencyReady = "true";
})();
