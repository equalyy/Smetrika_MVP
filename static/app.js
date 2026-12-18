/*
 * Общие действия браузера и графики Chart.js. Суммы приходят готовыми из app.py.
 * JSON берётся из блока chart-data; CSS-переменные задают цвета текущей темы.
 */
"use strict";

// В режиме просмотра оставляем фильтры и скачивание. Сервер отдельно запрещает запись.
if (document.body.hasAttribute("data-view-only")) {
  for (const form of document.querySelectorAll('form[method="post"]')) {
    for (const field of form.elements) field.disabled = true;
  }
}

// На кнопках блик следует за указателем. Один обработчик работает и для обновляемых строк чека.
const showReflection = window.matchMedia(
  "(hover: hover) and (prefers-reduced-motion: no-preference)",
);
document.addEventListener("pointermove", (event) => {
  if (!showReflection.matches) return;
  const button = event.target.closest("button, .btn, .basket-shortcut");
  if (!button || button.disabled) return;
  const offset = event.clientX - button.getBoundingClientRect().left;
  button.style.setProperty("--glint-x", offset + "px");
});

// Подтверждение удаления отдельных записей: текст предупреждения берётся из data-confirm формы.
document.addEventListener("submit", (event) => {
  const form = event.target;
  if (
    form.matches("form[data-confirm]") &&
    !window.confirm(form.dataset.confirm)
  ) {
    event.preventDefault();
  }
});

