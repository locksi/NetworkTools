// The workspace around the canvas: panel sizes, inspector tabs, network status, arranging
// devices, the overview map and full screen. It changes the network only through Sim.apply.
"use strict";
(() => {
  const { s, listeners, commands, apply, types, el, svg, device, select, applyView, canvas, fit } = Sim;
  const root = document.getElementById("sim");
  const $ = (id) => document.getElementById(id);

  // --- panel sizes, remembered in this browser ------------------------------------------
  const SIZES = {
    left: { prop: "--left-width", key: "left-width", min: 200, max: 480, step: 20, sign: 1, axis: "x" },
    props: { prop: "--props-width", key: "props-width", min: 260, max: 640, step: 30, sign: -1, axis: "x" },
    dock: { prop: "--dock-height", key: "dock-height", min: 140, max: 640, step: 30, sign: -1, axis: "y" },
    detail: { prop: "--detail-width", key: "detail-width", min: 260, max: 900, step: 40, sign: -1, axis: "x" },
  };
  const panelOf = { left: () => root.querySelector(".side.left"), props: () => root.querySelector(".side.right"),
    detail: () => $("detail"),
    dock: () => root.querySelector('[data-area="events"]') };
  root.querySelectorAll("[data-resize]").forEach((bar) => {
    const name = bar.dataset.resize;
    const size = SIZES[name];
    const measure = () => panelOf[name]().getBoundingClientRect()[size.axis === "x" ? "width" : "height"];
    const set = (value) => {
      const next = Math.round(Math.max(size.min, Math.min(size.max, value)));
      root.style.setProperty(size.prop, `${next}px`);
      localStorage.setItem(size.key, next);
      bar.setAttribute("aria-valuenow", next);
    };
    bar.setAttribute("aria-valuemin", size.min);
    bar.setAttribute("aria-valuemax", size.max);
    const saved = Number(localStorage.getItem(size.key));
    if (saved) set(saved);
    else bar.setAttribute("aria-valuenow", Math.round(Math.max(size.min, Math.min(size.max, measure() || size.min))));
    bar.addEventListener("pointerdown", (event) => {
      event.preventDefault();
      bar.setPointerCapture(event.pointerId);
      const start = size.axis === "x" ? event.clientX : event.clientY;
      const from = measure();
      const move = (e) => set(from + size.sign * ((size.axis === "x" ? e.clientX : e.clientY) - start));
      bar.addEventListener("pointermove", move);
      bar.addEventListener("pointerup", () => bar.removeEventListener("pointermove", move), { once: true });
    });
    bar.addEventListener("keydown", (event) => {
      const keys = size.axis === "x" ? ["ArrowRight", "ArrowLeft"] : ["ArrowDown", "ArrowUp"];
      const way = keys.indexOf(event.key);
      if (way < 0) return;
      event.preventDefault();
      event.stopPropagation();
      set(measure() + size.sign * (way === 0 ? size.step : -size.step));
    });
  });

  // Keep the middle of the drawing in the middle when the canvas changes size.
  let last = null;
  new ResizeObserver(([entry]) => {
    const { width, height } = entry.contentRect;
    if (last && width && height && last.width && last.height) {
      s.view.x += (width - last.width) / 2;
      s.view.y += (height - last.height) / 2;
      applyView();
      drawMap();
    }
    last = { width, height };
  }).observe(canvas);

  // --- inspector tabs and network status ---------------------------------------------------
  const tabs = [...root.querySelectorAll("[data-side]")];
  const views = { props: root.querySelector('[data-area="props"]'), status: $("side-status"), help: $("side-help") };
  function showSide(name) {
    tabs.forEach((tab) => {
      const on = tab.dataset.side === name;
      tab.setAttribute("aria-selected", String(on));
      tab.tabIndex = on ? 0 : -1;
    });
    Object.entries(views).forEach(([key, view]) => { view.hidden = key !== name; });
  }
  tabs.forEach((tab, n) => {
    tab.addEventListener("click", () => showSide(tab.dataset.side));
    tab.addEventListener("keydown", (event) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (!step) return;
      const next = tabs[(n + step + tabs.length) % tabs.length];
      next.focus();
      next.click();
      event.stopPropagation();
    });
  });

  function drawStatus() {
    const box = $("side-status");
    const links = s.doc.links.map((link, n) => ({ link, n, info: s.state?.links[n] }))
      .filter(({ info }) => info && info.status !== "up");
    const off = s.doc.devices.filter((d) => !d.power);
    const item = (text, run) => {
      const b = el("button", { type: "button", class: "linkish", text });
      b.addEventListener("click", run);
      return el("li", {}, b);
    };
    const problems = [
      ...off.map((d) => item(`${d.name} is powered off`, () => { select([d.id]); showSide("props"); })),
      ...links.map(({ link, n, info }) => item(
        `${device(link.a[0]).name} ${link.a[1]} to ${device(link.b[0]).name} ${link.b[1]}: ${info.note || info.status}`,
        () => { s.selected.clear(); s.link = n; Sim.render(); showSide("props"); })),
      ...(s.state?.warnings || []).map((text) => el("li", { text })),
    ];
    box.replaceChildren(el("h2", { text: "Network status" }),
      el("p", { text: `${s.doc.devices.length} devices, ${s.doc.links.length} cables, simulated clock ${s.state?.clock ?? 0} s.` }),
      problems.length ? el("ul", {}, ...problems)
        : el("p", { class: "muted", text: "No cable or power problems. Addressing and routing faults are found by testing." }));
  }

  let chosen = "";
  listeners.render.push(() => {
    const now = `${[...s.selected]}|${s.link}`;
    if (now !== chosen && (s.selected.size || s.link !== null)) showSide("props");
    chosen = now;
    drawStatus();
    root.querySelectorAll("[data-needs]").forEach((b) => { b.disabled = s.selected.size < Number(b.dataset.needs); });
    drawMap();
  });
  listeners.view.push(drawMap);

  // --- arranging ------------------------------------------------------------------------
  function place(points) {
    return apply((doc) => doc.devices.forEach((d) => {
      const p = points.get(d.id);
      if (p) { d.x = Math.round(p.x); d.y = Math.round(p.y); }
    }));
  }
  const picked = () => s.doc.devices.filter((d) => s.selected.has(d.id));
  function align(axis, value) {
    const list = picked();
    const target = value(list.map((d) => d[axis]));
    place(new Map(list.map((d) => [d.id, { x: d.x, y: d.y, [axis]: target }])));
  }
  function spread(axis) {
    const list = picked().sort((a, b) => a[axis] - b[axis]);
    const gap = (list[list.length - 1][axis] - list[0][axis]) / (list.length - 1);
    place(new Map(list.map((d, n) => [d.id, { x: d.x, y: d.y, [axis]: list[0][axis] + gap * n }])));
  }
  const middle = (values) => (Math.min(...values) + Math.max(...values)) / 2;

  // Routers above layer 3 switches above switches above hosts; each row ordered by its neighbours.
  function autoArrange() {
    if (!s.doc.devices.length) return;
    const rank = (d) => (types[d.type].routes ? (types[d.type].bridges ? 1 : 0) : types[d.type].bridges ? 2 : 3);
    const rows = [0, 1, 2, 3].map((r) => s.doc.devices.filter((d) => rank(d) === r)).filter((row) => row.length);
    const x = new Map();
    const widest = Math.max(...rows.map((row) => row.length));
    const neighbours = (id) => s.doc.links.flatMap((l) => (l.a[0] === id ? [l.b[0]] : l.b[0] === id ? [l.a[0]] : []));
    const points = new Map();
    rows.forEach((row, n) => {
      const pull = (d) => {
        const known = neighbours(d.id).filter((id) => x.has(id)).map((id) => x.get(id));
        return known.length ? known.reduce((a, b) => a + b, 0) / known.length : d.x;
      };
      row.sort((a, b) => pull(a) - pull(b) || a.name.localeCompare(b.name));
      const step = (widest * 180) / row.length;
      row.forEach((d, i) => {
        x.set(d.id, step * (i + 0.5));
        points.set(d.id, { x: x.get(d.id), y: 80 + n * 160 });
      });
    });
    place(points).then(fit);
  }

  Object.assign(commands, {
    "align-left": () => align("x", (v) => Math.min(...v)),
    "align-centre": () => align("x", middle),
    "align-top": () => align("y", (v) => Math.min(...v)),
    "align-middle": () => align("y", middle),
    "spread-x": () => spread("x"),
    "spread-y": () => spread("y"),
    arrange: () => {
      if (window.confirm("Move every device into rows by type? Undo puts your layout back.")) autoArrange();
    },
    minimap: (b) => {
      const map = $("minimap");
      const show = map.hasAttribute("hidden");
      map.toggleAttribute("hidden", !show);
      b.setAttribute("aria-pressed", String(show));
      drawMap();
    },
    fullscreen: () => {
      if (document.fullscreenElement) document.exitFullscreen();
      else root.requestFullscreen?.().catch(() => Sim.message("This browser would not open full screen."));
    },
  });
  document.addEventListener("fullscreenchange", () => {
    root.querySelector('[data-cmd="fullscreen"]').setAttribute("aria-pressed", String(Boolean(document.fullscreenElement)));
  });

  // The Arrange menu closes after a choice, on Escape and on a click elsewhere.
  const menu = root.querySelector("details.menu");
  menu.addEventListener("keydown", (event) => {
    if (event.key === "Escape") { menu.open = false; menu.querySelector("summary").focus(); }
  });
  document.addEventListener("click", (event) => {
    if (!event.target.closest("details.menu > summary")) menu.open = false;
  });

  // --- overview map ---------------------------------------------------------------------
  function drawMap() {
    const map = $("minimap");
    if (map.hasAttribute("hidden") || !s.doc.devices.length) return;
    const box = canvas.getBoundingClientRect();
    const seen = { x: -s.view.x / s.view.k, y: -s.view.y / s.view.k, width: box.width / s.view.k, height: box.height / s.view.k };
    const xs = s.doc.devices.map((d) => d.x);
    const ys = s.doc.devices.map((d) => d.y);
    const x0 = Math.min(seen.x, ...xs) - 40;
    const y0 = Math.min(seen.y, ...ys) - 40;
    const x1 = Math.max(seen.x + seen.width, ...xs.map((v) => v + 40));
    const y1 = Math.max(seen.y + seen.height, ...ys.map((v) => v + 40));
    map.setAttribute("viewBox", `${x0} ${y0} ${x1 - x0} ${y1 - y0}`);
    map.replaceChildren(
      ...s.doc.links.map((l) => svg("line", { x1: device(l.a[0]).x, y1: device(l.a[0]).y, x2: device(l.b[0]).x, y2: device(l.b[0]).y })),
      ...s.doc.devices.map((d) => svg("circle", { cx: d.x, cy: d.y, r: 22 })),
      svg("rect", { ...seen, class: "seen" }));
  }
  $("minimap").addEventListener("click", (event) => {
    const map = event.currentTarget;
    const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(map.getScreenCTM().inverse());
    const box = canvas.getBoundingClientRect();
    s.view.x = box.width / 2 - point.x * s.view.k;
    s.view.y = box.height / 2 - point.y * s.view.k;
    applyView();
    drawMap();
  });
})();
