// Sending pings and replaying the events the server produced, one at a time.
// Nothing here invents a step: each animation is one event from the simulation.
"use strict";
(() => {
  const { s, config, commands, listeners, post, queue, flush, message, device, types, el, table, svg } = Sim;
  const $ = (id) => document.getElementById(id);
  // command: what a terminal wants to hear while the packets of its command are shown.
  const run = { result: null, index: 0, timer: null, paused: false, tables: null, command: null };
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

  function report(...parts) {
    const box = $("results");
    box.replaceChildren(...parts);
    // Only a box that scrolls is a stop for the keyboard.
    box.toggleAttribute("tabindex", false);
    if (box.scrollHeight > box.clientHeight + 1) box.tabIndex = 0;
  }

  function clear(note) {
    stop();
    const waiting = run.command;
    run.command = null;
    waiting?.release();
    run.result = null;
    run.index = 0;
    Sim.hooks.log([]);
    $("detail").replaceChildren();
    report(note ? el("p", { class: "muted", text: note }) : "");
    $("counter").textContent = "";
    $("packets").replaceChildren();
  }
  listeners.changed.push(() => {
    if (run.result) clear("The network changed, so the earlier results were cleared.");
  });

  // On a small screen, bring the canvas into view so the packets can be watched.
  const watchCanvas = () => { if (Sim.phone.matches) $("canvas").scrollIntoView({ block: "start", behavior: "smooth" }); };

  function showEvents() {
    Sim.showPanel("events", true);
    Sim.dock.show("events");
  }

  async function send(stepping) {
    showEvents();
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
      setPaused(stepping);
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

  const LONGEST = 20000;      // milliseconds a command may be animated at most
  const duration = () => [1600, 1100, 750, 450, 220][Number($("speed").value) - 1];

  // Commands are shown faster than a ping from the form, where every step is the subject: the first
  // request at a third of the time, later ones, which mostly repeat it, at half of that.
  function pace() {
    if (!run.command) return duration();
    const { events } = run.result;
    const crossings = events.filter((e) => e.peer).length || 1;
    const later = run.index && events[run.index]?.request !== events[0].request;
    return Math.min(duration() / (later ? 6 : 3), LONGEST / crossings);
  }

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
    const length = pace() * 0.8;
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

  // Requests in a row that went the same way are reported once.
  function outcomes(results) {
    const groups = [];
    results.forEach((x) => {
      const last = groups[groups.length - 1];
      if (last && last.host_message === x.host_message && last.explanation === x.explanation) last.to = x.seq;
      else groups.push({ ...x, to: x.seq });
    });
    return groups.map((x) => el("div", { class: "outcome" },
      el("p", { text: `Request${x.to > x.seq ? `s ${x.seq} to ${x.to}` : ` ${x.seq}`} — the host sees: “${x.host_message}”` }),
      x.ok ? null : el("p", { class: "diagnosis", text: `Simulator diagnosis: ${x.explanation}` })));
  }

  const ENDED = { unreachable: "was told that the destination cannot be reached", silent: "got no more answers",
    max: "reached the highest hop count", "no-route": "found no route", loop: "went round in a loop" };

  function traced(r) {
    const who = (hop) => [...new Set(hop.replies.map((x) => x.from).filter(Boolean))].join(", ") || "no answer";
    return [el("p", { class: r.reached ? "ok" : "bad" }, el("strong", { text: r.reached
      ? `Traceroute reached ${r.destination} in ${r.hops.length} hop${r.hops.length === 1 ? "" : "s"}.`
      : `Traceroute ${ENDED[r.stopped] || "stopped"} after ${r.hops.length} hop${r.hops.length === 1 ? "" : "s"}.` })),
    el("p", { class: "outcome", text: r.hops.map((hop) => `${hop.ttl}: ${who(hop)}`).join(" · ") })];
  }

  function finish() {
    const r = run.result;
    if (!r.results && !r.hops) return; // a BPDU playback has no outcome
    const title = r.title ? el("p", { class: "muted", text: `${device(r.source)?.name || ""}: ${r.title}` }) : "";
    if (r.hops) report(title, ...traced(r), ...[verdict(r.reached)].filter(Boolean));
    else {
      report(title, el("p", { class: r.success ? "ok" : "bad" }, el("strong", {
        text: `${r.success ? "Ping succeeded" : "Ping failed"}: ${r.sent} sent, ${r.received} received.` })),
      ...outcomes(r.results), ...[verdict(r.success)].filter(Boolean));
    }
    s.tables = Sim.s.state.tables;
    Sim.render();
  }

  function advance() {
    if (!run.result) return;
    const events = run.result.events;
    if (run.index >= events.length) { show(); return; }
    const wait = pace();
    let event;
    do {    // for a command, what a device decides is shown together with the packet that follows
      event = events[run.index];
      run.index += 1;
      learn(event);
    } while (run.command && !event.peer && run.index < events.length);
    s.tables = run.tables;
    Sim.render();
    show();
    inspect(event);
    animate(event);
    const { command, index } = run;
    if (command) setTimeout(() => command.seen(index), wait * 0.8);     // when the packet has arrived
  }

  function play() {
    stop();
    const wait = pace();
    advance();
    if (run.result && run.index < run.result.events.length && !run.paused) {
      run.timer = setTimeout(play, wait);
    }
  }

  function setPaused(value) {
    run.paused = value;
    $("pause").classList.toggle("paused", value);
    $("pause").setAttribute("aria-label", value ? "Resume" : "Pause");
    $("pause").title = value ? "Resume" : "Pause";
    if (value) stop();
  }

  // --- packets of commands entered in a terminal --------------------------------------------
  // How many requests (of a ping) or hops (of a trace) are over once `index` events have been shown.
  function stepsIn(result) {
    const requests = [...new Set(result.events.map((e) => e.request))];
    const steps = result.hops ? result.hops.length : requests.length;
    return (index) => (index >= result.events.length ? steps
      : Math.floor((requests.indexOf(result.events[index].request) * steps) / requests.length));
  }

  function present(item, animated, onstep) {
    clear();
    run.result = { ...item.result, title: item.title, source: item.source, destination: item.destination };
    run.tables = copy(item.result.before);
    setPaused(false);
    const { events } = run.result;
    if (!animated || !events.length) {
      events.forEach(learn);
      run.index = events.length;
      show();
      return Promise.resolve();
    }
    return new Promise((resolve) => {
      const done = stepsIn(run.result);
      run.command = {
        seen: (index) => {
          onstep(done(index));
          if (index >= events.length) { run.command = null; resolve(); }
        },
        release: resolve,
      };
      play();
    });
  }

  // Shows the results of `runs` one after another. Answers { finished, skip }: a promise for the end,
  // and a function that shows everything at once.
  Sim.hooks.runs = (runs, { animate: wanted, onstep = () => {} }) => {
    let skipped = !wanted;
    const last = () => {
      const waiting = run.command;
      if (!waiting) return;
      stop();
      run.command = null;
      $("packets").replaceChildren();
      run.result.events.slice(run.index).forEach(learn);
      run.index = run.result.events.length;
      show();
      waiting.release();
    };
    const finished = (async () => {
      for (const [n, item] of runs.entries()) await present(item, !skipped, (step) => onstep(n, step));
    })();
    Sim.dock.mark("events", "●", " has new packets");
    return { finished, skip: () => { skipped = true; last(); } };
  };

  function rewind(to) {
    if (!run.result) return;
    setPaused(true);
    run.tables = copy(run.result.before);
    run.result.events.slice(0, to).forEach(learn);
    run.index = to;
    s.tables = run.tables;
    Sim.render();
    report();
    show();
    if (to) { inspect(run.result.events[to - 1]); animate(run.result.events[to - 1]); }
    else { $("detail").replaceChildren(); $("packets").replaceChildren(); Sim.hooks.select(null); }
  }

  // Spanning Tree: replay the BPDU exchange, and let simulated seconds pass.
  Sim.hooks.bpdus = () => queue(async () => {
    const reply = await post(config.urls.stp, { document: s.doc });
    showEvents();
    clear();
    run.result = { events: reply.events, results: null, before: copy(s.state.tables) };
    run.tables = copy(s.state.tables);
    setPaused(false);
    if (!reply.events.length) { clear("No switch is running Spanning Tree with a neighbour to talk to."); return; }
    watchCanvas();
    play();
  });
  // What happened to the whole network, for the results and for whoever is looking at a terminal.
  function announce(note) {
    clear(note);
    Sim.hooks.announced?.(note);
    Sim.render();
  }
  Sim.hooks.advance = (seconds) => queue(async () => {
    const reply = await post(config.urls.tick, { document: s.doc, seconds });
    Sim.setState(reply.state);
    announce(`${seconds} simulated seconds have passed (clock ${reply.state.clock} s).`);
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
      showEvents();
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
      announce("Simulation reset: MAC tables, ARP caches and events are cleared. Configuration is unchanged.");
    }),
    tick: () => queue(async () => {
      const reply = await post(config.urls.tick, { document: s.doc });
      Sim.setState(reply.state);
      announce(`Five simulated minutes have passed (clock ${reply.state.clock}s). Old table entries have expired.`);
    }),
  });
})();
