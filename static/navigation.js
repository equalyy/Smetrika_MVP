/*
 * Общее меню «Сметрики» и список разделов на узком экране.
 * Без JavaScript ссылки остаются видимыми. Скрипт не изменяет формы и данные.
 */
"use strict";

(() => {
  const toggles = document.querySelectorAll(".nav-toggle, .section-toggle");
  // У каждой кнопки свой список. CSS читает aria-expanded, чтобы визуальное и доступное состояния совпадали.
  toggles.forEach((toggle) => {
    const navigation = document.getElementById(
      toggle.getAttribute("aria-controls"),
    );
    if (!navigation) return;
    const isOpen = () => toggle.getAttribute("aria-expanded") === "true";
    function setOpen(open) {
      toggle.setAttribute("aria-expanded", String(open));
      if (toggle.id === "nav-toggle") {
        toggle.setAttribute(
          "aria-label",
          open ? "Закрыть меню" : "Открыть меню",
        );
      }
    }

    toggle.addEventListener("click", () => setOpen(!isOpen()));
    // Escape возвращает фокус к кнопке. Щелчок вне меню или переход по ссылке закрывают его.
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && isOpen()) {
        setOpen(false);
        toggle.focus();
      }
    });
    function closeOutside(event) {
      if (
        isOpen() &&
        !toggle.contains(event.target) &&
        !navigation.contains(event.target)
      ) {
        setOpen(false);
      }
    }
    document.addEventListener("click", closeOutside);
    document.addEventListener("focusin", closeOutside);
    navigation.addEventListener("click", (event) => {
      if (event.target.closest("a")) setOpen(false);
    });
    // При возвращении к видимым вкладкам закрываем мобильный список.
    window
      .matchMedia("(min-width: 1024px)")
      .addEventListener("change", () => setOpen(false));
  });
  document.documentElement.dataset.navReady = "true";
})();