// На страницах без графиков блок отсутствует, и построение диаграмм пропускается.
const chartData = document.getElementById("chart-data");
if (chartData && window.Chart) {
  const data = JSON.parse(chartData.textContent);
  const currency = new Intl.NumberFormat("ru-RU", {
    style: "currency",
    currency: data.currency || "RUB",
  });
  Chart.defaults.font.family =
    "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif";
  Chart.defaults.font.size = 12;
  // Читает цвета из theme.css: график использует ту же тему, что карточки и формы.
  function palette() {
    const styles = getComputedStyle(document.documentElement);
    const color = (name) => styles.getPropertyValue(name).trim();
    return {
      label: color("--chart-label"),
      grid: color("--chart-grid"),
      full: color("--chart-full"),
      other: color("--chart-other"),
      missing: color("--chart-missing"),
      missingLabel: color("--chart-label-missing"),
      tooltip: color("--chart-tooltip"),
      surface: color("--surface"),
      lines: [1, 2, 3, 4, 5].map((index) => color("--chart-line-" + index)),
    };
  }
  Chart.defaults.color = palette().label;
  // Общие параметры диаграмм: масштабирование, оси, сетка и денежные подсказки.
  // Валюта и уже пересчитанные числа приходят с сервера; проценты не конвертируются.
  const commonOptions = {
    animation: false,
    responsive: true,
    maintainAspectRatio: false,
    interaction: { intersect: false, mode: "index" },
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: palette().tooltip,
        padding: 13,
        cornerRadius: 0,
        titleFont: { weight: "400" },
        callbacks: {
          label: (context) =>
            `${context.dataset.label || context.label}: ${currency.format(context.parsed.y)}`,
        },
      },
    },
    scales: {
      x: {
        grid: { display: false },
        border: { display: false },
        ticks: { color: palette().label },
      },
      y: {
        beginAtZero: true,
        border: { display: false },
        grid: { color: palette().grid, drawTicks: false },
        ticks: {
          padding: 12,
          maxTicksLimit: 5,
          callback: (value) => new Intl.NumberFormat("ru-RU").format(value),
        },
      },
    },
  };
  // Столбцы сравнивают магазины; неполная корзина и победитель получают разные цвета.
  const bar = document.getElementById("comparison-chart");
  if (bar) {
    new Chart(bar, {
      type: "bar",
      data: {
        labels: data.labels,
        datasets: [
          {
            data: data.values,
            backgroundColor: data.complete.map((complete, index) =>
              !complete
                ? palette().missing
                : data.ids[index] === data.best
                  ? palette().full
                  : palette().other,
            ),
            borderRadius: 0,
            maxBarThickness: 92,
            categoryPercentage: 0.65,
          },
        ],
      },
      options: {
        ...commonOptions,
        plugins: {
          ...commonOptions.plugins,
          tooltip: {
            ...commonOptions.plugins.tooltip,
            callbacks: {
              label: (context) => currency.format(context.parsed.y),
              afterLabel: (context) =>
                data.complete[context.dataIndex]
                  ? "Полная корзина"
                  : "Сумма известных позиций",
            },
          },
        },
        layout: { padding: { top: 25 } },
      },
      plugins: [
        {
          id: "valueLabels",
          // Плагин дописывает суммы над столбцами после отрисовки самой диаграммы.
          afterDatasetsDraw(chart) {
            if (!data.values.length) return;
            const { ctx } = chart;
            const colors = palette();
            ctx.save();
            // Если на узком экране подписи не помещаются, точная сумма остаётся в подсказке и в рейтинге.
            const space = chart.chartArea.width / data.values.length;
            ctx.font = `400 ${space < 86 ? 11 : 13}px ${Chart.defaults.font.family}`;
            ctx.textAlign = "center";
            chart.getDatasetMeta(0).data.forEach((element, index) => {
              ctx.fillStyle = data.complete[index]
                ? colors.label
                : colors.missingLabel;
              const amount = currency.format(data.values[index]);
              if (ctx.measureText(amount).width <= space - 4) {
                ctx.fillText(amount, element.x, element.y - 10);
              }
            });
            ctx.restore();
          },
        },
      ],
    });
  }
  // Линии показывают историю; штрихи и маркеры дополняют цвет, а null оставляет пропуск.
  const line = document.getElementById("dynamics-chart");
  if (line) {
    const colors = palette().lines;
    new Chart(line, {
      type: "line",
      data: {
        labels: data.labels.map((value) =>
          new Date(value + "T12:00:00").toLocaleDateString("ru-RU"),
        ),
        datasets: data.datasets.map((dataset, index) => ({
          ...dataset,
          borderColor: colors[index % colors.length],
          backgroundColor: colors[index % colors.length],
          tension: 0,
          borderWidth: 2,
          // У пяти оттенков разные рисунки линий, поэтому их можно различать и в чёрно-белом виде.
          borderDash: [[], [8, 4], [3, 3], [12, 4, 3, 4], [16, 5]][index % 5],
          pointStyle: ["circle", "rectRot", "triangle", "rect", "star"][
            index % 5
          ],
          pointRadius: 5,
          pointHoverRadius: 7,
          pointBorderWidth: 2,
          pointBorderColor: palette().surface,
          spanGaps: false,
        })),
      },
      options: {
        ...commonOptions,
        plugins: {
          ...commonOptions.plugins,
          tooltip: {
            ...commonOptions.plugins.tooltip,
            callbacks: {
              label: (context) =>
                `${context.dataset.store_name || context.dataset.label}: ${currency.format(context.parsed.y)}`,
              afterLabel: (context) => {
                if (!context.dataset.complete) return "";
                if (context.dataset.complete[context.dataIndex])
                  return "Полная корзина";
                const missing =
                  context.dataset.missing[context.dataIndex] || [];
                return [
                  "Известные позиции",
                  ...missing.map((name) => "Нет цены: " + name),
                ];
              },
            },
          },
          legend: {
            display: true,
            position: "bottom",
            labels: { usePointStyle: true, padding: 24, boxHeight: 7 },
          },
        },
      },
    });
  }
  // При переключении темы обновляет оси, подсказки и серии уже созданных графиков.
  function applyChartTheme() {
    const colors = palette();
    Chart.defaults.color = colors.label;
    Object.values(Chart.instances).forEach((chart) => {
      chart.stop();
      chart.options.scales.x.ticks.color = colors.label;
      chart.options.scales.y.ticks.color = colors.label;
      chart.options.scales.y.grid.color = colors.grid;
      chart.options.plugins.tooltip.backgroundColor = colors.tooltip;
      if (chart.options.plugins.legend.labels) {
        chart.options.plugins.legend.labels.color = colors.label;
      }
      if (chart.config.type === "bar") {
        chart.data.datasets[0].backgroundColor = data.complete.map(
          (complete, index) => {
            if (!complete) return colors.missing;
            return data.ids[index] === data.best ? colors.full : colors.other;
          },
        );
      } else {
        chart.data.datasets.forEach((dataset, index) => {
          dataset.borderColor = colors.lines[index % colors.lines.length];
          dataset.backgroundColor = colors.lines[index % colors.lines.length];
          dataset.pointBorderColor = colors.surface;
        });
      }
      chart.update("none");
    });
  }
  applyChartTheme();
  // Событие отправляет theme.js после выбора светлой или тёмной темы.
  window.addEventListener("themechange", applyChartTheme);
}
