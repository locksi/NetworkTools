// Draws prerequisite lines behind the knowledge map and highlights a topic's chain.
(function () {
  "use strict";
  const map = document.getElementById("kmap");
  if (!map) return;
  const svg = map.querySelector("svg");
  const nodes = new Map(Array.from(map.querySelectorAll(".map-node"), (n) => [n.dataset.id, n]));
  const needs = (node) => node.dataset.needs.split("|").filter(Boolean);

  function draw() {
    const box = map.getBoundingClientRect();
    svg.setAttribute("width", box.width);
    svg.setAttribute("height", box.height);
    svg.textContent = "";
    for (const [id, node] of nodes) {
      const to = node.getBoundingClientRect();
      for (const parent of needs(node)) {
        const from = nodes.get(parent).getBoundingClientRect();
        const x1 = from.x + from.width / 2 - box.x, y1 = from.bottom - box.y;
        const x2 = to.x + to.width / 2 - box.x, y2 = to.y - box.y;
        const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
        path.setAttribute("d", `M${x1},${y1} C${x1},${(y1 + y2) / 2} ${x2},${(y1 + y2) / 2} ${x2},${y2}`);
        path.dataset.from = parent;
        path.dataset.to = id;
        svg.appendChild(path);
      }
    }
  }

  function highlight(node) {
    const chain = new Set();
    const walk = (id) => { if (!chain.has(id)) { chain.add(id); needs(nodes.get(id)).forEach(walk); } };
    if (node) walk(node.dataset.id);
    for (const [id, other] of nodes) other.classList.toggle("chain", chain.has(id));
    for (const path of svg.children) path.classList.toggle("chain", chain.has(path.dataset.to));
  }

  for (const node of nodes.values()) {
    node.addEventListener("mouseenter", () => highlight(node));
    node.addEventListener("mouseleave", () => highlight(null));
    node.addEventListener("focusin", () => highlight(node));
    node.addEventListener("focusout", () => highlight(null));
  }
  new ResizeObserver(draw).observe(map);
})();
