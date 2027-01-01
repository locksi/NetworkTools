// Optional canvas overlays. Each one adds words or symbols as well as colour.
"use strict";
(() => {
  const { s, listeners, svg, types, el, render, device } = Sim;
  const DEFAULT = { 1: "#7c8698", 10: "#2563c9", 20: "#1b8a4b", 30: "#c96a11", 40: "#7b3fbf", 99: "#b59a00" };
  const on = { vlans: true, labels: true, domains: false, stp: true, routing: false };

  Sim.vlanColor = (id) => s.state?.vlans?.find((v) => v.id === id)?.color || DEFAULT[id]
    || `#${[0, 2, 4].map((n) => (60 + ((id * [97, 57, 37][n / 2]) % 150)).toString(16).padStart(2, "0")).join("")}`;

  const bar = document.getElementById("overlays");
  [["vlans", "VLAN colours"], ["labels", "Link labels"], ["domains", "Broadcast domains"],
    ["stp", "Spanning tree"], ["routing", "Routing boundaries"]].forEach(([key, label]) => {
    const box = el("input", { type: "checkbox", id: `overlay-${key}` });
    box.checked = on[key];
    box.addEventListener("change", () => { on[key] = box.checked; render(); });
    bar.append(el("label", {}, box, ` ${label}`));
  });
  const key = document.getElementById("overlay-key");

  const node = (id) => document.querySelector(`#nodes .node[data-id="${id}"]`);
  const tag = (group, y, text, cls) => group.append(svg("text", { y, class: `overlay-text ${cls}` }, text));

  listeners.render.push(() => {
    const state = s.state;
    key.replaceChildren();
    if (!state) return;
    const vlanMatters = state.uses_vlans;
    state.links.forEach((info, index) => {
      const group = document.querySelector(`#links .link[data-link="${index}"]`);
      const link = s.doc.links[index];
      if (!group || !link) return;
      const a = device(link.a[0]);
      const b = device(link.b[0]);
      const wire = group.querySelector(".wire");
      if (on.vlans && vlanMatters && info.kind === "access" && info.status === "up") wire.style.stroke = Sim.vlanColor(info.vlans[0]);
      if (on.vlans && vlanMatters && info.kind === "trunk") {
        group.classList.add("trunk");
        group.insertBefore(svg("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: "trunk-core" }), wire.nextSibling);
      }
      if (on.labels && vlanMatters && info.label) {
        group.append(svg("text", { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 + 18, class: "link-label", "aria-hidden": "true" },
          info.kind === "access" ? `VLAN ${info.vlans[0]}` : info.label));
      }
      if (on.stp) {
        [link.a, link.b].forEach(([id, port], end) => {
          const p = state.stp[id]?.ports[port];
          if (!p || p.role === "edge") return;
          const length = Math.hypot(b.x - a.x, b.y - a.y) || 1;
          const inset = Math.min(0.2, 40 / length);
          const t = end ? 1 - inset : inset;
          const short = p.state === "forwarding" || p.role === "blocked"
            ? { root: "R", designated: "D", blocked: "B" }[p.role] : p.state === "listening" ? "LIS" : p.state === "learning" ? "LRN" : "BLK";
          const x = a.x + (b.x - a.x) * t;
          const y = a.y + (b.y - a.y) * t;
          group.append(svg("rect", { x: x - 11, y: y - 8, width: 22, height: 15, rx: 3, class: `role ${p.role}` }),
            svg("text", { x, y: y + 3, class: "role-text", "aria-hidden": "true" }, short));
        });
      }
    });
    s.doc.devices.forEach((d) => {
      const group = node(d.id);
      if (!group) return;
      if (on.stp && state.stp[d.id]?.is_root && Object.keys(state.stp).length > 1) tag(group, -36, "★ ROOT BRIDGE", "root");
      const member = state.members?.[d.id];
      if (on.vlans && vlanMatters && member && !types[d.type].routes) {
        const numbers = Object.values(member).filter(Boolean);
        if (numbers.length) {
          group.querySelector(".halo").style.stroke = group.classList.contains("selected") ? "" : Sim.vlanColor(numbers[0]);
          tag(group, -36, `VLAN ${numbers.join(",")}`, "member");
        }
      }
      if (on.routing && state.routers.includes(d.id)) {
        group.prepend(svg("rect", { x: -40, y: -40, width: 80, height: 80, class: "boundary" }));
        tag(group, -46, "L3 boundary", "boundary-label");
      }
    });
    if (on.domains) {
      state.domains.forEach((domain, n) => {
        const label = `BD${n + 1}`;
        const done = new Set();
        domain.members.forEach(([id]) => {
          if (done.has(id)) return;
          done.add(id);
          const group = node(id);
          if (!group) return;
          const count = group.querySelectorAll(".domain").length;
          group.append(svg("text", { x: 34, y: -14 + count * 13, class: "overlay-text domain" }, label));
        });
        key.append(el("li", { text: `${label}${domain.vlans.length ? ` (VLAN ${domain.vlans.join("/")})` : ""}: ${domain.members
          .map(([id, port]) => `${device(id).name} ${port}`).join(", ")}` }));
      });
    } else if (on.vlans && vlanMatters) {
      state.vlans.forEach((v) => key.append(el("li", {}, el("span", { class: "swatch", style: `background:${Sim.vlanColor(v.id)}` }),
        ` VLAN ${v.id} ${v.name}`)));
    }
  });
})();
