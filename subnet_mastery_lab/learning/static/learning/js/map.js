// The knowledge map: a pannable, zoomable dependency graph with a details panel and a list view.
// The server decides every state; this only lays out and shows what it sent.
(function () {
  "use strict";
  const data = JSON.parse(document.getElementById("map-data").textContent);
  const $ = (id) => document.getElementById(id);
  const NS = "http://www.w3.org/2000/svg";
  const W = 176, H = 52, GAPX = 64, GAPY = 14;
  const byId = new Map(data.nodes.map((n) => [n.id, n]));
  const slug = (text) => text.toLowerCase().replace(/[^a-z]+/g, "-");
  const dependents = (id) => data.nodes.filter((n) => n.needs.includes(id)).map((n) => n.id);
  const graph = $("map-svg"), layer = $("map-view");
  const view = { x: 0, y: 0, k: 1 };
  const folded = new Set();   // topics whose later branches are hidden
  const hiddenAreas = new Set();
  let selected = null;

  const svg = (tag, attributes = {}, text) => {
    const element = document.createElementNS(NS, tag);
    Object.entries(attributes).forEach(([k, v]) => element.setAttribute(k, v));
    if (text !== undefined) element.textContent = text;
    return element;
  };
  const el = (tag, attributes = {}, ...children) => {
    const element = document.createElement(tag);
    Object.entries(attributes).forEach(([k, v]) => (k === "text" ? (element.textContent = v) : element.setAttribute(k, v)));
    element.append(...children.filter(Boolean));
    return element;
  };

  // Every topic that `id` rests on, including itself.
  function chainOf(id, seen = new Set()) {
    if (!seen.has(id)) { seen.add(id); byId.get(id).needs.forEach((n) => chainOf(n, seen)); }
    return seen;
  }

  // A topic is shown unless its domain is hidden, or every route to it passes a folded topic.
  function visible() {
    const memo = new Map();
    const reachable = (id) => {
      if (!memo.has(id)) {
        const needs = byId.get(id).needs;
        memo.set(id, !needs.length || needs.some((n) => !folded.has(n) && reachable(n)));
      }
      return memo.get(id);
    };
    return data.nodes.filter((n) => !hiddenAreas.has(n.area) && reachable(n.id));
  }

  let places = new Map();
  function layout(nodes) {
    const columns = [];
    nodes.forEach((n) => (columns[n.level] ||= []).push(n));
    const filled = columns.filter(Boolean);
    const tallest = Math.max(1, ...filled.map((c) => c.length));
    places = new Map();
    filled.forEach((column, i) => {
      // Order each column by where its prerequisites ended up, so lines cross less.
      const pull = (n) => {
        const ys = n.needs.filter((p) => places.has(p)).map((p) => places.get(p).y);
        return ys.length ? ys.reduce((a, b) => a + b, 0) / ys.length : 0;
      };
      column.sort((a, b) => pull(a) - pull(b));
      const offset = ((tallest - column.length) * (H + GAPY)) / 2;
      column.forEach((n, row) => places.set(n.id, { x: i * (W + GAPX), y: offset + row * (H + GAPY) }));
    });
  }

  // Two lines at most, so a title never runs out of its box.
  function wrap(text) {
    const lines = [""];
    text.split(" ").forEach((word) => {
      const last = lines.length - 1;
      if (!lines[last]) lines[last] = word;
      else if (`${lines[last]} ${word}`.length <= 24) lines[last] += ` ${word}`;
      else lines.push(word);
    });
    return lines.length > 2 ? [lines[0], `${lines[1].slice(0, 22)}…`] : lines;
  }

  function draw() {
    const nodes = visible();
    layout(nodes);
    const chain = selected ? chainOf(selected) : new Set();
    const path = new Set(data.path);
    const held = document.activeElement?.closest?.(".topic")?.dataset.id;
    layer.replaceChildren();
    nodes.forEach((n) => n.needs.filter((p) => places.has(p)).forEach((p) => {
      const a = places.get(p), b = places.get(n.id);
      const x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x, y2 = b.y + H / 2;
      const cls = chain.has(n.id) && chain.has(p) ? "chain" : path.has(n.id) && path.has(p) ? "route" : "";
      layer.append(svg("path", { d: `M${x1},${y1} C${x1 + GAPX / 2},${y1} ${x2 - GAPX / 2},${y2} ${x2},${y2}`, class: cls }));
    }));
    nodes.forEach((n) => {
      const at = places.get(n.id);
      const classes = ["topic", `s-${slug(n.state)}`, chain.has(n.id) && "chain", n.id === selected && "selected",
        n.id === data.next && "current", path.has(n.id) && "route"].filter(Boolean).join(" ");
      const group = svg("g", { class: classes, transform: `translate(${at.x} ${at.y})`, tabindex: "0", role: "button",
        "data-id": n.id, "aria-pressed": String(n.id === selected),
        "aria-label": `${n.title}: ${n.state}${n.id === data.next ? ", recommended next" : ""}${n.needs_titles.length ? `, after ${n.needs_titles.join(", ")}` : ""}` });
      group.append(svg("rect", { width: W, height: H, rx: 8 }));
      const lines = wrap(n.title);
      lines.forEach((line, i) => group.append(" ", svg("text", { x: 10, y: lines.length > 1 ? 16 + i * 13 : 21, class: "title", "aria-hidden": "true" }, line)));
      group.append(" ", svg("text", { x: 10, y: H - 8, class: "state", "aria-hidden": "true" },
        `${n.done ? "✓ " : ""}${n.state}${folded.has(n.id) ? " · branch hidden" : ""}`));
      if (n.credit) group.append(svg("rect", { x: 0, y: H - 3, width: W * n.credit, height: 3, class: "credit" }));
      layer.append(group);
    });
    if (held) layer.querySelector(`.topic[data-id="${CSS.escape(held)}"]`)?.focus({ preventScroll: true });
  }

  // --- view -------------------------------------------------------------------------------
  const apply = () => layer.setAttribute("transform", `translate(${view.x} ${view.y}) scale(${view.k})`);
  function zoom(factor, cx, cy) {
    const box = graph.getBoundingClientRect();
    const px = cx === undefined ? box.width / 2 : cx - box.left;
    const py = cy === undefined ? box.height / 2 : cy - box.top;
    const k = Math.min(2, Math.max(0.2, view.k * factor));
    view.x = px - (px - view.x) * (k / view.k);
    view.y = py - (py - view.y) * (k / view.k);
    view.k = k;
    apply();
  }
  function fit() {
    const box = graph.getBoundingClientRect();
    const all = [...places.values()];
    if (!all.length || !box.width) return;
    const width = Math.max(...all.map((p) => p.x)) + W, height = Math.max(...all.map((p) => p.y)) + H;
    view.k = Math.min(1.2, (box.width - 24) / width, (box.height - 24) / height);
    view.x = (box.width - width * view.k) / 2;
    view.y = (box.height - height * view.k) / 2;
    apply();
  }
  function centre(id) {
    const at = places.get(id), box = graph.getBoundingClientRect();
    if (!at) return;
    view.k = Math.max(view.k, 0.85);
    view.x = box.width / 2 - (at.x + W / 2) * view.k;
    view.y = box.height / 2 - (at.y + H / 2) * view.k;
    apply();
  }
  // Keep a focused topic on screen.
  function reveal(id) {
    const at = places.get(id), box = graph.getBoundingClientRect();
    if (!at) return;
    const x = view.x + at.x * view.k, y = view.y + at.y * view.k;
    if (x < 0 || y < 0 || x + W * view.k > box.width || y + H * view.k > box.height) centre(id);
  }

  // --- details ------------------------------------------------------------------------------
  function action(n) {
    if (n.state === "Future") return "Nothing to do yet.";
    if (n.state === "Locked") return `First study ${n.needs_titles.join(" and ")}. You can still read on.`;
    if (n.state === "Review required") return "Take the review that is due.";
    if (n.state === "Not started") return "Start with the lesson.";
    if (n.state === "In progress" || n.state === "Practised") return "Practise until the evidence is independent, then take the assessment.";
    const open = n.labs.find((l) => !l.passed);
    if (open) return `Prove it in a lab: ${open.title}.`;
    return n.state === "Mastered" ? "Keep it with occasional review." : "Return for a delayed review.";
  }

  function details(id) {
    const n = byId.get(id);
    const topicButton = (key) => {
      const b = el("button", { type: "button", class: "linkish", text: byId.get(key).title });
      b.addEventListener("click", () => pick(key, true));
      return el("li", {}, b);
    };
    const exercises = !n.href ? [] : n.url === "module"
      ? [["Lesson", n.href], ["Practice", `${n.href}#guided`], ["Assessment", `${n.href}#check`]]
      : [["Subnetting lessons", n.href], ["Practice", data.practice]];
    const below = dependents(id);
    const fold = below.length ? el("button", { type: "button", class: "ghost",
      "aria-expanded": String(!folded.has(id)), text: folded.has(id) ? "Show what builds on this" : "Hide what builds on this" }) : null;
    fold?.addEventListener("click", () => {
      folded.has(id) ? folded.delete(id) : folded.add(id);
      draw();
      details(id);
    });
    $("map-details").replaceChildren(...[
      el("h2", { text: n.title }),
      el("p", {}, el("span", { class: `map-status s-${slug(n.state)}`, text: n.state })),
      el("p", { text: n.about }),
      el("p", { class: "muted", text: n.state === "Future" ? "Not counted towards mastery."
        : `Current mastery credit ${Math.round(n.credit * 100)}% from ${n.answers} recorded answer${n.answers === 1 ? "" : "s"}.` }),
      el("h3", { text: "Prerequisites" }),
      n.needs.length ? el("ul", {}, ...n.needs.map(topicButton)) : el("p", { text: "None." }),
      exercises.length ? el("h3", { text: "Exercises" }) : null,
      exercises.length ? el("ul", {}, ...exercises.map(([text, href]) => el("li", {}, el("a", { href, text })))) : null,
      n.labs.length ? el("h3", { text: "Laboratories" }) : null,
      n.labs.length ? el("ul", {}, ...n.labs.map((l) => el("li", {},
        el("a", { href: `${data.labs}#lab-${l.slug}`, text: l.title }), l.passed ? " ✓ passed" : ""))) : null,
      el("h3", { text: "Next" }), el("p", { text: action(n) }),
      fold,
    ].filter(Boolean));
  }

  function pick(id, move) {
    selected = id;
    draw();
    details(id);
    if (move) centre(id);
    if (matchMedia("(max-width: 900px)").matches) $("map-details").scrollIntoView({ block: "nearest" });
  }

  // --- input ---------------------------------------------------------------------------------
  const pointers = new Map();
  let drag = null;
  const gap = () => { const [a, b] = [...pointers.values()]; return Math.hypot(a.x - b.x, a.y - b.y); };
  graph.addEventListener("pointerdown", (event) => {
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    const topic = event.target.closest(".topic");
    drag = pointers.size === 2 ? { pinch: gap() }
      : { x: event.clientX, y: event.clientY, vx: view.x, vy: view.y, id: topic?.dataset.id, moved: false };
    graph.setPointerCapture(event.pointerId);
  });
  graph.addEventListener("pointermove", (event) => {
    if (!pointers.has(event.pointerId) || !drag) return;
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (drag.pinch) {
      if (pointers.size < 2) return;
      const next = gap(), [a, b] = [...pointers.values()];
      zoom(next / drag.pinch, (a.x + b.x) / 2, (a.y + b.y) / 2);
      drag.pinch = next;
      return;
    }
    const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
    if (Math.hypot(dx, dy) > 4) drag.moved = true;
    if (drag.moved) { view.x = drag.vx + dx; view.y = drag.vy + dy; apply(); }
  });
  const release = (event) => {
    pointers.delete(event.pointerId);
    if (pointers.size) return;
    if (drag?.id && !drag.moved && event.type === "pointerup") pick(drag.id);
    drag = null;
  };
  graph.addEventListener("pointerup", release);
  graph.addEventListener("pointercancel", release);
  graph.addEventListener("wheel", (event) => {
    event.preventDefault();
    zoom(event.deltaY < 0 ? 1.15 : 1 / 1.15, event.clientX, event.clientY);
  }, { passive: false });
  graph.addEventListener("focusin", (event) => {
    const topic = event.target.closest(".topic");
    if (topic && !drag) reveal(topic.dataset.id);
  });
  graph.addEventListener("keydown", (event) => {
    const topic = event.target.closest(".topic");
    if (!topic) return;
    const id = topic.dataset.id;
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); pick(id); return; }
    const level = byId.get(id).level;
    const shown = visible();
    const column = shown.filter((n) => n.level === level).sort((a, b) => places.get(a.id).y - places.get(b.id).y);
    const at = column.findIndex((n) => n.id === id);
    const to = {
      ArrowLeft: byId.get(id).needs.find((p) => places.has(p)),
      ArrowRight: dependents(id).find((p) => places.has(p)),
      ArrowUp: column[at - 1]?.id,
      ArrowDown: column[at + 1]?.id,
    }[event.key];
    if (to) { event.preventDefault(); layer.querySelector(`.topic[data-id="${CSS.escape(to)}"]`).focus({ preventScroll: true }); reveal(to); }
  });

  $("map-search").addEventListener("input", (event) => {
    const wanted = event.target.value.trim().toLowerCase();
    document.querySelectorAll("#map-list li[data-id]").forEach((li) => {
      li.hidden = !byId.get(li.dataset.id).title.toLowerCase().includes(wanted);
    });
    const found = wanted && data.nodes.find((n) => n.title.toLowerCase().startsWith(wanted))
      || wanted.length > 2 && data.nodes.find((n) => n.title.toLowerCase().includes(wanted));
    if (found && visible().includes(found)) pick(found.id, !$("kmap").hidden);
  });
  document.querySelectorAll("input[data-area]").forEach((box) => box.addEventListener("change", () => {
    const area = box.dataset.area;
    box.checked ? hiddenAreas.delete(area) : hiddenAreas.add(area);
    document.querySelector(`[data-list="${area}"]`).hidden = !box.checked;
    draw();
    start();
  }));
  document.querySelectorAll("[data-pick]").forEach((b) => b.addEventListener("click", () => pick(b.dataset.pick)));

  function showList(list) {
    $("map-list").hidden = !list;
    $("kmap").hidden = list;
    const button = document.querySelector('[data-map="view"]');
    button.setAttribute("aria-pressed", String(list));
    if (!list) { draw(); start(); }
  }
  // Open at a readable size on what comes next; Fit shows the whole chain.
  function start() {
    const id = selected || data.next;
    if (id && places.has(id)) centre(id);
    else fit();
  }
  document.querySelector(".map-tools").addEventListener("click", (event) => {
    const command = event.target.closest("[data-map]")?.dataset.map;
    if (command === "zoomin") zoom(1.25);
    else if (command === "zoomout") zoom(0.8);
    else if (command === "fit") fit();
    else if (command === "view") showList(!$("kmap").hidden);
    else if (command === "next" && data.next) { folded.clear(); pick(data.next, true); }
  });

  // On a phone the list is the easier way in; the graph is one button away.
  showList(matchMedia("(max-width: 700px)").matches);
  new ResizeObserver(() => { if (!$("kmap").hidden && !selected) start(); }).observe($("kmap"));
})();
