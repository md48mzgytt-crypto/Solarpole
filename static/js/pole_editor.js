/*
 * SolarPole — pole designer page: section table, paint coats, presets, live drawing.
 */
(function () {
  "use strict";
  const D = window.SolarPoleDesigner;
  const $ = (id) => document.getElementById(id);
  const readJSON = (id) => JSON.parse($(id).textContent);

  const initial = readJSON("design-data");
  const tubes = readJSON("tube-items");
  const paints = readJSON("paint-items");
  const T = readJSON("designer-labels");
  const LANG = document.documentElement.lang || "fr";
  const READ_ONLY = document.body.dataset.readonly === "1";

  // Common RAL Classic colours (screen colours are approximate).
  const RAL = [
    ["1003", "#E5BE01", "Jaune de sécurité", "Signal yellow"], ["1013", "#EAE6CA", "Blanc perlé", "Oyster white"],
    ["1015", "#E6D690", "Ivoire clair", "Light ivory"], ["1021", "#F3DA0B", "Jaune colza", "Rape yellow"],
    ["2004", "#F44611", "Orangé pur", "Pure orange"], ["3000", "#AF2B1E", "Rouge feu", "Flame red"],
    ["3020", "#CC0605", "Rouge signalisation", "Traffic red"], ["5002", "#20214F", "Bleu outremer", "Ultramarine blue"],
    ["5005", "#1E2460", "Bleu de sécurité", "Signal blue"], ["5010", "#0E294B", "Bleu gentiane", "Gentian blue"],
    ["5012", "#3B83BD", "Bleu clair", "Light blue"], ["5015", "#2271B3", "Bleu ciel", "Sky blue"],
    ["5017", "#063971", "Bleu signalisation", "Traffic blue"], ["6005", "#2F4538", "Vert mousse", "Moss green"],
    ["6009", "#31372B", "Vert sapin", "Fir green"], ["6018", "#57A639", "Vert jaune", "Yellow green"],
    ["6029", "#20603D", "Vert menthe", "Mint green"], ["7001", "#8A9597", "Gris argent", "Silver grey"],
    ["7004", "#969992", "Gris de sécurité", "Signal grey"], ["7015", "#434750", "Gris ardoise", "Slate grey"],
    ["7016", "#293133", "Gris anthracite", "Anthracite grey"], ["7021", "#23282B", "Gris noir", "Black grey"],
    ["7024", "#474A51", "Gris graphite", "Graphite grey"], ["7035", "#D7D7D7", "Gris clair", "Light grey"],
    ["7037", "#7D7F7D", "Gris poussière", "Dusty grey"], ["7040", "#9DA1AA", "Gris fenêtre", "Window grey"],
    ["7042", "#8D948D", "Gris signalisation A", "Traffic grey A"], ["8017", "#45322E", "Brun chocolat", "Chocolate brown"],
    ["9001", "#FDF4E3", "Blanc crème", "Cream"], ["9002", "#E7EBDA", "Blanc gris", "Grey white"],
    ["9005", "#0A0A0A", "Noir foncé", "Jet black"], ["9006", "#A5A5A5", "Aluminium blanc", "White aluminium"],
    ["9007", "#8F8F8F", "Aluminium gris", "Grey aluminium"], ["9010", "#FFFFFF", "Blanc pur", "Pure white"],
    ["9016", "#F6F6F6", "Blanc signalisation", "Traffic white"],
  ];
  const ralName = (r) => (LANG === "en" ? r[3] : r[2]);

  const state = {
    sections: initial.sections.map((s) => Object.assign({}, s)),
    coats: initial.coats.map((c) => Object.assign({}, c)),
  };

  // ---------- header fields (from the Django form) --------------------------
  function headerValues() {
    const num = (id, dflt) => { const e = $(id); const v = e ? parseFloat(e.value) : NaN; return isNaN(v) ? dflt : v; };
    return {
      led_w: num("id_led_w", null), panel_wp: num("id_panel_wp", null),
      bracket_count: num("id_bracket_count", 1), bracket_length_mm: num("id_bracket_length_mm", 1500),
      base_plate_mm: num("id_base_plate_mm", 400),
    };
  }

  function design() {
    return Object.assign(headerValues(), { sections: state.sections, coats: state.coats });
  }

  // ---------- drawing & summary --------------------------------------------
  const fmt = (v, d) => {
    const s = v.toFixed(d);
    return LANG === "fr" ? s.replace(".", ",") : s;
  };

  function redraw() {
    const d = design();
    D.render($("pole-svg"), d, { lang: LANG, labels: T, realScale: $("real-scale") && $("real-scale").checked });
    const sum = D.summary(d);
    $("sum-height").textContent = fmt(sum.height / 1000, 2) + " m";
    $("sum-sections").textContent = state.sections.length;
    $("sum-weight").textContent = fmt(sum.weight, 1) + " kg";
    $("sum-area").textContent = fmt(sum.area, 2) + " m²";
    const lit = $("sum-paint");
    lit.innerHTML = "";
    if (!state.coats.length) {
      lit.textContent = T.galvanised;
    } else {
      state.coats.forEach((c, i) => {
        const row = document.createElement("div");
        row.className = "d-flex align-items-center gap-2";
        row.innerHTML = `<span class="swatch" style="background:${c.color_hex}"></span>
          <span>${T.paint} ${i + 1}: ${fmt(sum.coatArea[i], 2)} m² → <strong>${fmt(sum.litres[i], 2)} L</strong></span>`;
        lit.appendChild(row);
      });
    }
    $("id_design_json").value = JSON.stringify({ sections: state.sections, coats: state.coats });
  }

  // ---------- sections table ----------------------------------------------
  function opt(value, label, selected) {
    return `<option value="${value}"${selected ? " selected" : ""}>${label}</option>`;
  }

  function coatOptions(sel) {
    if (state.coats.length < 2) return opt(0, state.coats.length ? T.paint + " 1" : T.galvanised, true);
    return opt(0, T.bothCoats, sel === 0) + opt(1, T.paint + " 1 " + T.only, sel === 1) + opt(2, T.paint + " 2 " + T.only, sel === 2);
  }

  function renderSections() {
    const tbody = $("sections-body");
    tbody.innerHTML = "";
    // Show from top to bottom like the drawing, but positions count from the bottom.
    for (let i = state.sections.length - 1; i >= 0; i--) {
      const s = state.sections[i];
      const tr = document.createElement("tr");
      tr.dataset.index = i;
      const swatch = D.visibleColor(s, state.coats);
      tr.innerHTML = `
        <td class="text-center"><span class="sec-num" style="background:${swatch}">${i + 1}</span></td>
        <td><select class="form-select form-select-sm" data-f="shape">${opt("straight", T.straight, s.shape === "straight")}${opt("conical", T.conical, s.shape === "conical")}</select>
            <select class="form-select form-select-sm mt-1" data-f="item"><option value="">${T.freeTube}</option>${tubes.map((t) => opt(t.id, t.label, t.id === s.item)).join("")}</select></td>
        <td><input class="form-control form-control-sm text-end" type="number" min="1" step="1" data-f="length_mm" value="${s.length_mm}"></td>
        <td><input class="form-control form-control-sm text-end" type="number" min="1" step="0.1" data-f="bottom_diameter_mm" value="${s.bottom_diameter_mm}"></td>
        <td><input class="form-control form-control-sm text-end" type="number" min="1" step="0.1" data-f="top_diameter_mm" value="${s.top_diameter_mm}" ${s.shape === "straight" ? "disabled" : ""}></td>
        <td><input class="form-control form-control-sm text-end" type="number" min="0.5" step="0.1" data-f="thickness_mm" value="${s.thickness_mm}"></td>
        <td>${i === 0 ? `<span class="text-muted small">${T.onBasePlate}</span>` :
          `<select class="form-select form-select-sm" data-f="joint">${T.joints.map((j) => opt(j[0], j[1], s.joint === j[0])).join("")}</select>
           <div class="input-group input-group-sm mt-1 ${s.joint === "slip" ? "" : "d-none"}"><span class="input-group-text">${T.overlap}</span>
           <input class="form-control text-end" type="number" min="0" step="10" data-f="overlap_mm" value="${s.overlap_mm}"><span class="input-group-text">mm</span></div>`}</td>
        <td><select class="form-select form-select-sm" data-f="visible_coat">${coatOptions(s.visible_coat)}</select>
            <input class="form-control form-control-sm mt-1" data-f="note" value="${(s.note || "").replace(/"/g, "&quot;")}" placeholder="${T.note}"></td>
        <td class="text-nowrap">
          <button type="button" class="btn btn-sm btn-light" data-a="up" title="${T.moveUp}" ${i === state.sections.length - 1 ? "disabled" : ""}><i class="bi bi-arrow-up"></i></button>
          <button type="button" class="btn btn-sm btn-light" data-a="down" title="${T.moveDown}" ${i === 0 ? "disabled" : ""}><i class="bi bi-arrow-down"></i></button>
          <button type="button" class="btn btn-sm btn-light" data-a="dup" title="${T.duplicate}"><i class="bi bi-copy"></i></button>
          <button type="button" class="btn btn-sm btn-light text-danger" data-a="del" title="${T.remove}"><i class="bi bi-trash"></i></button>
        </td>`;
      tbody.appendChild(tr);
    }
    if (READ_ONLY) tbody.querySelectorAll("input,select,button").forEach((e) => (e.disabled = true));
    $("sections-empty").classList.toggle("d-none", state.sections.length > 0);
    redraw();
  }

  function onSectionInput(ev) {
    const tr = ev.target.closest("tr");
    const f = ev.target.dataset.f;
    if (!tr || !f) return;
    const s = state.sections[+tr.dataset.index];
    let v = ev.target.value;
    if (f === "item") {
      s.item = v ? +v : null;
      const t = tubes.find((x) => x.id === s.item);
      if (t) {
        s.length_mm = t.length_mm; s.bottom_diameter_mm = t.diameter_mm;
        s.top_diameter_mm = t.top_diameter_mm || t.diameter_mm; s.thickness_mm = t.thickness_mm || s.thickness_mm;
        s.shape = t.top_diameter_mm && t.top_diameter_mm !== t.diameter_mm ? "conical" : "straight";
      }
      return renderSections();
    }
    if (["length_mm", "overlap_mm", "visible_coat"].includes(f)) v = parseInt(v || "0", 10);
    else if (["bottom_diameter_mm", "top_diameter_mm", "thickness_mm"].includes(f)) v = parseFloat(v || "0");
    s[f] = v;
    if (f === "bottom_diameter_mm" && s.shape === "straight") {
      s.top_diameter_mm = v;
      tr.querySelector('[data-f="top_diameter_mm"]').value = v;
    }
    if (["shape", "joint", "visible_coat"].includes(f)) {
      if (f === "shape" && v === "straight") s.top_diameter_mm = s.bottom_diameter_mm;
      if (f === "joint" && v !== "slip") s.overlap_mm = 0;
      return renderSections();
    }
    if (["bottom_diameter_mm", "top_diameter_mm", "thickness_mm"].includes(f) && s.item) {
      s.item = null; // diameters no longer match the stocked tube (a shorter length = a cut piece, link kept)
      tr.querySelector('[data-f="item"]').value = "";
    }
    redraw();
  }

  function onSectionAction(ev) {
    const btn = ev.target.closest("button[data-a]");
    if (!btn) return;
    const i = +btn.closest("tr").dataset.index;
    const a = btn.dataset.a;
    const S = state.sections;
    if (a === "up" && i < S.length - 1) [S[i], S[i + 1]] = [S[i + 1], S[i]];
    if (a === "down" && i > 0) [S[i], S[i - 1]] = [S[i - 1], S[i]];
    if (a === "dup") S.splice(i + 1, 0, Object.assign({}, S[i]));
    if (a === "del" && confirm(T.confirmRemove)) S.splice(i, 1);
    if (S.length) { S[0].joint = "welded"; S[0].overlap_mm = 0; }
    renderSections();
  }

  function newSection(shape) {
    const last = state.sections[state.sections.length - 1];
    const d = last ? last.top_diameter_mm : 114.3;
    return {
      shape, item: null, length_mm: shape === "conical" ? 6000 : 3000,
      bottom_diameter_mm: d, top_diameter_mm: shape === "conical" ? Math.max(Math.round(d * 0.6), 50) : d,
      thickness_mm: last ? last.thickness_mm : 3, joint: last ? "sleeve" : "welded", overlap_mm: 0,
      visible_coat: 0, note: "",
    };
  }

  const PRESETS = {
    local: () => [
      { shape: "straight", item: null, length_mm: 6000, bottom_diameter_mm: 114.3, top_diameter_mm: 114.3, thickness_mm: 4, joint: "welded", overlap_mm: 0, visible_coat: 0, note: "" },
      { shape: "straight", item: null, length_mm: 2500, bottom_diameter_mm: 88.9, top_diameter_mm: 88.9, thickness_mm: 3.5, joint: "sleeve", overlap_mm: 0, visible_coat: 0, note: "" },
      { shape: "straight", item: null, length_mm: 1500, bottom_diameter_mm: 76.1, top_diameter_mm: 76.1, thickness_mm: 3, joint: "sleeve", overlap_mm: 0, visible_coat: 0, note: "" },
    ],
    imported: () => [
      { shape: "conical", item: null, length_mm: 8000, bottom_diameter_mm: 150, top_diameter_mm: 60, thickness_mm: 3, joint: "welded", overlap_mm: 0, visible_coat: 0, note: "" },
    ],
    imported2: () => [
      { shape: "conical", item: null, length_mm: 5500, bottom_diameter_mm: 180, top_diameter_mm: 120, thickness_mm: 4, joint: "welded", overlap_mm: 0, visible_coat: 0, note: "" },
      { shape: "conical", item: null, length_mm: 5000, bottom_diameter_mm: 130, top_diameter_mm: 70, thickness_mm: 3, joint: "slip", overlap_mm: 500, visible_coat: 0, note: "" },
    ],
  };

  // ---------- paint coats ---------------------------------------------------
  function renderCoats() {
    const box = $("coats-box");
    box.innerHTML = "";
    document.querySelectorAll("[data-ncoats]").forEach((b) => {
      b.classList.toggle("active", +b.dataset.ncoats === state.coats.length);
      b.disabled = READ_ONLY;
    });
    state.coats.forEach((c, i) => {
      const card = document.createElement("div");
      card.className = "col-md-6";
      card.dataset.coat = i;
      card.innerHTML = `
        <div class="border rounded p-2 h-100">
          <div class="d-flex justify-content-between align-items-center mb-2">
            <span class="fw-semibold"><span class="swatch me-1" style="background:${c.color_hex}"></span>${T.paint} ${i + 1}</span>
            ${i === 1 ? `<button type="button" class="btn btn-sm btn-link p-0" data-a="copy">${T.sameAsPaint1}</button>` : ""}
          </div>
          <div class="d-flex gap-2 mb-2">
            <input type="color" class="form-control form-control-color" data-f="color_hex" value="${c.color_hex}" title="${T.anyColour}">
            <input class="form-control form-control-sm" data-f="color_hex_text" value="${c.color_hex}" maxlength="7" style="width:90px">
            <select class="form-select form-select-sm" data-f="ral"><option value="">RAL…</option>${RAL.map((r) => opt(r[0], `RAL ${r[0]} — ${ralName(r)}`, c.ral_code === r[0])).join("")}</select>
          </div>
          <div class="ral-grid mb-2">${RAL.map((r) => `<button type="button" class="ral-chip${c.ral_code === r[0] ? " sel" : ""}" data-ral="${r[0]}" title="RAL ${r[0]} — ${ralName(r)}" style="background:${r[1]}"></button>`).join("")}</div>
          <div class="row g-2">
            <div class="col-7"><input class="form-control form-control-sm" data-f="color_name" value="${(c.color_name || "").replace(/"/g, "&quot;")}" placeholder="${T.colourName}"></div>
            <div class="col-5"><input class="form-control form-control-sm" data-f="ral_code" value="${c.ral_code || ""}" placeholder="${T.ralCode}"></div>
            <div class="col-5"><select class="form-select form-select-sm" data-f="finish">${opt("", T.finish, !c.finish)}${T.finishes.map((f) => opt(f[0], f[1], c.finish === f[0])).join("")}</select></div>
            <div class="col-7"><div class="input-group input-group-sm"><input class="form-control text-end" type="number" min="0.1" step="0.1" data-f="coverage_m2_per_l" value="${c.coverage_m2_per_l}"><span class="input-group-text">m²/L</span></div></div>
            <div class="col-12"><select class="form-select form-select-sm" data-f="item"><option value="">${T.paintFromStock}</option>${paints.map((p) => opt(p.id, p.label, p.id === c.item)).join("")}</select></div>
          </div>
        </div>`;
      box.appendChild(card);
    });
    if (READ_ONLY) box.querySelectorAll("input,select,button").forEach((e) => (e.disabled = true));
    $("coats-help").classList.toggle("d-none", state.coats.length < 2);
  }

  function setColour(i, hex, ral, name) {
    const c = state.coats[i];
    c.color_hex = hex.toUpperCase();
    if (ral !== undefined) c.ral_code = ral;
    if (name !== undefined) c.color_name = name;
  }

  function onCoatInput(ev) {
    const card = ev.target.closest("[data-coat]");
    if (!card) return;
    const i = +card.dataset.coat;
    const c = state.coats[i];
    const f = ev.target.dataset.f;
    if (f === "color_hex") { setColour(i, ev.target.value, "", c.color_name); }
    else if (f === "color_hex_text") {
      const v = ev.target.value.trim();
      if (!/^#[0-9a-fA-F]{6}$/.test(v)) return;
      setColour(i, v, "", c.color_name);
    } else if (f === "ral") {
      const r = RAL.find((x) => x[0] === ev.target.value);
      if (r) setColour(i, r[1], r[0], ralName(r));
    } else if (f === "coverage_m2_per_l") { c[f] = parseFloat(ev.target.value || "0"); redraw(); return; }
    else if (f === "item") { c.item = ev.target.value ? +ev.target.value : null; return; }
    else if (f) { c[f] = ev.target.value; if (f !== "color_name" && f !== "ral_code") redraw(); return; }
    if (ev.type === "input" && (f === "color_hex" || f === "color_hex_text")) {
      // live preview while dragging the colour picker, without rebuilding the card
      card.querySelector(".swatch").style.background = c.color_hex;
      renderSectionsKeepCoats();
      return;
    }
    renderCoats(); renderSectionsKeepCoats();
  }

  function onCoatClick(ev) {
    const chip = ev.target.closest("[data-ral]");
    const card = ev.target.closest("[data-coat]");
    if (chip && card) {
      const r = RAL.find((x) => x[0] === chip.dataset.ral);
      setColour(+card.dataset.coat, r[1], r[0], ralName(r));
      renderCoats(); renderSectionsKeepCoats();
    }
    if (ev.target.dataset.a === "copy" && state.coats.length === 2) {
      state.coats[1] = Object.assign({}, state.coats[0]);
      renderCoats(); renderSectionsKeepCoats();
    }
  }

  function renderSectionsKeepCoats() {
    // refresh colour swatches and drawing without losing focus in the coat inputs
    document.querySelectorAll("#sections-body tr").forEach((tr) => {
      const s = state.sections[+tr.dataset.index];
      tr.querySelector(".sec-num").style.background = D.visibleColor(s, state.coats);
    });
    redraw();
  }

  function setCoatCount(n) {
    const defaults = [
      { color_hex: "#8A9597", color_name: ralName(RAL[17]), ral_code: "7001", finish: "", item: null, coverage_m2_per_l: 8 },
      { color_hex: "#293133", color_name: ralName(RAL[20]), ral_code: "7016", finish: "", item: null, coverage_m2_per_l: 8 },
    ];
    while (state.coats.length > n) state.coats.pop();
    while (state.coats.length < n) state.coats.push(Object.assign({}, defaults[state.coats.length]));
    state.sections.forEach((s) => { if (n < 2) s.visible_coat = 0; });
    renderCoats(); renderSections();
  }

  // ---------- wiring ------------------------------------------------------
  document.addEventListener("DOMContentLoaded", () => {
    const tbody = $("sections-body");
    tbody.addEventListener("input", onSectionInput);
    tbody.addEventListener("change", (e) => { if (e.target.tagName === "SELECT") onSectionInput(e); });
    tbody.addEventListener("click", onSectionAction);
    $("coats-box").addEventListener("input", onCoatInput);
    $("coats-box").addEventListener("change", onCoatInput);
    $("coats-box").addEventListener("click", onCoatClick);
    document.querySelectorAll("[data-ncoats]").forEach((b) => b.addEventListener("click", () => setCoatCount(+b.dataset.ncoats)));
    document.querySelectorAll("[data-add]").forEach((b) => b.addEventListener("click", () => {
      state.sections.push(newSection(b.dataset.add)); renderSections();
    }));
    document.querySelectorAll("[data-preset]").forEach((b) => b.addEventListener("click", () => {
      if (state.sections.length && !confirm(T.confirmPreset)) return;
      state.sections = PRESETS[b.dataset.preset]();
      const kind = $("id_construction");
      if (kind) kind.value = b.dataset.preset === "local" ? "local" : "imported";
      renderSections();
    }));
    ["id_led_w", "id_panel_wp", "id_bracket_count", "id_bracket_length_mm", "id_base_plate_mm"].forEach((id) => {
      const e = $(id); if (e) e.addEventListener("input", redraw);
    });
    if ($("real-scale")) $("real-scale").addEventListener("change", redraw);
    $("designer-form").addEventListener("submit", () => {
      $("id_design_json").value = JSON.stringify({ sections: state.sections, coats: state.coats });
    });
    renderCoats();
    renderSections();
  });
})();
