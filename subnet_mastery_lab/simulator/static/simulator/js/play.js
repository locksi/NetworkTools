// Sending pings and replaying the events the server produced, one at a time.
// Nothing here invents a step: each animation is one event from the simulation.
"use strict";
(() => {
  const { s, config, commands, listeners, post, queue, flush, message, device, types, el, table, svg } = Sim;
  const $ = (id) => document.getElementById(id);
  const run = { result: null, index: 0, timer: null, paused: false, tables: null };
  const copy = (v) => JSON.parse(JSON.stringify(v));

  function options(select, entries) {
    const previous = select.value;
    select.replaceChildren(...entries.map(([value, text]) => new Option(text, value)));
    if (entries.some(([value]) => value === previous)) select.value = previous;
  }

  const addressed = (d) => [...d.interfaces.map((i) => [i.name, i.ip]),
    ...(d.subinterfaces || []).map((i) => [`${i.parent}.${i.number}`, i.ip]),
    ...(d.svis || []).map((i) => [`Vlan${i.vlan}`, i.ip])].filter(([, ip]) => ip);

  function fillForm() {
    const sources = s.doc.devices.filter((d) => !types[d.type].bridges || types[d.type].routes);
    options($("ping-source"), sources.map((d) => [d.id, d.name]));
    const source = device($("ping-source").value);
    options($("ping-iface"), [["", "automatic"],
      ...(source ? addressed(source).map(([name, ip]) => [name, `${name} (${ip})`]) : [])]);
    $("addresses").replaceChildren(...s.doc.devices.flatMap((d) => addressed(d)
      .map(([name, ip]) => new Option(`${d.name} ${name}`, ip))));
  }
  listeners.render.push(fillForm);
  $("ping-source").addEventListener("change", fillForm);

  function stop() {
    clearTimeout(run.timer);
    run.timer = null;
  }

  function clear(note) {
    stop();
    run.result = null;
    run.index = 0;
    Sim.hooks.log([]);
    $("detail").replaceChildren();
    $("results").replaceChildren(note ? el("p", { class: "muted", text: note }) : "");
    $("counter").textContent = "";
    $("packets").replaceChildren();
  }
  listeners.changed.push(() => {
    if (run.result) clear("The network changed, so the earlier results were cleared.");
  });

  // On a small screen, bring the canvas into view so the packets can be watched.
  const watchCanvas = () => { if (Sim.phone.matches) $("canvas").scrollIntoView({ block: "start", behavior: "smooth" }); };

  async function send(stepping) {
    Sim.showPanel("events", true);
    if (!(await flush())) return;
    const request = {
      source: $("ping-source").value, iface: $("ping-iface").value,
      destination: $("ping-destination").value.trim(), count: Number($("ping-count").value),
    };
    await queue(async () => {
      const reply = await post(config.urls.ping, { document: s.doc, ...request });
      message(reply.warning);
      clear();
      Sim.setState(reply.state);
      run.result = reply;
      run.paused = stepping;
      $("pause").textContent = stepping ? "Resume" : "Pause";
      run.tables = copy(reply.before);
      // Routing tables do not change during a ping; MAC and ARP entries appear as they are learned.
      s.tables = run.tables;
      Sim.render();
      watchCanvas();
      if (stepping) advance();
      else play();
    });
  }

  function learn(event) {
    const item = event.learn;
    if (!item) return;
    const rows = run.tables[item.device][item.table];
    const key = item.table === "mac" ? "mac" : "ip";
    const entry = item.table === "mac" ? { mac: item.key, port: item.port } : { ip: item.key, mac: item.mac, port: item.port };
    const at = rows.findIndex((r) => r[key] === item.key);
    if (at < 0) rows.push(entry);
    else rows[at] = entry;
  }

  const duration = () => [1600, 1100, 750, 450, 220][Number($("speed").value) - 1];

  function animate(event) {
    const layer = $("packets");
    layer.replaceChildren();
    document.querySelectorAll(".node.active").forEach((n) => n.classList.remove("active"));
    document.querySelector(`.node[data-id="${event.device}"]`)?.classList.add("active");
    if (!event.peer) return;
    const from = device(event.device);
    const to = device(event.peer);
    const dot = svg("g", { class: `packet ${event.protocol.toLowerCase()}` });
    dot.append(svg("circle", { r: 11 }), svg("text", { y: 4 }, { ARP: "A", BPDU: "B" }[event.protocol] || "I"));
    if (event.pdu?.tag) {
      dot.append(svg("rect", { x: -20, y: -28, width: 40, height: 14, rx: 3, class: "tag-flag" }),
        svg("text", { y: -18, class: "tag-text" }, `tag ${event.pdu.tag.vlan}`));
    }
    layer.append(dot);
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const length = duration() * 0.8;
    const begin = performance.now();
    const frame = (now) => {
      const t = still ? 1 : Math.min(1, (now - begin) / length);
      dot.setAttribute("transform", `translate(${from.x + (to.x - from.x) * t} ${from.y + (to.y - from.y) * t})`);
      if (t < 1 && dot.isConnected) requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
  }

  const inspect = (event) => {
    Sim.hooks.select(event);
    Sim.hooks.inspect(event, $("detail"));
  };

  function show() {
    const events = run.result.events;
    Sim.hooks.log(events.slice(0, run.index), (event) => { inspect(event); animate(event); });
    $("counter").textContent = `Event ${run.index} of ${events.length}`;
    $("jump").max = events.length;
    $("jump").value = run.index;
    if (run.index >= events.length) finish();
  }

  // Convergence passes with time; a fault in the configuration or cabling does not.
  function settling() {
    return Object.entries(s.state?.stp || {}).flatMap(([id, info]) => Object.entries(info.ports)
      .filter(([, p]) => p.state === "listening" || p.state === "learning")
      .map(([port]) => `${device(id)?.name} ${port}`));
  }

  function verdict(success) {
    const waiting = settling();
    if (waiting.length) {
      const wait = el("button", { type: "button", class: "ghost", text: "Let 30 seconds pass" });
      wait.addEventListener("click", () => Sim.hooks.advance(30));
      return el("div", { class: "notice converging" },
        el("p", { text: `Temporary: Spanning Tree is still converging on ${waiting.join(", ")}. Traffic through these ports is held until they forward.` }), wait);
    }
    const blocks = s.state?.stp && Object.keys(s.state.stp).length;
    return success || !blocks ? null
      : el("p", { class: "muted", text: "Spanning Tree has settled, so waiting will not fix this: check the configuration and cabling." });
  }

  function finish() {
    const r = run.result;
    if (!r.results) return; // a BPDU playback has no ping outcome
    $("results").replaceChildren(
      el("p", { class: r.success ? "ok" : "bad" }, el("strong", {
        text: `${r.success ? "Ping succeeded" : "Ping failed"}: ${r.sent} sent, ${r.received} received.` })),
      ...r.results.map((x) => el("div", { class: "outcome" },
        el("p", { text: `Request ${x.seq} — the host sees: “${x.host_message}”` }),
        x.ok ? null : el("p", { class: "diagnosis", text: `Simulator diagnosis: ${x.explanation}` }))),
      ...[verdict(r.success)].filter(Boolean));
    s.tables = Sim.s.state.tables;
    Sim.render();
  }

  function advance() {
    if (!run.result) return;
    const events = run.result.events;
    if (run.index >= events.length) { show(); return; }
    const event = events[run.index];
    run.index += 1;
    learn(event);
    s.tables = run.tables;
    Sim.render();
    show();
    inspect(event);
    animate(event);
  }

  function play() {
    stop();
    advance();
    if (run.result && run.index < run.result.events.length && !run.paused) {
      run.timer = setTimeout(play, duration());
    }
  }

  function setPaused(value) {
    run.paused = value;
    $("pause").textContent = value ? "Resume" : "Pause";
    if (value) stop();
  }

  function rewind(to) {
    if (!run.result) return;
    setPaused(true);
    run.tables = copy(run.result.before);
    run.result.events.slice(0, to).forEach(learn);
    run.index = to;
    s.tables = run.tables;
    Sim.render();
    $("results").replaceChildren();
    show();
    if (to) { inspect(run.result.events[to - 1]); animate(run.result.events[to - 1]); }
    else { $("detail").replaceChildren(); $("packets").replaceChildren(); Sim.hooks.select(null); }
  }

  // Spanning Tree: replay the BPDU exchange, and let simulated seconds pass.
  Sim.hooks.bpdus = () => queue(async () => {
    const reply = await post(config.urls.stp, { document: s.doc });
    Sim.showPanel("events", true);
    clear();
    run.result = { events: reply.events, results: null, before: copy(s.state.tables) };
    run.tables = copy(s.state.tables);
    run.paused = false;
    $("pause").textContent = "Pause";
    if (!reply.events.length) { clear("No switch is running Spanning Tree with a neighbour to talk to."); return; }
    watchCanvas();
    play();
  });
  Sim.hooks.advance = (seconds) => queue(async () => {
    const reply = await post(config.urls.tick, { document: s.doc, seconds });
    Sim.setState(reply.state);
    clear(`${seconds} simulated seconds have passed (clock ${reply.state.clock} s).`);
    Sim.render();
  });
  $("jump").addEventListener("change", () => {
    if (run.result) rewind(Math.max(0, Math.min(run.result.events.length, Number($("jump").value) || 0)));
  });

  $("ping-form").addEventListener("submit", (event) => { event.preventDefault(); send(false); });
  Object.assign(commands, {
    stepping: () => send(true),
    start: () => send(false),
    step: () => {
      if (!run.result) { send(true); return; }
      Sim.showPanel("events", true);
      setPaused(true);
      advance();
    },
    back: () => rewind(Math.max(0, run.index - 1)),
    restart: () => rewind(0),
    pause: () => {
      if (!run.result) return;
      setPaused(!run.paused);
      if (!run.paused) play();
    },
    converge: () => Sim.hooks.advance(30),
    bpdus: () => Sim.hooks.bpdus(),
    resetsim: () => queue(async () => {
      const reply = await post(config.urls.reset, { document: s.doc });
      Sim.setState(reply.state);
      clear("Simulation reset: MAC tables, ARP caches and events are cleared. Configuration is unchanged.");
      Sim.render();
    }),
    tick: () => queue(async () => {
      const reply = await post(config.urls.tick, { document: s.doc });
      Sim.setState(reply.state);
      clear(`Five simulated minutes have passed (clock ${reply.state.clock}s). Old table entries have expired.`);
      Sim.render();
    }),
  });
})();
