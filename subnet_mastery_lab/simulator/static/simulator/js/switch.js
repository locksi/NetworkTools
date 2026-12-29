// Tabbed configuration for switches and multilayer switches, and router subinterfaces.
// Every control sends the whole changed network to the server, which validates it.
"use strict";
(() => {
  const { s, hooks, apply, post, queue, types, el, button, table, searchable, stateDot, stateOf, peerOf,
    device, config, setState, render, listeners, remove, duplicate, help } = Sim;
  let tab = "Overview";
  let shown = "";
  const chosen = new Set();

  const edit = (id, change) => apply((doc) => change(doc.devices.find((d) => d.id === id), doc));
  const vlanName = (d, n) => d.vlans.find((v) => v.id === n)?.name;
  const vlanLabel = (d, n) => (vlanName(d, n) ? `${n} (${vlanName(d, n)})` : `${n} (missing)`);

  function input(label, value, onchange, topic, extra = {}) {
    const box = el("input", { type: "text", value: value ?? "", spellcheck: "false", autocomplete: "off", ...extra });
    if (onchange) box.addEventListener("change", () => onchange(box.value.trim()));
    return el("label", { class: "field" }, el("span", {}, label, help(topic)), box);
  }
  function choice(label, value, options, onchange, topic, name) {
    const box = el("select", { name }, ...options.map(([v, t]) => new Option(t, v)));
    box.value = String(value);
    if (onchange) box.addEventListener("change", () => onchange(box.value));
    return el("label", { class: "field" }, el("span", {}, label, help(topic)), box);
  }
  function toggle(label, value, onchange, topic) {
    const box = el("input", { type: "checkbox" });
    box.checked = value;
    box.addEventListener("change", () => onchange(box.checked));
    return el("p", { class: "check" }, el("label", {}, box, ` ${label}`), help(topic));
  }
  const grid = (head, rows, empty) => (rows.length
    ? el("div", { class: "scroll" }, el("table", {},
      el("thead", {}, el("tr", {}, ...head.map((h) => el("th", { text: h })))),
      el("tbody", {}, ...rows.map((r) => el("tr", {}, ...r.map((c) => el("td", {}, c instanceof Node ? c : String(c))))))))
    : el("p", { class: "muted", text: empty }));

  // --- tabs ---------------------------------------------------------------------------
  function overview(d) {
    const up = d.interfaces.filter((i) => stateOf(d.id, i.name) === "up");
    return [
      input("Hostname", d.name, (v) => edit(d.id, (x) => { x.name = v; }), "hostname", { maxlength: 24 }),
      toggle("Powered on", d.power, (v) => edit(d.id, (x) => { x.power = v; }), "power"),
      grid(["Item", "Value"], [["Type", types[d.type].label], ["Ports up", `${up.length} of ${d.interfaces.length}`],
        ["Trunk ports", d.interfaces.filter((i) => i.mode === "trunk").length], ["VLANs", d.vlans.length],
        ["Spanning tree", d.stp.enabled ? `on, priority ${d.stp.priority}` : "off"],
        ...(types[d.type].routes ? [["IP routing", d.ip_routing ? "enabled" : "disabled"]] : [])], ""),
    ];
  }

  function interfaces(d) {
    const l3 = types[d.type].routes;
    const rows = d.interfaces.map((i) => {
      const box = el("input", { type: "checkbox", "aria-label": `Select ${i.name}` });
      box.checked = chosen.has(i.name);
      box.addEventListener("change", () => { box.checked ? chosen.add(i.name) : chosen.delete(i.name); count(); });
      const mode = i.routed ? "routed" : i.mode;
      const detail = i.routed ? (i.ip ? `${i.ip}/${i.prefix}` : "no address")
        : i.mode === "access" ? `VLAN ${i.vlan}` : `native ${i.native}; ${i.allowed}`;
      return [box, i.name, stateDot(stateOf(d.id, i.name)), mode, detail, peerOf(d.id, i.name)?.text || "—"];
    });
    const tableBox = grid(["", "Port", "State", "Mode", "VLANs / address", "Connected to"], rows, "");
    const applyButton = button("", run, "");
    function count() {
      applyButton.textContent = `Apply to ${chosen.size} selected port${chosen.size === 1 ? "" : "s"}`;
      applyButton.disabled = !chosen.size;
    }
    const pick = (label, test) => button(label, () => {
      chosen.clear();
      d.interfaces.filter(test).forEach((i) => chosen.add(i.name));
      render();
    });
    const cabled = (i) => peerOf(d.id, i.name) !== null;
    const modes = [["", "leave as is"], ["access", "access"], ["trunk", "trunk"], ...(l3 ? [["routed", "routed (layer 3)"]] : [])];
    const form = el("form", { class: "device-form bulk", novalidate: true },
      el("h3", { text: "Configure selected ports" }),
      choice("Mode", "", modes, null, "mode", "mode"),
      choice("Administrative state", "", [["", "leave as is"], ["up", "enabled"], ["down", "shut down"]], null, "enabled", "admin"),
      input("Access VLAN", "", null, "access", { name: "vlan", inputmode: "numeric", maxlength: 4 }),
      input("Trunk native VLAN", "", null, "native", { name: "native", inputmode: "numeric", maxlength: 4 }),
      input("Trunk allowed VLANs", "", null, "allowed", { name: "allowed", placeholder: "all or 10,20,30-40" }),
      input("STP port cost", "", null, "cost", { name: "cost", inputmode: "numeric", placeholder: "blank keeps; 0 = default 19" }),
      ...(l3 ? [input("Routed port address", "", null, "routed", { name: "ip", maxlength: 15 }),
        input("Routed port mask", "", null, "routed", { name: "prefix", maxlength: 15 })] : []),
      applyButton);
    function run() {
      const data = Object.fromEntries(new FormData(form));
      edit(d.id, (x) => x.interfaces.filter((i) => chosen.has(i.name)).forEach((i) => {
        if (data.mode) { i.routed = data.mode === "routed"; if (data.mode !== "routed") i.mode = data.mode; }
        if (data.admin) i.enabled = data.admin === "up";
        ["vlan", "native", "allowed"].forEach((k) => { if (data[k].trim()) i[k] = data[k].trim(); });
        if (data.cost.trim()) i.cost = data.cost.trim() === "0" ? null : data.cost.trim();
        if (data.ip?.trim()) { i.ip = data.ip.trim(); i.prefix = data.prefix.trim(); }
      }));
    }
    form.addEventListener("submit", (event) => { event.preventDefault(); run(); });
    count();
    return [el("div", { class: "row" }, pick("Select cabled", cabled), pick("Select all", () => true), pick("Clear", () => false)),
      searchable(tableBox, "Search ports"), form];
  }

  function vlans(d) {
    const rows = d.vlans.map((v) => {
      const name = el("input", { type: "text", value: v.name, "aria-label": `VLAN ${v.id} name`, maxlength: 24 });
      name.addEventListener("change", () => edit(d.id, (x) => { x.vlans.find((y) => y.id === v.id).name = name.value; }));
      const active = el("input", { type: "checkbox", "aria-label": `VLAN ${v.id} active`, disabled: v.id === 1 });
      active.checked = v.active;
      active.addEventListener("change", () => edit(d.id, (x) => { x.vlans.find((y) => y.id === v.id).active = active.checked; }));
      const color = el("input", { type: "color", value: Sim.vlanColor(v.id), "aria-label": `VLAN ${v.id} colour` });
      color.addEventListener("change", () => edit(d.id, (x) => { x.vlans.find((y) => y.id === v.id).color = color.value; }));
      const ports = d.interfaces.filter((i) => !i.routed && i.mode === "access" && i.vlan === v.id && peerOf(d.id, i.name));
      return [v.id, name, active, color, ports.map((i) => i.name).join(", ") || "—",
        v.id === 1 ? "" : button("Delete", () => edit(d.id, (x) => { x.vlans = x.vlans.filter((y) => y.id !== v.id); }))];
    });
    const form = el("form", { class: "device-form", novalidate: true },
      el("h3", { text: "Create a VLAN" }),
      input("VLAN ID (1–4094)", "", null, "vlanid", { name: "id", inputmode: "numeric", maxlength: 4 }),
      input("Name", "", null, "vlanname", { name: "name", maxlength: 24 }),
      el("button", { type: "submit", text: "Create VLAN" }));
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const data = Object.fromEntries(new FormData(form));
      edit(d.id, (x) => x.vlans.push({ id: data.id.trim(), name: data.name.trim(), active: true }));
    });
    return [searchable(grid(["ID", "Name", "Active", "Colour", "Cabled access ports", ""], rows, ""), "Search VLANs"), form,
      el("p", { class: "muted", text: "Each switch keeps its own VLAN list. A VLAN must exist on every switch that carries it." })];
  }

  function trunks(d) {
    const ports = d.interfaces.filter((i) => i.mode === "trunk" && !i.routed);
    const parts = ports.map((i) => el("fieldset", {}, el("legend", { text: `${i.name} → ${peerOf(d.id, i.name)?.text || "no cable"}` }),
      input("Native VLAN", i.native, (v) => edit(d.id, (x) => { x.interfaces.find((y) => y.name === i.name).native = v; }), "native"),
      input("Allowed VLANs", i.allowed, (v) => edit(d.id, (x) => { x.interfaces.find((y) => y.name === i.name).allowed = v; }), "allowed"),
      el("p", { class: "muted", text: `Carries: ${s.state?.links[peerOf(d.id, i.name)?.index]?.vlans.join(", ") || "nothing while unplugged"}` })));
    const free = d.interfaces.filter((i) => i.mode !== "trunk" && !i.routed);
    const select = el("select", { "aria-label": "Port to make a trunk" },
      ...free.map((i) => new Option(`${i.name}${peerOf(d.id, i.name) ? ` → ${peerOf(d.id, i.name).text}` : ""}`, i.name)));
    const cabledFirst = free.find((i) => peerOf(d.id, i.name));
    if (cabledFirst) select.value = cabledFirst.name;
    return [...parts, parts.length ? null : el("p", { class: "muted", text: "No trunk ports yet." }),
      el("h3", { text: "Make a port a trunk" }), el("div", { class: "row" }, select, button("Set as trunk",
        () => edit(d.id, (x) => { x.interfaces.find((y) => y.name === select.value).mode = "trunk"; }), ""), help("mode"))];
  }

  const clearButton = (d, label) => button(label, () => queue(async () => {
    setState((await post(config.urls.reset, { document: s.doc, device: d.id })).state);
    listeners.changed.forEach((fn) => fn());
    render();
  }));

  function macTable(d) {
    const rows = (s.tables?.[d.id]?.mac || []).map((e) => [e.vlan, e.mac, e.port]);
    return [searchable(table(["VLAN", "MAC address", "Port"], rows, "Empty: nothing learned yet."), "Search MAC table"),
      clearButton(d, "Clear MAC table"), el("p", {}, "Entries age out after 300 simulated seconds.", help("mactable"))];
  }

  function spanningTree(d) {
    const info = s.state?.stp?.[d.id];
    const parts = [toggle("Spanning Tree enabled", d.stp.enabled, (v) => edit(d.id, (x) => { x.stp.enabled = v; }), "stp"),
      choice("Bridge priority", d.stp.priority, Array.from({ length: 16 }, (_, n) => [n * 4096, String(n * 4096)]),
        (v) => edit(d.id, (x) => { x.stp.priority = Number(v); }), "priority")];
    if (!info) return [...parts, el("p", { class: "muted", text: "This switch is not taking part in Spanning Tree." })];
    const ports = Object.entries(info.ports).map(([port, p]) => {
      const cost = el("input", { type: "text", value: d.interfaces.find((i) => i.name === port).cost ?? "",
        placeholder: String(p.cost || 19), size: 5, "aria-label": `${port} port cost`, inputmode: "numeric" });
      cost.addEventListener("change", () => edit(d.id, (x) => {
        x.interfaces.find((i) => i.name === port).cost = cost.value.trim() || null;
      }));
      const state = p.remaining ? `${p.state} (${p.remaining} s left)` : p.state;
      return [port, { root: "Root (R)", designated: "Designated (D)", blocked: "Blocked (B)", edge: "Edge (E)" }[p.role],
        state, p.role === "edge" ? "—" : cost, p.id];
    });
    parts.push(grid(["Item", "Value"], [["Bridge ID", info.id], ["Root ID", info.is_root ? `${info.root} (this switch)` : info.root],
      ["Root path cost", info.cost], ["Root port", info.root_port || "none"]], ""),
    el("p", {}, help("bridgeid"), " Ports"), grid(["Port", "Role", "State", "Cost", "Port ID"], ports, "No active ports."),
    ...Object.entries(info.ports).filter(([, p]) => p.why).map(([, p]) => el("p", { class: "muted", text: p.why })),
    el("div", { class: "row" }, button("Advance 15 s", () => hooks.advance(15)), button("Play the BPDU exchange", () => hooks.bpdus()), help("states")));
    return parts;
  }

  function routing(d) {
    const status = s.state?.l3?.[d.id] || {};
    const rows = d.svis.map((v) => {
      const change = (key) => (value) => edit(d.id, (x) => { x.svis.find((y) => y.vlan === v.vlan)[key] = value; });
      const problem = status[`Vlan${v.vlan}`]?.problem;
      return el("fieldset", {}, el("legend", { text: `Vlan${v.vlan}` }),
        el("p", { class: problem ? "bad" : "ok", text: problem ? `✕ down: ${problem}` : "● up" }),
        input("IPv4 address", v.ip, change("ip"), "svi"),
        input("Subnet mask or /prefix", v.prefix === null ? "" : `/${v.prefix}`, change("prefix"), "mask"),
        toggle("Enabled", v.enabled, change("enabled"), "enabled"),
        button("Remove", () => edit(d.id, (x) => { x.svis = x.svis.filter((y) => y.vlan !== v.vlan); })));
    });
    const add = el("form", { class: "device-form", novalidate: true }, el("h3", { text: "Add a VLAN interface (SVI)" }),
      input("VLAN ID", "", null, "svi", { name: "vlan", inputmode: "numeric", maxlength: 4 }),
      input("IPv4 address", "", null, "svi", { name: "ip", maxlength: 15 }),
      input("Subnet mask or /prefix", "", null, "mask", { name: "prefix", maxlength: 15 }),
      el("button", { type: "submit", text: "Add interface" }));
    add.addEventListener("submit", (event) => {
      event.preventDefault();
      const data = Object.fromEntries(new FormData(add));
      edit(d.id, (x) => x.svis.push({ vlan: data.vlan.trim(), ip: data.ip.trim(), prefix: data.prefix.trim() || null, enabled: true }));
    });
    const route = el("form", { class: "device-form", novalidate: true }, el("h3", { text: "Add a static route" }),
      input("Destination network/prefix", "", null, "route", { name: "prefix", maxlength: 18 }),
      input("Next hop", "", null, "nexthop", { name: "next_hop", maxlength: 15 }),
      el("button", { type: "submit", text: "Add route" }));
    route.addEventListener("submit", (event) => {
      event.preventDefault();
      const data = Object.fromEntries(new FormData(route));
      edit(d.id, (x) => x.routes.push({ prefix: data.prefix.trim(), next_hop: data.next_hop.trim() }));
    });
    const entry = s.tables?.[d.id] || {};
    return [toggle("IP routing enabled", d.ip_routing, (v) => edit(d.id, (x) => { x.ip_routing = v; }), "iprouting"),
      ...rows, add,
      el("p", { class: "muted", text: "Make a port routed, with its own address, on the Interfaces tab." }),
      ...d.routes.map((r, n) => el("p", { class: "route" }, el("span", { class: "mono", text: `${r.prefix} via ${r.next_hop}` }),
        button("Remove", () => edit(d.id, (x) => x.routes.splice(n, 1))))),
      route, el("h3", { text: "Routing table" }),
      table(["Destination", "Via", "Interface", "Source"], (entry.routes || []).map((r) => [r.prefix, r.next_hop || "on link",
        r.iface || "—", r.active ? r.source : `${r.source}, inactive: ${r.why}`]), "No routes."),
      el("h3", { text: "ARP table" }),
      table(["IPv4", "MAC", "Interface"], (entry.arp || []).map((e) => [e.ip, e.mac, e.port]), "Empty.")];
  }

  function diagnostics(d) {
    const all = s.state?.diagnostics;
    if (all === null) return [el("p", { class: "muted", text: "Diagnostics are hidden in this exercise: finding the problem is the point." })];
    const items = (all || []).filter((x) => x.device === d.id || !x.device);
    return [items.length ? el("ul", { class: "checks" }, ...items.map((x) => el("li", { class: x.severity === "error" ? "bad" : "warn",
      text: `${x.severity === "error" ? "✕" : "!"} ${x.text}` }))) : el("p", { class: "ok", text: "✓ No configuration problems found for this switch." })];
  }

  const TABS = { Overview: overview, Interfaces: interfaces, VLANs: vlans, Trunks: trunks, "MAC table": macTable,
    "Spanning Tree": spanningTree, Routing: routing, Diagnostics: diagnostics };

  hooks.switchPanel = (d, panel) => {
    if (shown !== d.id) { shown = d.id; chosen.clear(); }
    const names = Object.keys(TABS).filter((n) => n !== "Routing" || types[d.type].routes);
    if (!names.includes(tab)) tab = "Overview";
    const bar = el("div", { class: "tabs", role: "tablist", "aria-label": "Switch configuration" }, ...names.map((n) => {
      const b = el("button", { type: "button", role: "tab", "aria-selected": String(n === tab), class: "tab", text: n });
      b.addEventListener("click", () => { tab = n; render(); });
      return b;
    }));
    const scroll = panel.scrollTop;
    const focus = panel.contains(document.activeElement) ? document.activeElement.getAttribute("aria-label") : null;
    panel.replaceChildren(el("h2", { text: "Properties" }), el("h3", { text: `${d.name} · ${types[d.type].label}` }),
      el("div", { class: "row" }, button("Duplicate", duplicate), button("Delete", remove)), bar,
      el("div", { role: "tabpanel", class: "tables" }, ...TABS[tab](d).filter(Boolean)));
    panel.scrollTop = scroll;
    if (focus) panel.querySelector(`[aria-label="${focus}"]`)?.focus();
  };

  // --- router subinterfaces ------------------------------------------------------------
  hooks.routerExtra = (d) => {
    const status = s.state?.l3?.[d.id] || {};
    const key = (x, v) => x.parent === v.parent && x.number === v.number;
    const items = d.subinterfaces.map((v) => {
      const name = `${v.parent}.${v.number}`;
      const change = (field) => (value) => edit(d.id, (x) => { x.subinterfaces.find((y) => key(y, v))[field] = value; });
      const problem = status[name]?.problem;
      return el("fieldset", {}, el("legend", { text: name }),
        el("p", { class: problem ? "bad" : "ok", text: problem ? `✕ down: ${problem}` : "● up" }),
        input("802.1Q VLAN", v.vlan ?? "", change("vlan"), "encapsulation", { inputmode: "numeric", maxlength: 4 }),
        input("IPv4 address", v.ip, change("ip"), "subif"),
        input("Subnet mask or /prefix", v.prefix === null ? "" : `/${v.prefix}`, change("prefix"), "mask"),
        toggle("Native VLAN (untagged)", v.native, change("native"), "native"),
        toggle("Enabled", v.enabled, change("enabled"), "enabled"),
        button("Remove", () => edit(d.id, (x) => { x.subinterfaces = x.subinterfaces.filter((y) => !key(y, v)); })));
    });
    const add = el("form", { class: "device-form", novalidate: true }, el("h3", { text: "Add a subinterface" }),
      choice("Parent interface", d.interfaces[0].name, d.interfaces.map((i) => [i.name, i.name]), null, "subif", "parent"),
      input("Subinterface number", "", null, "subif", { name: "number", inputmode: "numeric", maxlength: 4 }),
      input("802.1Q VLAN", "", null, "encapsulation", { name: "vlan", inputmode: "numeric", maxlength: 4 }),
      input("IPv4 address", "", null, "subif", { name: "ip", maxlength: 15 }),
      input("Subnet mask or /prefix", "", null, "mask", { name: "prefix", maxlength: 15 }),
      el("button", { type: "submit", text: "Add subinterface" }));
    add.addEventListener("submit", (event) => {
      event.preventDefault();
      const data = Object.fromEntries(new FormData(add));
      edit(d.id, (x) => x.subinterfaces.push({ parent: data.parent, number: data.number.trim(), vlan: data.vlan.trim() || null,
        ip: data.ip.trim(), prefix: data.prefix.trim() || null, enabled: true }));
    });
    return el("div", { class: "subinterfaces" }, el("h3", { text: "Subinterfaces (router-on-a-stick)" }), ...items, add);
  };
})();
