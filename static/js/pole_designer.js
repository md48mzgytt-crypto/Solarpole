/*
 * SolarPole — pole designer.
 * Draws a pole from its sections (bottom to top), joints, paint coats, brackets and solar panel,
 * and computes height, steel weight, paint area and paint quantity.
 * Used in edit mode (live) on the designer page and in read-only mode for thumbnails.
 */
(function () {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const GALVANISED = "#A7AFB4";
  const STEEL_DENSITY = 7.85; // kg/dm3

  // ---------- geometry & quantities ----------------------------------------
  function layout(design) {
    let z = 0;
    const out = [];
    design.sections.forEach((s, i) => {
      const overlap = i > 0 && s.joint === "slip" ? Math.min(s.overlap_mm || 0, s.length_mm) : 0;
      const bottom = i === 0 ? 0 : z - overlap;
      const top = bottom + (s.length_mm || 0);
      out.push({ s, i, bottom, top, overlap });
      z = top;
    });
    return { parts: out, height: z };
  }

  function coatsOn(section, coats) {
    // Which coats are applied on this section: visible_coat 0 = both (1 then 2), 1 = paint 1 only, 2 = paint 2 only.
    if (!coats.length) return [];
    if (coats.length === 1) return [0];
    if (section.visible_coat === 1) return [0];
    if (section.visible_coat === 2) return [1];
    return [0, 1];
  }

  function visibleColor(section, coats) {
    const applied = coatsOn(section, coats);
    if (!applied.length) return GALVANISED;
    return coats[applied[applied.length - 1]].color_hex || GALVANISED;
  }

  function summary(design) {
    const { height } = layout(design);
    let weight = 0;
    let area = 0;
    const coatArea = design.coats.map(() => 0);
    design.sections.forEach((s) => {
      const L = (s.length_mm || 0) / 1000; // m
      const Dm = ((s.bottom_diameter_mm || 0) + (s.top_diameter_mm || 0)) / 2 / 1000; // m
      const t = (s.thickness_mm || 0) / 1000;
      weight += Math.PI * Math.max(Dm - t, 0) * t * L * STEEL_DENSITY * 1000; // m3 x 7850 kg/m3
      const a = Math.PI * Dm * L;
      area += a;
      coatsOn(s, design.coats).forEach((ci) => { coatArea[ci] += a; });
    });
    const litres = design.coats.map((c, i) => (c.coverage_m2_per_l > 0 ? coatArea[i] / c.coverage_m2_per_l : 0));
    return { height, weight, area, coatArea, litres };
  }

  // ---------- svg helpers ---------------------------------------------------
  function el(name, attrs, parent, text) {
    const e = document.createElementNS(SVG_NS, name);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  }

  function shade(hex, f) {
    // f < 0 darker, f > 0 lighter
    const m = /^#?([0-9a-f]{6})$/i.exec(hex || "");
    if (!m) return "#555";
    const n = parseInt(m[1], 16);
    let r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    const adj = (c) => Math.round(f < 0 ? c * (1 + f) : c + (255 - c) * f);
    r = adj(r); g = adj(g); b = adj(b);
    return "#" + ((1 << 24) + (r << 16) + (g << 8) + b).toString(16).slice(1);
  }

  function fmtM(mm, lang) {
    const v = (mm / 1000).toFixed(2);
    return (lang === "fr" ? v.replace(".", ",") : v) + " m";
  }

  // ---------- drawing ---------------------------------------------------------
  function render(svg, design, opts) {
    opts = Object.assign({ W: 440, H: 780, compact: false, realScale: false, lang: "fr", labels: {} }, opts || {});
    const L = opts.labels;
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    const { W, H } = opts;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

    const { parts, height } = layout(design);
    const top = opts.compact ? 70 : 110, bottom = opts.compact ? 30 : 70;
    const cx = opts.compact ? W / 2 : W * 0.42;
    const defs = el("defs", {}, svg);

    // galvanised gradient
    const g = el("linearGradient", { id: svg.id + "-galva", x1: "0", x2: "1", y1: "0", y2: "0" }, defs);
    el("stop", { offset: "0", "stop-color": "#8E979C" }, g);
    el("stop", { offset: "0.45", "stop-color": "#D5DADD" }, g);
    el("stop", { offset: "1", "stop-color": "#7E878C" }, g);

    // ground
    const groundY = H - bottom;
    el("line", { x1: 10, x2: W - 10, y1: groundY, y2: groundY, stroke: "#6b5a45", "stroke-width": 2 }, svg);
    for (let x = 14; x < W - 10; x += 12) {
      el("line", { x1: x, y1: groundY + 2, x2: x - 8, y2: groundY + 10, stroke: "#b8a990", "stroke-width": 1 }, svg);
    }

    if (!parts.length || height <= 0) {
      el("text", { x: W / 2, y: H / 2, "text-anchor": "middle", fill: "#888", "font-size": 14 }, svg,
        L.empty || "Add a section");
      return;
    }

    const ky = (H - top - bottom) / height; // px per mm (vertical)
    const maxD = Math.max(...design.sections.map((s) => Math.max(s.bottom_diameter_mm || 0, s.top_diameter_mm || 0)), 1);
    const kxExag = (opts.compact ? 26 : 46) / maxD;
    const kx = opts.realScale ? ky : Math.max(kxExag, ky);
    const yOf = (z) => groundY - z * ky;

    // base plate & anchor bolts
    const bp = Math.min((design.base_plate_mm || 400) * kx, opts.compact ? 60 : 130);
    el("rect", { x: cx - bp / 2, y: groundY - 6, width: bp, height: 6, fill: "#4b5563", rx: 1 }, svg);
    [-1, 1].forEach((sgn) => {
      el("line", { x1: cx + sgn * (bp / 2 - 6), x2: cx + sgn * (bp / 2 - 6), y1: groundY - 10, y2: groundY + 14,
        stroke: "#374151", "stroke-width": 2 }, svg);
    });

    // sections
    parts.forEach((p) => {
      const s = p.s;
      const db = (s.bottom_diameter_mm || 0) * kx, dt = (s.top_diameter_mm || 0) * kx;
      const y0 = yOf(p.bottom), y1 = yOf(p.top);
      const color = visibleColor(s, design.coats);
      const fill = design.coats.length ? color : `url(#${svg.id}-galva)`;
      const grp = el("g", { "data-section": p.i }, svg);
      el("polygon", {
        points: `${cx - db / 2},${y0} ${cx + db / 2},${y0} ${cx + dt / 2},${y1} ${cx - dt / 2},${y1}`,
        fill, stroke: shade(design.coats.length ? color : "#9aa3a8", -0.45), "stroke-width": 1,
      }, grp);
      // light reflection to give volume
      el("polygon", {
        points: `${cx - db / 2 + db * 0.18},${y0} ${cx - db / 2 + db * 0.32},${y0} ${cx - dt / 2 + dt * 0.32},${y1} ${cx - dt / 2 + dt * 0.18},${y1}`,
        fill: "#ffffff", opacity: 0.22,
      }, grp);

      // joint marker
      if (p.i > 0) {
        const jw = Math.max(db, dt) + 6, jy = yOf(p.bottom + (p.overlap || 0));
        if (s.joint === "flange") {
          el("rect", { x: cx - jw / 2 - 4, y: jy - 3, width: jw + 8, height: 6, fill: "#374151", rx: 1 }, grp);
        } else if (s.joint === "sleeve") {
          el("rect", { x: cx - jw / 2, y: jy - 5, width: jw, height: 10, fill: "none", stroke: "#111827", "stroke-width": 1.2, rx: 2 }, grp);
        } else if (s.joint === "slip") {
          el("line", { x1: cx - jw / 2 - 2, x2: cx + jw / 2 + 2, y1: yOf(p.bottom), y2: yOf(p.bottom),
            stroke: "#111827", "stroke-width": 1, "stroke-dasharray": "3 2" }, grp);
        } else {
          el("line", { x1: cx - jw / 2, x2: cx + jw / 2, y1: jy, y2: jy, stroke: "#111827", "stroke-width": 1.5 }, grp);
        }
      }

      if (!opts.compact) {
        // section number
        const ym = (y0 + y1) / 2;
        el("circle", { cx, cy: ym, r: 9, fill: "#fff", stroke: "#111827", "stroke-width": 1 }, grp);
        el("text", { x: cx, y: ym + 4, "text-anchor": "middle", "font-size": 11, "font-weight": 600, fill: "#111827" }, grp, p.i + 1);
        // right: length dimension
        const dx = cx + Math.max(db, dt) / 2 + 52 + (p.i % 2) * 0;
        const dimX = W - 70;
        el("line", { x1: dimX, x2: dimX, y1: y0, y2: y1, stroke: "#2563eb", "stroke-width": 1 }, svg);
        el("line", { x1: dimX - 5, x2: dimX + 5, y1: y0, y2: y0, stroke: "#2563eb" }, svg);
        el("line", { x1: dimX - 5, x2: dimX + 5, y1: y1, y2: y1, stroke: "#2563eb" }, svg);
        el("text", { x: dimX + 7, y: (y0 + y1) / 2 + 4, "font-size": 11, fill: "#1d4ed8" }, svg, fmtM(s.length_mm, opts.lang));
        el("line", { x1: dx - 40, x2: dimX - 6, y1: y1, y2: y1, stroke: "#cbd5e1", "stroke-dasharray": "2 3" }, svg);
        // left: diameters
        const dLabel = s.shape === "conical"
          ? `Ø${Math.round(s.bottom_diameter_mm)}→${Math.round(s.top_diameter_mm)}`
          : `Ø${Math.round(s.bottom_diameter_mm)}×${s.thickness_mm}`;
        el("text", { x: cx - Math.max(db, dt) / 2 - 8, y: (y0 + y1) / 2 + 4, "text-anchor": "end", "font-size": 10.5, fill: "#374151" }, svg, dLabel);
        // heights at joints
        el("text", { x: 8, y: y1 + 4, "font-size": 10, fill: "#6b7280" }, svg, fmtM(p.top, opts.lang));
        el("line", { x1: 50, x2: cx - Math.max(db, dt) / 2 - 70, y1: y1, y2: y1, stroke: "#e5e7eb" }, svg);
      }
    });

    // pole top: cap, brackets, lamp heads, panel
    const last = parts[parts.length - 1];
    const yTop = yOf(last.top);
    const dTop = (last.s.top_diameter_mm || 60) * kx;
    const armColor = design.coats.length ? visibleColor(last.s, design.coats) : "#9aa3a8";
    el("rect", { x: cx - dTop / 2 - 2, y: yTop - 4, width: dTop + 4, height: 4, fill: "#374151", rx: 1 }, svg);

    const nb = Math.min(design.bracket_count || 0, 2);
    const bl = Math.min((design.bracket_length_mm || 0) * ky, opts.compact ? 40 : 120);
    const sides = nb === 2 ? [1, -1] : nb === 1 ? [1] : [];
    sides.forEach((sgn) => {
      const x0 = cx + sgn * dTop / 2, y0 = yTop + 18;
      const x1 = cx + sgn * (dTop / 2 + bl), y1 = yTop - (opts.compact ? 6 : 14);
      el("path", {
        d: `M${x0},${y0} C${x0 + sgn * bl * 0.4},${y0 - 4} ${x1 - sgn * bl * 0.35},${y1} ${x1},${y1}`,
        fill: "none", stroke: shade(armColor, -0.35), "stroke-width": opts.compact ? 3 : 5, "stroke-linecap": "round",
      }, svg);
      el("path", {
        d: `M${x0},${y0} C${x0 + sgn * bl * 0.4},${y0 - 4} ${x1 - sgn * bl * 0.35},${y1} ${x1},${y1}`,
        fill: "none", stroke: armColor, "stroke-width": opts.compact ? 1.8 : 3, "stroke-linecap": "round",
      }, svg);
      // LED head
      const hw = opts.compact ? 16 : 34, hh = opts.compact ? 5 : 9;
      const hx = sgn > 0 ? x1 - 2 : x1 - hw + 2;
      el("rect", { x: hx, y: y1 - hh / 2, width: hw, height: hh, rx: hh / 2, fill: "#374151" }, svg);
      el("rect", { x: hx + 3, y: y1 + hh / 2 - 2, width: hw - 6, height: 2.5, fill: "#fde68a" }, svg);
      if (!opts.compact) {
        el("text", { x: sgn > 0 ? x1 + 2 : x1 - hw, y: y1 + 22, "font-size": 10, fill: "#6b7280", "text-anchor": sgn > 0 ? "start" : "start" },
          svg, design.led_w ? `LED ${design.led_w} W` : "LED");
      }
    });
    if (!opts.compact && nb) {
      el("text", { x: cx + dTop / 2 + bl / 2, y: yTop - (nb ? 26 : 0), "font-size": 10, fill: "#6b7280", "text-anchor": "middle" },
        svg, `${L.bracket || "bracket"} ${fmtM(design.bracket_length_mm || 0, opts.lang)}`);
    }

    if (design.panel_wp) {
      const pw = opts.compact ? 34 : 74, ph = opts.compact ? 7 : 14, py = yTop - (opts.compact ? 16 : 40);
      el("line", { x1: cx, x2: cx, y1: yTop - 4, y2: py + ph / 2, stroke: "#4b5563", "stroke-width": opts.compact ? 2 : 3 }, svg);
      const panel = el("g", { transform: `rotate(-15 ${cx} ${py})` }, svg);
      el("rect", { x: cx - pw / 2, y: py - ph / 2, width: pw, height: ph, fill: "#1e3a8a", stroke: "#94a3b8", "stroke-width": 1 }, panel);
      for (let i = 1; i < 6; i++) {
        el("line", { x1: cx - pw / 2 + (pw / 6) * i, x2: cx - pw / 2 + (pw / 6) * i, y1: py - ph / 2, y2: py + ph / 2, stroke: "#3b82f6", "stroke-width": 0.6 }, panel);
      }
      if (!opts.compact) {
        el("text", { x: cx - pw / 2 - 6, y: py - 10, "font-size": 10, fill: "#6b7280", "text-anchor": "end" }, svg, `${design.panel_wp} Wc`);
      }
    }

    if (!opts.compact) {
      el("text", { x: 8, y: 22, "font-size": 15, "font-weight": 700, fill: "#111827" }, svg, `H = ${fmtM(height, opts.lang)}`);
      el("text", { x: 8, y: groundY + 4, "font-size": 10, fill: "#6b7280" }, svg, "0,00 m".replace(",", opts.lang === "fr" ? "," : "."));
      const factor = kx / ky;
      el("text", { x: 8, y: H - 12, "font-size": 10, fill: "#9ca3af" }, svg,
        factor > 1.05 ? `${L.exaggerated || "Diameters exaggerated"} ×${Math.round(factor)}` : (L.realScale || "Real proportions"));
    }
  }

  window.SolarPoleDesigner = { render, summary, layout, coatsOn, visibleColor };
})();
