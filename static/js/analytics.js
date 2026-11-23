/* SolarPole analytics charts. Palette: validated categorical order (blue, orange, aqua, yellow, magenta). */
(function () {
  "use strict";
  const D = JSON.parse(document.getElementById("chart-data").textContent);
  const T = D.t;
  const LANG = document.documentElement.lang || "fr";
  const C = { blue: "#2a78d6", orange: "#eb6834", aqua: "#1baf7a", yellow: "#eda100", magenta: "#e87ba4" };
  const ink = "#1c1c1e", ink2 = "#6e6e73", grid = "rgba(60,60,67,.09)";

  const nf = new Intl.NumberFormat(LANG === "en" ? "en-GB" : "fr-FR", { maximumFractionDigits: 0 });
  const money = (v) => (v == null ? "—" : nf.format(v) + " FCFA");
  const short = (v) => {
    const a = Math.abs(v);
    if (a >= 1e9) return nf.format(v / 1e9) + " Md";
    if (a >= 1e6) return (v / 1e6).toLocaleString(LANG === "en" ? "en-GB" : "fr-FR", { maximumFractionDigits: 1 }) + " M";
    if (a >= 1e3) return nf.format(v / 1e3) + " k";
    return nf.format(v);
  };

  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.font.size = 12;
  Chart.defaults.color = ink2;
  Chart.defaults.animation.duration = 700;
  Chart.defaults.animation.easing = "easeOutQuart";
  Chart.defaults.plugins.legend.labels.usePointStyle = true;
  Chart.defaults.plugins.legend.labels.pointStyle = "circle";
  Chart.defaults.plugins.legend.labels.boxWidth = 8;
  Chart.defaults.plugins.legend.labels.color = ink;
  Object.assign(Chart.defaults.plugins.tooltip, {
    backgroundColor: "rgba(255,255,255,.96)", titleColor: ink, bodyColor: ink, borderColor: "rgba(0,0,0,.08)",
    borderWidth: 1, padding: 10, cornerRadius: 12, boxPadding: 4, usePointStyle: true,
  });

  const axisY = (fmt) => ({ beginAtZero: true, border: { display: false }, grid: { color: grid }, ticks: { callback: fmt || short, maxTicksLimit: 6 } });
  const axisX = { grid: { display: false }, border: { color: grid } };
  const bar = (label, data, color, extra) => Object.assign({ label, data, backgroundColor: color, borderRadius: 4,
    borderSkipped: "start", maxBarThickness: 26, hoverBackgroundColor: color }, extra || {});
  const line = (label, data, color, extra) => Object.assign({ label, data, borderColor: color, backgroundColor: color,
    borderWidth: 2, pointRadius: 0, pointHoverRadius: 5, pointHoverBorderWidth: 2, pointHoverBorderColor: "#fff",
    tension: 0.35, spanGaps: true }, extra || {});
  const tip = (fmt) => ({ callbacks: { label: (ctx) => ` ${ctx.dataset.label}: ${fmt(ctx.parsed.y ?? ctx.parsed.x)}` } });

  // Each chart gets a "show the data" table under it (accessible view, no colour needed).
  function dataTable(canvas, labels, datasets, fmt) {
    const box = canvas.closest(".card-body");
    const det = document.createElement("details");
    det.className = "chart-data";
    det.innerHTML = `<summary>${T.showData}</summary>`;
    const rows = labels.map((l, i) => `<tr><td>${l}</td>${datasets.map((d) => `<td class="num">${fmt(d.data[i])}</td>`).join("")}</tr>`).join("");
    det.insertAdjacentHTML("beforeend", `<div class="table-responsive"><table class="table table-sm mb-0"><thead><tr><th></th>${datasets.map((d) => `<th class="num">${d.label}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>`);
    box.appendChild(det);
  }

  function make(id, cfg, fmt) {
    const el = document.getElementById(id);
    if (!el) return;
    cfg.options = Object.assign({ responsive: true, maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false } }, cfg.options || {});
    new Chart(el, cfg);
    dataTable(el, cfg.data.labels, cfg.data.datasets, fmt || money);
  }

  const L = D.labels;

  make("c-purchases", { type: "bar", data: { labels: L, datasets: [
    bar(T.purchases, D.purchases, C.blue), bar(T.payments, D.payments, C.orange)] },
    options: { scales: { x: axisX, y: axisY() }, plugins: { tooltip: tip(money) } } });

  make("c-poles", { type: "bar", data: { labels: L, datasets: [bar(T.poles, D.poles, C.blue)] },
    options: { scales: { x: axisX, y: axisY((v) => nf.format(v)) }, plugins: { legend: { display: false },
      tooltip: tip((v) => nf.format(v)) } } }, (v) => nf.format(v));

  // Stacked: 2px white gap between segments; only the top segment is rounded.
  const seg = { borderColor: "#fff", borderWidth: { top: 2 }, borderRadius: 0, borderSkipped: false };
  make("c-costs", { type: "bar", data: { labels: L, datasets: [
    bar(T.materials, D.materials, C.blue, seg), bar(T.paint, D.paint, C.orange, seg), bar(T.labour, D.labour, C.aqua, seg),
    bar(T.overhead, D.overhead, C.yellow, seg), bar(T.extras, D.extras, C.magenta, seg)] },
    options: { scales: { x: Object.assign({ stacked: true }, axisX), y: Object.assign({ stacked: true }, axisY()) },
      plugins: { tooltip: tip(money) } } });

  make("c-unit", { type: "line", data: { labels: L, datasets: [
    line(T.avg_cost, D.avg_cost, C.blue), line(T.avg_std, D.avg_std, C.orange, { borderDash: [5, 4] })] },
    options: { scales: { x: axisX, y: Object.assign(axisY(), { beginAtZero: false }) }, plugins: { tooltip: tip(money) } } });

  make("c-stock", { type: "line", data: { labels: L, datasets: [
    line(T.stock_raw, D.stock_raw, C.blue, { fill: { target: "origin", above: "rgba(42,120,214,.08)" } }),
    line(T.stock_finished, D.stock_finished, C.orange)] },
    options: { scales: { x: axisX, y: axisY() }, plugins: { tooltip: tip(money) } } });

  function hbar(id, boxId, labels, values) {
    const box = document.getElementById(boxId);
    if (box) box.style.height = Math.max(160, labels.length * 34 + 40) + "px";
    make(id, { type: "bar", data: { labels, datasets: [bar(T.value, values, C.blue, { borderSkipped: "start", maxBarThickness: 20 })] },
      options: { indexAxis: "y", interaction: { mode: "nearest", axis: "y", intersect: false },
        scales: { x: Object.assign(axisY(), {}), y: { grid: { display: false }, border: { display: false }, ticks: { color: ink } } },
        plugins: { legend: { display: false }, tooltip: tip(money) } } });
  }
  hbar("c-cat", "box-cat", D.cat_labels, D.cat_values);
  hbar("c-sup", "box-sup", D.sup_labels, D.sup_values);
})();
