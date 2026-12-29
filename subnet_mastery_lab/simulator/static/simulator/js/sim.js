// The topology editor: canvas, palette, configuration panel and server calls.
// The browser only draws and collects input. The server validates every change
// and makes every networking decision.
"use strict";
const Sim = (() => {
  const config = JSON.parse(document.getElementById("sim-config").textContent);
  const types = Object.fromEntries(config.types.map((t) => [t.code, t]));
  const csrf = document.querySelector("input[name=csrfmiddlewaretoken]").value;
  const $ = (id) => document.getElementById(id);
  const root = $("sim");
  const canvas = $("canvas");
  const NS = "http://www.w3.org/2000/svg";
  const copy = (value) => JSON.parse(JSON.stringify(value));
  const newId = () => "d" + Math.random().toString(36).slice(2, 10);
  const listeners = { changed: [], network: [], render: [] };
  const hooks = {};   // filled in by the switch, inspector and playback scripts

  const s = {
    doc: config.document, saved: JSON.stringify(config.document), revision: config.revision,
    state: null, tables: null, selected: new Set(), link: null, undo: [], redo: [],
    view: { x: 60, y: 60, k: 1 }, snap: true, multi: false, connecting: null, placing: null,
  };

  const device = (id) => s.doc.devices.find((d) => d.id === id);
  const cableOf = (id, port) => s.doc.links.findIndex((l) =>
    (l.a[0] === id && l.a[1] === port) || (l.b[0] === id && l.b[1] === port));
  const freePorts = (id) => types[device(id).type].ports.filter((p) => cableOf(id, p) < 0);
  const shape = (doc) => JSON.stringify([doc.devices.map((d) => ({ ...d, x: 0, y: 0 })), doc.links]);

  function message(text) {
    const box = $("sim-message");
    box.textContent = text || "";
    box.hidden = !text;
  }

  async function post(url, body) {
    const response = await fetch(url, {
      method: "POST", headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({ error: `The server answered ${response.status}.` }));
    if (!response.ok) throw new Error(data.error || "That did not work.");
    return data;
  }

  // Requests run one at a time, so a later edit never overtakes an earlier one.
  let chain = Promise.resolve();
  const queue = (job) => (chain = chain.then(job).catch((error) => { message(error.message); return false; }));

  function setState(state) {
    s.state = state;
    s.tables = state.tables;
  }

  function accept(document_, state) {
    const changed = shape(document_) !== shape(s.doc);
    s.doc = document_;
    setState(state);
    s.selected = new Set([...s.selected].filter(device));
    if (s.link !== null && s.link >= s.doc.links.length) s.link = null;
    if (changed) listeners.changed.forEach((fn) => fn());
    render();
  }

  // Every edit goes through here: change a copy, let the server check it, keep it if valid.
  function apply(change) {
    return queue(async () => {
      const next = copy(s.doc);
      change(next);
      if (JSON.stringify(next) === JSON.stringify(s.doc)) return true;
      let reply;
      try {
        reply = await post(config.urls.analyse, { document: next });
      } catch (error) {
        render();
        throw error;
      }
      message("");
      s.undo.push(copy(s.doc));
      if (s.undo.length > 100) s.undo.shift();
      s.redo = [];
      accept(reply.document, reply.state);
      return true;
    });
  }

  function travel(from, to) {
    return queue(async () => {
      if (!from.length) return;
      const target = from[from.length - 1];
      const reply = await post(config.urls.analyse, { document: target });
      from.pop();
      to.push(copy(s.doc));
      message("");
      accept(reply.document, reply.state);
    });
  }

  const refresh = () => queue(async () => {
    const reply = await post(config.urls.analyse, { document: s.doc });
    s.doc = reply.document;
    setState(reply.state);
    render();
  });

  // --- saving ----------------------------------------------------------------
  const dirty = () => JSON.stringify(s.doc) !== s.saved;
  function markSaved(revision, document_) {
    s.revision = revision;
    s.doc = document_;
    s.saved = JSON.stringify(document_);
    render();
  }
  const save = () => queue(async () => {
    const reply = await post(config.urls.save, { document: s.doc, revision: s.revision });
    message("");
    markSaved(reply.revision, reply.document);
    return true;
  });
  function saveAs() {
    const name = window.prompt("Name for the copy", `${config.name} (copy)`);
    if (name === null) return;
    queue(async () => {
      const reply = await post(config.urls.saveas, { document: s.doc, name });
      s.saved = JSON.stringify(s.doc); // the copy holds the changes
      window.location.href = reply.url;
    });
  }
  window.addEventListener("beforeunload", (event) => { if (dirty()) event.preventDefault(); });

  // --- editing operations -----------------------------------------------------
  const snap = (v) => (s.snap ? Math.round(v / 20) * 20 : Math.round(v));

  function freeSpot(x, y, doc = s.doc) {
    while (doc.devices.some((d) => Math.abs(d.x - x) < 70 && Math.abs(d.y - y) < 60)) x += 100;
    return { x: snap(x), y: snap(y) };
  }

  function uniqueName(prefix, doc) {
    const used = new Set(doc.devices.map((d) => d.name.toLowerCase()));
    let n = 1;
    while (used.has(`${prefix}${n}`.toLowerCase())) n += 1;
    return `${prefix}${n}`;
  }

  function place(type, point) {
    const id = newId();
    return apply((doc) => {
      const spot = freeSpot(point.x, point.y, doc);
      const extra = types[type].bridges ? { stp: { enabled: true } } : {};
      doc.devices.push({ id, type, name: uniqueName(types[type].prefix, doc), ...spot, ...extra });
    }).then((ok) => { if (ok && device(id)) select([id]); });
  }

  function remove() {
    if (s.link !== null) {
      const index = s.link;
      s.link = null;
      return apply((doc) => doc.links.splice(index, 1));
    }
    const gone = new Set(s.selected);
    if (!gone.size) return Promise.resolve();
    s.selected.clear();
    return apply((doc) => {
      doc.devices = doc.devices.filter((d) => !gone.has(d.id));
      doc.links = doc.links.filter((l) => !gone.has(l.a[0]) && !gone.has(l.b[0]));
    });
  }

  function duplicate() {
    const ids = [...s.selected];
    if (!ids.length) return;
    const made = [];
    apply((doc) => {
      for (const id of ids) {
        const twin = copy(doc.devices.find((d) => d.id === id));
        twin.id = newId();
        twin.name = uniqueName(types[twin.type].prefix, doc);
        twin.x += 40;
        twin.y += 80;
        twin.interfaces.forEach((i) => delete i.mac); // the server issues new ones
        made.push(twin.id);
        doc.devices.push(twin);
      }
    }).then((ok) => ok && select(made));
  }

  function move(ids, dx, dy) {
    return apply((doc) => doc.devices.forEach((d) => {
      if (ids.has(d.id)) { d.x = snap(d.x + dx); d.y = snap(d.y + dy); }
    }));
  }

  const connect = (a, b) => apply((doc) => doc.links.push({ a, b }));

  // --- connecting -------------------------------------------------------------
  function choosePort(id) {
    const ports = freePorts(id);
    if (!ports.length) {
      message(`${device(id).name} has no free interface.`);
      return Promise.resolve(null);
    }
    if (ports.length === 1) return Promise.resolve(ports[0]);
    const dialog = $("port-dialog");
    $("port-title").textContent = `Choose an interface on ${device(id).name}`;
    $("port-select").replaceChildren(...ports.map((p) => new Option(p, p)));
    dialog.returnValue = "cancel";
    dialog.showModal();
    $("port-select").focus();
    return new Promise((resolve) => dialog.addEventListener("close",
      () => resolve(dialog.returnValue === "ok" ? $("port-select").value : null), { once: true }));
  }

  function setConnecting(value) {
    s.connecting = value;
    s.placing = null;
    root.querySelector('[data-cmd="connect"]').setAttribute("aria-pressed", String(value !== null));
    hint(value === null ? "" : value.from
      ? `Cable from ${device(value.from[0]).name} ${value.from[1]}: now choose the second device.`
      : "Choose the first device to cable (Escape cancels).");
    render();
  }

  async function pick(id) {
    const current = s.connecting;
    if (current.from && current.from[0] === id) return message("A cable needs two different devices.");
    message("");
    const port = await choosePort(id);
    if (!port || s.connecting !== current) return;
    if (!current.from) {
      setConnecting({ from: [id, port] });
    } else {
      setConnecting(null);
      await connect(current.from, [id, port]);
    }
  }

  const hint = (text) => { $("hint-line").textContent = text; };

  // --- selection and view ------------------------------------------------------
  function select(ids, add = false) {
    if (!add) s.selected.clear();
    ids.forEach((id) => (add && s.selected.has(id) && ids.length === 1 ? s.selected.delete(id) : s.selected.add(id)));
    s.link = null;
    render();
  }

  const toWorld = (clientX, clientY) => {
    const box = canvas.getBoundingClientRect();
    return { x: (clientX - box.left - s.view.x) / s.view.k, y: (clientY - box.top - s.view.y) / s.view.k };
  };
  const centre = () => {
    const box = canvas.getBoundingClientRect();
    return toWorld(box.left + box.width / 2, box.top + box.height / 2);
  };
  const applyView = () => $("view").setAttribute("transform",
    `translate(${s.view.x} ${s.view.y}) scale(${s.view.k})`);

  function zoom(factor, at) {
    const box = canvas.getBoundingClientRect();
    const px = at ? at.x - box.left : box.width / 2;
    const py = at ? at.y - box.top : box.height / 2;
    const k = Math.min(2.5, Math.max(0.3, s.view.k * factor));
    s.view.x = px - (px - s.view.x) * (k / s.view.k);
    s.view.y = py - (py - s.view.y) * (k / s.view.k);
    s.view.k = k;
    applyView();
  }

  function fit() {
    const box = canvas.getBoundingClientRect();
    if (!s.doc.devices.length || !box.width) return;
    const xs = s.doc.devices.map((d) => d.x);
    const ys = s.doc.devices.map((d) => d.y);
    const width = Math.max(...xs) - Math.min(...xs) + 130;
    const height = Math.max(...ys) - Math.min(...ys) + 130;
    s.view.k = Math.min(1.4, Math.max(0.3, Math.min(box.width / width, box.height / height)));
    s.view.x = box.width / 2 - ((Math.max(...xs) + Math.min(...xs)) / 2) * s.view.k;
    s.view.y = box.height / 2 - ((Math.max(...ys) + Math.min(...ys)) / 2) * s.view.k;
    applyView();
  }

  // --- drawing ----------------------------------------------------------------
  function svg(tag, attributes = {}, text) {
    const element = document.createElementNS(NS, tag);
    Object.entries(attributes).forEach(([k, v]) => element.setAttribute(k, v));
    if (text !== undefined) element.textContent = text;
    return element;
  }

  function drawLinks(positions = {}) {
    const layer = $("links");
    layer.replaceChildren();
    const at = (id) => positions[id] || device(id);
    s.doc.links.forEach((link, index) => {
      const a = at(link.a[0]);
      const b = at(link.b[0]);
      const status = s.state ? s.state.links[index]?.status || "up" : "up";
      const group = svg("g", {
        class: `link ${status}${s.link === index ? " selected" : ""}`, tabindex: "0", role: "button",
        "data-link": index,
        "aria-label": `Cable ${device(link.a[0]).name} ${link.a[1]} to ${device(link.b[0]).name} ${link.b[1]}, ${status}`,
      });
      group.append(svg("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: "wide-hit" }),
        svg("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: "wire" }));
      const along = (t) => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t });
      [[link.a[1], 0.27], [link.b[1], 0.73]].forEach(([port, t]) => {
        const p = along(t);
        group.append(svg("text", { x: p.x, y: p.y - 4, class: "port-label" }, port));
      });
      if (status !== "up") {
        const mid = along(0.5);
        group.append(svg("circle", { cx: mid.x, cy: mid.y, r: 9, class: "badge" }),
          svg("text", { x: mid.x, y: mid.y + 4, class: "badge-text" }, { down: "✕", warning: "!", blocked: "⛔", converging: "…" }[status] || "!"));
      }
      layer.append(group);
    });
  }

  function drawNodes() {
    const layer = $("nodes");
    const focused = document.activeElement?.closest?.(".node")?.dataset.id;
    layer.replaceChildren();
    s.doc.devices.forEach((d) => {
      const cabled = s.doc.links.some((l) => l.a[0] === d.id || l.b[0] === d.id);
      const classes = ["node", s.selected.has(d.id) ? "selected" : "", d.power ? "" : "off",
        cabled ? "" : "uncabled", s.connecting?.from?.[0] === d.id ? "source" : ""];
      const group = svg("g", {
        class: classes.join(" "), tabindex: "0", role: "button", "data-id": d.id,
        transform: `translate(${d.x} ${d.y})`, "aria-pressed": String(s.selected.has(d.id)),
        "aria-label": `${d.name}, ${types[d.type].label}${d.power ? "" : ", powered off"}${cabled ? "" : ", no cable"}`,
      });
      group.append(svg("circle", { r: 31, class: "halo" }),
        svg("use", { href: `#icon-${d.type}`, x: -24, y: -24, width: 48, height: 48 }),
        svg("text", { y: 42, class: "name" }, d.name));
      if (!d.power) group.append(svg("text", { y: -30, class: "state" }, "off"));
      const addresses = d.interfaces.filter((i) => i.ip).map((i) => `${i.ip}/${i.prefix}`);
      addresses.slice(0, 2).forEach((text, n) => group.append(svg("text", { y: 56 + n * 12, class: "address" }, text)));
      layer.append(group);
    });
    if (focused) layer.querySelector(`[data-id="${focused}"]`)?.focus();
  }

  // --- properties panel ----------------------------------------------------------
  const panel = root.querySelector('[data-area="props"]');
  function el(tag, attributes = {}, ...children) {
    const element = document.createElement(tag);
    Object.entries(attributes).forEach(([k, v]) => {
      if (k === "text") element.textContent = v;
      else if (v === true) element.setAttribute(k, "");
      else if (v !== false && v !== null && v !== undefined) element.setAttribute(k, v);
    });
    element.append(...children.filter((c) => c !== null && c !== undefined));
    return element;
  }
  const button = (text, run, cls = "ghost") => {
    const b = el("button", { type: "button", class: cls, text });
    b.addEventListener("click", run);
    return b;
  };
  const field = (label, name, value, extra = {}) =>
    el("label", { class: "field" }, el("span", { text: label }),
      el("input", { type: "text", name, value, spellcheck: "false", autocomplete: "off", ...extra }));
  const check = (label, name, value) => {
    const box = el("input", { type: "checkbox", name });
    box.checked = value;
    return el("label", { class: "check" }, box, ` ${label}`);
  };
  const table = (head, rows, empty) => rows.length
    ? el("div", { class: "scroll" }, el("table", {},
      el("thead", {}, el("tr", {}, ...head.map((h) => el("th", { text: h })))),
      el("tbody", {}, ...rows.map((r) => el("tr", {}, ...r.map((v) => el("td", { class: "mono", text: String(v) })))))))
    : el("p", { class: "muted", text: empty });

  const stateOf = (id, port) => s.state?.interfaces?.[id]?.[port] || "disconnected";
  const stateText = (state) => s.state?.state_text?.[state] || state;
  const peerOf = (id, port) => {
    const index = cableOf(id, port);
    if (index < 0) return null;
    const link = s.doc.links[index];
    const other = link.a[0] === id && link.a[1] === port ? link.b : link.a;
    return { index, text: `${device(other[0]).name} ${other[1]}` };
  };
  const stateDot = (state) => el("span", {
    class: `dot ${state === "up" ? "up" : state === "disconnected" ? "none" : "down"}`,
    text: `${state === "up" ? "●" : state === "disconnected" ? "◌" : "✕"} ${stateText(state)}`,
  });

  // Wraps a table with a filter box.
  const searches = {};
  function searchable(box, label) {
    if (!box.querySelector("table")) return box;
    const input = el("input", { type: "search", "aria-label": label, placeholder: label, value: searches[label] || "" });
    const filter = () => {
      searches[label] = input.value;
      const wanted = input.value.trim().toLowerCase();
      box.querySelectorAll("tbody tr").forEach((row) => {
        const text = [...row.cells].map((c) => c.querySelector("input[type=text]")?.value ?? c.textContent).join(" ");
        row.hidden = !text.toLowerCase().includes(wanted);
      });
    };
    input.addEventListener("input", filter);
    filter();
    return el("div", {}, input, box);
  }

  const HELP = {
    hostname: "The name shown on the canvas and in events. It does not affect forwarding.",
    power: "A powered-off device sends and receives nothing.",
    enabled: "A shut down interface carries no traffic even with a cable in it.",
    mode: "Access: one VLAN, untagged, for end devices. Trunk: many VLANs on one link, tagged. Routed: a layer 3 port with its own address.",
    access: "The VLAN that untagged frames arriving on an access port belong to. The VLAN must exist on the switch.",
    native: "The one VLAN a trunk carries without a tag. Both ends must agree, or traffic leaks between VLANs.",
    allowed: "Which VLANs may cross this trunk, for example 10,20 or 30-40. Others are filtered in both directions.",
    cost: "Spanning Tree adds this cost to paths that arrive on the port. Lower totals are preferred. Default 19.",
    routed: "A routed port does not switch. It behaves like a router interface.",
    vlanid: "1 to 4094. VLAN 1 is the default and cannot be removed.",
    vlanname: "A label for people. Switches match VLANs by number only.",
    mactable: "Learned from the source address of arriving frames, separately in each VLAN.",
    stp: "Spanning Tree blocks redundant links so that frames cannot circulate for ever.",
    priority: "The lowest priority wins the root election; ties go to the lowest MAC. Multiples of 4096.",
    bridgeid: "Bridge ID is priority then MAC address. Port ID is port priority then port number.",
    states: "After a change a port listens for 15 s, learns addresses for 15 s, then forwards.",
    svi: "A switch virtual interface is the switch's own layer 3 foot in a VLAN, used as the hosts' gateway.",
    iprouting: "Without IP routing the switch answers on its own addresses but forwards nothing between VLANs.",
    mask: "The prefix length tells which addresses are on this network.",
    route: "A network reached through another router. 0.0.0.0/0 is the default route.",
    nexthop: "The neighbouring router's address on a network this device is directly connected to.",
    subif: "A logical interface on one physical port, one per VLAN, each with its own subnet.",
    encapsulation: "The VLAN whose 802.1Q tag this subinterface receives and sends. Without it the subinterface stays down.",
  };
  function help(topic) {
    if (!HELP[topic]) return "";
    const tip = el("span", { class: "help-text", role: "note", hidden: true, text: HELP[topic] });
    const mark = el("button", { type: "button", class: "help", text: "?", title: HELP[topic], "aria-label": `Help: ${HELP[topic]}`, "aria-expanded": "false" });
    mark.addEventListener("click", (event) => {
      event.preventDefault();
      tip.hidden = !tip.hidden;
      mark.setAttribute("aria-expanded", String(!tip.hidden));
    });
    return el("span", { class: "help-wrap" }, mark, tip);
  }

  // The properties panel can be widened by dragging its edge or with the arrow keys.
  const sizer = document.getElementById("sizer");
  let width = Number(localStorage.getItem("props-width")) || 0;
  const resize = (next) => {
    width = Math.max(260, Math.min(640, next));
    root.style.setProperty("--props-width", `${width}px`);
    localStorage.setItem("props-width", width);
    sizer.setAttribute("aria-valuenow", String(width));
  };
  if (width) resize(width);
  sizer.addEventListener("pointerdown", (event) => {
    sizer.setPointerCapture(event.pointerId);
    const right = panel.getBoundingClientRect().right;
    const move_ = (e) => resize(right - e.clientX);
    sizer.addEventListener("pointermove", move_);
    sizer.addEventListener("pointerup", () => sizer.removeEventListener("pointermove", move_), { once: true });
  });
  sizer.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: 30, ArrowRight: -30 }[event.key];
    if (step) { event.preventDefault(); resize((width || panel.offsetWidth) + step); }
  });

  let form = null;
  let formDirty = false;

  function readForm(d, data) {
    return apply((doc) => {
      const target = doc.devices.find((x) => x.id === d.id);
      target.name = data.get("name");
      target.power = data.has("power");
      target.interfaces.forEach((i) => {
        i.enabled = data.has(`enabled:${i.name}`);
        i.ip = data.get(`ip:${i.name}`).trim();
        i.prefix = data.get(`prefix:${i.name}`).trim() || null;
      });
      if (data.has("gateway")) { target.gateway = data.get("gateway").trim(); target.dns = data.get("dns").trim(); }
      if (types[d.type].routes) {
        const destination = (data.get("route-prefix") || "").trim();
        const hop = (data.get("route-hop") || "").trim();
        if (destination || hop) target.routes.push({ prefix: destination, next_hop: hop });
      }
    });
  }

  // Apply anything typed but not yet applied before it matters (ping, save, check).
  async function flush() {
    if (formDirty && form) {
      const [d, data] = [form.device, new FormData(form.element)];
      formDirty = false;
      const ok = await readForm(d, data);
      if (!ok) formDirty = true;
      return ok;
    }
    await chain;
    return true;
  }

  function deviceForm(d) {
    const kind = types[d.type];
    const element = el("form", { class: "device-form", novalidate: true, autocomplete: "off" });
    element.append(field("Hostname", "name", d.name, { maxlength: 24 }), check("Powered on", "power", d.power));
    d.interfaces.forEach((i) => {
      const peer = peerOf(d.id, i.name);
      const set = el("fieldset", {}, el("legend", { text: i.name }),
        el("p", {}, stateDot(stateOf(d.id, i.name))),
        field("IPv4 address", `ip:${i.name}`, i.ip, { maxlength: 15, inputmode: "decimal" }),
        field("Subnet mask or /prefix", `prefix:${i.name}`, i.prefix === null ? "" : `/${i.prefix}`, { maxlength: 15 }),
        check("Interface enabled", `enabled:${i.name}`, i.enabled),
        el("p", { class: "muted", text: `MAC ${i.mac}` }));
      if (peer) {
        set.append(el("p", { text: `Cabled to ${peer.text}` }),
          button("Disconnect", () => apply((doc) => doc.links.splice(peer.index, 1))));
      }
      element.append(set);
    });
    if (kind.routes) {
      element.append(el("h3", { text: "Static routes" }),
        el("p", { class: "muted", text: "Use 0.0.0.0/0 for a default route." }));
      d.routes.forEach((r, n) => element.append(el("p", { class: "route" },
        el("span", { class: "mono", text: `${r.prefix} via ${r.next_hop}` }),
        button("Remove", () => apply((doc) => doc.devices.find((x) => x.id === d.id).routes.splice(n, 1))))));
      element.append(field("Destination network/prefix", "route-prefix", "", { maxlength: 18 }),
        field("Next hop", "route-hop", "", { maxlength: 15 }));
    } else {
      element.append(field("Default gateway", "gateway", d.gateway, { maxlength: 15 }),
        field("DNS server (stored; DNS is not simulated yet)", "dns", d.dns, { maxlength: 15 }));
    }
    element.append(el("button", { type: "submit", text: "Apply changes" }));
    element.addEventListener("input", () => { formDirty = true; });
    element.addEventListener("submit", (event) => {
      event.preventDefault();
      formDirty = true;
      flush();
    });
    return element;
  }

  function tablesFor(d) {
    const data = s.tables?.[d.id];
    const box = el("div", { class: "tables" });
    if (!data) return box;
    const clear = (label) => button(label, () => queue(async () => {
      setState((await post(config.urls.reset, { document: s.doc, device: d.id })).state);
      listeners.changed.forEach((fn) => fn());
      render();
    }));
    if (data.arp) {
      box.append(el("h3", { text: "ARP table" }),
        table(["IPv4", "MAC", "Interface"], data.arp.map((e) => [e.ip, e.mac, e.port]), "Empty."),
        clear("Clear ARP cache"), el("h3", { text: "Routing table" }),
        table(["Destination", "Via", "Interface", "Source"], data.routes.map((r) => [r.prefix,
          r.next_hop || "on link", r.iface || "—", r.active ? r.source : `${r.source}, inactive: ${r.why}`]),
        "No routes."));
    }
    return box;
  }

  let formKey = "";
  function drawPanel() {
    const ids = [...s.selected];
    if (s.link === null && ids.length === 1 && types[device(ids[0]).type].bridges) {
      formKey = "";
      form = null;
      formDirty = false;
      hooks.switchPanel(device(ids[0]), panel);
      return;
    }
    const key = s.link !== null ? `link${s.link}:${shape(s.doc)}` : `${ids.join()}:${shape(s.doc)}:${JSON.stringify(s.state?.interfaces)}`;
    // Keep what is being typed: rebuild the form only when the network or selection changes.
    if (key === formKey && form) {
      form.tables.replaceChildren(...tablesFor(form.device).childNodes);
      return;
    }
    formKey = key;
    form = null;
    formDirty = false;
    panel.replaceChildren(el("h2", { text: "Properties" }));
    if (s.link !== null) {
      const link = s.doc.links[s.link];
      panel.append(el("h3", { text: "Cable" }),
        el("p", { text: `${device(link.a[0]).name} ${link.a[1]} ↔ ${device(link.b[0]).name} ${link.b[1]}` }),
        el("p", { text: `State: ${s.state?.links[s.link]?.note || "unknown"}` }), button("Remove cable", remove, ""));
    } else if (ids.length > 1) {
      panel.append(el("p", { text: `${ids.length} devices selected.` }),
        el("div", { class: "row" }, button("Duplicate", duplicate), button("Delete", remove)));
    } else if (ids.length === 1) {
      const d = device(ids[0]);
      const element = deviceForm(d);
      const tables = tablesFor(d);
      form = { element, device: d, tables };
      const others = s.doc.devices.filter((o) => o.id !== d.id && freePorts(o.id).length);
      const to = el("select", { "aria-label": "Cable to device" }, ...others.map((o) => new Option(o.name, o.id)));
      panel.append(el("h3", { text: `${d.name} · ${types[d.type].label}` }),
        el("div", { class: "row" }, button("Duplicate", duplicate), button("Delete", remove)), element);
      if (types[d.type].routes) panel.append(hooks.routerExtra(d));
      if (others.length && freePorts(d.id).length) {
        panel.append(el("h3", { text: "Add a cable" }), el("div", { class: "row" }, to,
          button("Connect…", async () => {
            const first = await choosePort(d.id);
            const second = first && await choosePort(to.value);
            if (second) await connect([d.id, first], [to.value, second]);
          })));
      }
      panel.append(tables);
    } else {
      panel.append(el("p", { class: "muted", text: "Select a device or a cable to configure it." }));
    }
  }

  function render() {
    applyView();
    drawLinks();
    drawNodes();
    drawPanel();
    $("save-state").textContent = dirty() ? "Unsaved changes" : "Saved";
    root.querySelector('[data-cmd="undo"]').disabled = !s.undo.length;
    root.querySelector('[data-cmd="redo"]').disabled = !s.redo.length;
    (s.state?.warnings || []).forEach(message);
    listeners.render.forEach((fn) => fn());
  }

  // --- pointer input ------------------------------------------------------------
  const pointers = new Map();
  let drag = null;

  canvas.addEventListener("pointerdown", (event) => {
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    canvas.setPointerCapture(event.pointerId);
    if (pointers.size === 2) { drag = { kind: "pinch", gap: gap() }; return; }
    const node = event.target.closest(".node");
    const line = event.target.closest(".link");
    const start = { x: event.clientX, y: event.clientY };
    if (node) {
      const id = node.dataset.id;
      if (s.connecting) { drag = { kind: "pick", id, start }; return; }
      const add = event.shiftKey || event.ctrlKey || event.metaKey || s.multi;
      if (add) select([id], true);
      else if (!s.selected.has(id)) select([id]);
      drag = { kind: "move", start, moved: false };
    } else if (line) {
      s.selected.clear();
      s.link = Number(line.dataset.link);
      drag = null;
      render();
    } else if (s.placing) {
      drag = { kind: "place", start };
    } else if (event.shiftKey || s.multi) {
      drag = { kind: "band", start, from: toWorld(event.clientX, event.clientY) };
    } else {
      drag = { kind: "pan", start, origin: { ...s.view }, moved: false };
    }
  });

  const gap = () => {
    const [a, b] = [...pointers.values()];
    return Math.hypot(a.x - b.x, a.y - b.y);
  };

  canvas.addEventListener("pointermove", (event) => {
    if (!pointers.has(event.pointerId)) return;
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (!drag) return;
    if (drag.kind === "pinch" && pointers.size === 2) {
      const next = gap();
      zoom(next / drag.gap);
      drag.gap = next;
      return;
    }
    const dx = event.clientX - drag.start?.x;
    const dy = event.clientY - drag.start?.y;
    if (Math.hypot(dx, dy) > 4) drag.moved = true;
    if (drag.kind === "move" && drag.moved) {
      drag.dx = dx / s.view.k;
      drag.dy = dy / s.view.k;
      const positions = {};
      s.selected.forEach((id) => {
        const d = device(id);
        positions[id] = { x: d.x + drag.dx, y: d.y + drag.dy };
        $("nodes").querySelector(`[data-id="${id}"]`)
          .setAttribute("transform", `translate(${positions[id].x} ${positions[id].y})`);
      });
      drawLinks(positions);
    } else if (drag.kind === "pan" && drag.moved) {
      s.view.x = drag.origin.x + dx;
      s.view.y = drag.origin.y + dy;
      applyView();
    } else if (drag.kind === "band") {
      const to = toWorld(event.clientX, event.clientY);
      drag.box = { x: Math.min(to.x, drag.from.x), y: Math.min(to.y, drag.from.y),
        width: Math.abs(to.x - drag.from.x), height: Math.abs(to.y - drag.from.y) };
      const band = $("band");
      band.removeAttribute("hidden");
      Object.entries(drag.box).forEach(([k, v]) => band.setAttribute(k, v));
    }
  });

  function release(event) {
    pointers.delete(event.pointerId);
    const done = drag;
    if (pointers.size) return;
    drag = null;
    if (!done || event.type === "pointercancel") return;
    if (done.kind === "move" && done.moved) move(new Set(s.selected), done.dx, done.dy);
    else if (done.kind === "pick" && !done.moved) pick(done.id);
    else if (done.kind === "place" && !done.moved) {
      place(s.placing, toWorld(event.clientX, event.clientY));
      setPlacing(null);
    } else if (done.kind === "pan" && !done.moved) {
      s.selected.clear();
      s.link = null;
      render();
    } else if (done.kind === "band") {
      $("band").setAttribute("hidden", "");
      const b = done.box;
      if (b) {
        select(s.doc.devices.filter((d) => d.x >= b.x && d.x <= b.x + b.width && d.y >= b.y && d.y <= b.y + b.height)
          .map((d) => d.id));
      }
    }
  }
  canvas.addEventListener("pointerup", release);
  canvas.addEventListener("pointercancel", release);
  canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    zoom(event.deltaY < 0 ? 1.1 : 1 / 1.1, { x: event.clientX, y: event.clientY });
  }, { passive: false });

  // --- palette ---------------------------------------------------------------------
  function setPlacing(type) {
    s.placing = type;
    if (type) s.connecting = null;
    root.querySelectorAll(".palette").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.type === type)));
    hint(type ? `Tap the canvas to place a ${types[type].label.toLowerCase()} (Escape cancels).` : "");
  }

  root.querySelectorAll(".palette").forEach((b) => {
    const type = b.dataset.type;
    let ghost = null;
    let start = null;
    let dragged = false;
    b.addEventListener("pointerdown", (event) => {
      start = { x: event.clientX, y: event.clientY };
      dragged = false;
      b.setPointerCapture(event.pointerId);
    });
    b.addEventListener("pointermove", (event) => {
      if (!start || Math.hypot(event.clientX - start.x, event.clientY - start.y) < 10) return;
      dragged = true;
      if (!ghost) ghost = document.body.appendChild(el("div", { class: "ghost-device", text: types[type].label }));
      ghost.style.left = `${event.clientX}px`;
      ghost.style.top = `${event.clientY}px`;
    });
    b.addEventListener("pointerup", (event) => {
      ghost?.remove();
      ghost = null;
      start = null;
      if (!dragged) return;
      const over = document.elementFromPoint(event.clientX, event.clientY);
      if (over && canvas.contains(over)) place(type, toWorld(event.clientX, event.clientY));
    });
    b.addEventListener("click", (event) => {
      if (dragged) { dragged = false; return; }
      if (event.detail === 0) { // keyboard activation: add at the centre
        place(type, centre()).then(() => $("nodes").querySelector(".node.selected")?.focus());
      } else {
        setPlacing(s.placing === type ? null : type);
        if (s.placing && phone.matches) showPanel("devices", false); // uncover the canvas
      }
    });
  });

  $("search").addEventListener("input", (event) => {
    const wanted = event.target.value.trim().toLowerCase();
    root.querySelectorAll(".palette").forEach((b) => { b.hidden = !b.textContent.toLowerCase().includes(wanted); });
  });

  // --- keyboard ---------------------------------------------------------------
  let nudge = null;
  document.addEventListener("keydown", (event) => {
    const command = event.ctrlKey || event.metaKey;
    const key = event.key.toLowerCase();
    if (command && key === "s") { event.preventDefault(); flush().then((ok) => ok && save()); return; }
    if (event.target.closest("input, select, textarea, dialog")) return;
    if (command && key === "z") { event.preventDefault(); travel(event.shiftKey ? s.redo : s.undo, event.shiftKey ? s.undo : s.redo); return; }
    if (command && key === "y") { event.preventDefault(); travel(s.redo, s.undo); return; }
    if (command && key === "d") { event.preventDefault(); duplicate(); return; }
    if (key === "escape") { setPlacing(null); setConnecting(null); return; }
    const node = event.target.closest(".node");
    const line = event.target.closest(".link");
    if (node && (key === "enter" || key === " ")) {
      event.preventDefault();
      if (s.connecting) pick(node.dataset.id);
      else select([node.dataset.id], event.shiftKey || s.multi);
    } else if (line && (key === "enter" || key === " ")) {
      event.preventDefault();
      s.selected.clear();
      s.link = Number(line.dataset.link);
      render();
    } else if (event.target.closest("#canvas") || event.target === document.body) {
      if (node && key === "c") {
        setConnecting({ from: null });
        pick(node.dataset.id);
      } else if (key === "delete" || key === "backspace") {
        event.preventDefault();
        remove();
      } else if (key.startsWith("arrow") && s.selected.size) {
        event.preventDefault();
        const size = event.shiftKey ? 80 : 20;
        const [dx, dy] = { arrowleft: [-size, 0], arrowright: [size, 0], arrowup: [0, -size], arrowdown: [0, size] }[key];
        nudge = move(new Set(s.selected), dx, dy);
      }
    }
  });

  // --- toolbar and panels --------------------------------------------------------
  const commands = {
    save: () => flush().then((ok) => ok && save()),
    saveas: () => flush().then((ok) => ok && saveAs()),
    undo: () => travel(s.undo, s.redo),
    redo: () => travel(s.redo, s.undo),
    connect: () => setConnecting(s.connecting ? null : { from: null }),
    multi: (b) => { s.multi = !s.multi; b.setAttribute("aria-pressed", String(s.multi)); },
    zoomin: () => zoom(1.25),
    zoomout: () => zoom(0.8),
    fit,
    grid: (b) => {
      s.snap = !s.snap;
      b.setAttribute("aria-pressed", String(s.snap));
      $("grid").style.display = s.snap ? "" : "none";
    },
  };
  root.addEventListener("click", (event) => {
    const b = event.target.closest("[data-cmd]");
    if (b && commands[b.dataset.cmd]) commands[b.dataset.cmd](b);
    const toggle = event.target.closest("[data-panel]");
    if (toggle) {
      const opening = toggle.getAttribute("aria-pressed") !== "true";
      showPanel(toggle.dataset.panel, opening);
      if (opening && phone.matches && toggle.dataset.panel === "events") {
        root.querySelector('[data-area="events"]').scrollIntoView({ block: "nearest" });
      }
    }
  });

  const phone = window.matchMedia("(max-width: 900px)");
  function showPanel(name, open) {
    // On small screens devices, properties and lab are sheets: one at a time.
    const sheets = ["devices", "props", "lab"];
    const names = phone.matches && open ? (name === "events" ? [...sheets, name] : [...sheets]) : [name];
    names.forEach((n) => {
      if (phone.matches && n === "events" && name !== "events") return;
      const on = n === name ? open : false;
      root.querySelector(`[data-panel="${n}"]`)?.setAttribute("aria-pressed", String(on));
      root.classList.toggle(`hide-${n}`, !on);
    });
  }

  if (phone.matches) ["devices", "props", "events", "lab"].forEach((n) => showPanel(n, false));
  if (phone.matches && config.lab) showPanel("lab", true);
  window.addEventListener("DOMContentLoaded", () => refresh().then(fit));

  return {
    s, config, commands, listeners, post, queue, apply, flush, save, message, device, types, el, button, table,
    setState, markSaved, render, showPanel, phone, svg, fit, dirty, hooks, searchable, help, stateOf, stateDot,
    peerOf, remove, duplicate,
  };
})();
