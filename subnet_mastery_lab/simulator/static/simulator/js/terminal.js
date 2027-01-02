// Device terminals. The server runs every command against the simulated network;
// this script only collects lines and shows what came back.
"use strict";
(() => {
  const { s, config, el, post, queue, flush, device, types, select } = Sim;
  const $ = (id) => document.getElementById(id);
  const panes = $("term-panes");
  if (!panes) return;

  const terms = [];       // {id, device, prompt, mode, history, at, node, tab}
  let active = null;
  const prefs = { size: 13, times: false, explain: true, packets: "animate" };
  try { Object.assign(prefs, JSON.parse(localStorage.getItem("term-prefs"))); } catch { /* keep the defaults */ }
  const remember = () => localStorage.setItem("term-prefs", JSON.stringify(prefs));

  const input = (t) => t.node.querySelector(".term-input");
  const log = (t) => t.node.querySelector(".term-log");
  const scroller = (t) => t.node.querySelector(".term-scroll");
  const toEnd = (t) => { scroller(t).scrollTop = scroller(t).scrollHeight; };

  function write(t, text, cls = "") {
    log(t).append(el("div", { class: `term-row ${cls}`, text: text || " " }));
    while (log(t).childElementCount > 2000) log(t).firstElementChild.remove();
  }

  function setPrompt(t, prompt) {
    t.prompt = prompt;
    t.node.querySelector(".term-prompt").textContent = prompt;
  }

  function show(t) {
    active = t;
    terms.forEach((other) => {
      other.node.hidden = other !== t;
      other.tab.setAttribute("aria-selected", String(other === t));
    });
    $("term-none").hidden = terms.length > 0;
    if (t) toEnd(t);
  }

  function add(info) {
    const node = $("term-template").content.firstElementChild.cloneNode(true);
    const t = { id: info.session, device: info.device, mode: info.mode, profile: info.profile, history: [...(info.history || [])], node };
    t.at = t.history.length;
    t.tab = el("button", { type: "button", role: "tab", class: "term-tab", text: info.title });
    t.tab.addEventListener("click", () => { show(t); input(t).focus(); });
    terms.push(t);
    panes.append(node);
    $("term-tabs").append(t.tab);
    input(t).id = `term-in-${t.id}`;
    input(t).setAttribute("aria-label", `Command line of ${info.title}`);
    t.node.querySelector(".term-prompt").htmlFor = input(t).id;
    setPrompt(t, info.prompt);
    (info.banner || []).forEach((line) => write(t, line));
    input(t).addEventListener("keydown", (event) => key(t, event));
    input(t).addEventListener("paste", (event) => paste(t, event));
    scroller(t).addEventListener("click", () => { if (!String(window.getSelection())) input(t).focus(); });
    return t;
  }

  function reveal() {
    Sim.showPanel("events", true);
    Sim.dock.show("terminal");
  }

  const open = (id) => queue(async () => {
    const chosen = device(id);
    reveal();
    if (!chosen) return;
    const existing = terms.find((t) => t.device === id);
    if (existing) { show(existing); input(existing).focus(); return; }
    const info = await post(config.urls.cli, { action: "open", device: id, document: s.doc, revision: s.revision });
    const t = add(info);
    show(t);
    input(t).focus();
  });

  function close(t) {
    queue(() => post(config.urls.cli, { action: "close", session: t.id }));
    const at = terms.indexOf(t);
    terms.splice(at, 1);
    t.node.remove();
    t.tab.remove();
    show(terms[Math.max(0, at - 1)] || null);
  }

  // --- talking to the server -----------------------------------------------------------------
  const ask = (t, body) => post(config.urls.cli, { session: t.id, document: s.doc, revision: s.revision, ...body });

  async function send(t, lines) {
    input(t).value = "";
    if (!config.cli.only && !(await flush())) return;     // a half-filled properties form counts first
    return queue(async () => {
      let reply;
      try {
        reply = await ask(t, { action: "run", lines });
      } catch (error) {
        write(t, `${t.prompt}${lines[0]}`);
        write(t, error.message, "term-error");
        toEnd(t);
        return;
      }
      for (const entry of reply.entries) {
        if (entry.clear) log(t).replaceChildren();
        else {
          const time = prefs.times ? `[${new Date().toLocaleTimeString()}] ` : "";
          write(t, `${time}${entry.prompt}${entry.line}`, "term-echo");
        }
        [...entry.output, ...entry.log].forEach((line) => write(t, line));
        if (entry.note) write(t, entry.note, "term-note");
        if (entry.explain && prefs.explain) {
          const link = el("a", { href: entry.explain.url, target: "_blank", rel: "noopener", text: "Reference" });
          log(t).append(el("div", { class: "term-explain" }, el("strong", { text: entry.explain.title }),
            ...entry.explain.points.map((text) => el("p", { text })), link));
        }
        if (entry.line.trim() && t.history[t.history.length - 1] !== entry.line) t.history.push(entry.line);
      }
      t.at = t.history.length;
      t.mode = reply.mode;
      setPrompt(t, reply.prompt);
      if (reply.document) Sim.adopt(reply.document, reply.state || s.state, reply.revision);
      else if (reply.state) { Sim.setState(reply.state); Sim.render(); }
      toEnd(t);
      if (reply.runs.length) t.animation = Sim.hooks.runs(reply.runs, { animate: prefs.packets === "animate" });
      if (reply.closed) { write(t, "Connection closed.", "term-note"); input(t).disabled = true; }
    });
  }

  function assist(t, action, line) {
    return queue(async () => {
      const reply = await ask(t, { action, line });
      if (action === "complete") input(t).value = reply.line;
      else {
        write(t, `${t.prompt}${line}?`, "term-echo");
        reply.output.forEach((text) => write(t, text));
        toEnd(t);
      }
    });
  }

  function recall(t, step) {
    t.at = Math.max(0, Math.min(t.history.length, t.at + step));
    input(t).value = t.history[t.at] || "";
  }

  function cancel(t) {
    write(t, `${t.prompt}${input(t).value}^C`, "term-echo");
    input(t).value = "";
    t.animation?.skip();
    toEnd(t);
  }

  let leaving = false;    // Escape, then Tab, leaves the terminal with the keyboard
  function key(t, event) {
    const box = input(t);
    const letter = event.ctrlKey && !event.altKey ? event.key.toLowerCase() : "";
    const ios = t.profile === "ios";     // only those command lines answer ?
    if (event.key === "Tab") {
      if (event.shiftKey || leaving) { leaving = false; return; }
      event.preventDefault();
      if (box.value.trim()) assist(t, "complete", box.value);
    } else if (event.key === "Escape") { leaving = true; event.stopPropagation(); return; }
    else if (event.key === "Enter") { event.preventDefault(); send(t, [box.value]); }
    else if (event.key === "?" && ios) { event.preventDefault(); assist(t, "help", box.value); }
    else if (event.key === "ArrowUp" || letter === "p") { event.preventDefault(); recall(t, -1); }
    else if (event.key === "ArrowDown" || letter === "n") { event.preventDefault(); recall(t, 1); }
    else if (letter === "l") { event.preventDefault(); log(t).replaceChildren(); }
    else if (letter === "c" && box.selectionStart === box.selectionEnd && !String(window.getSelection())) {
      event.preventDefault();
      cancel(t);
    } else if (letter === "z" && String(t.mode).startsWith("config")) { event.preventDefault(); send(t, ["end"]); }
    leaving = false;
    event.stopPropagation();    // editor shortcuts do not apply while typing a command
  }

  // Several pasted lines are entered one after another.
  function paste(t, event) {
    const text = event.clipboardData?.getData("text") || "";
    if (!/[\r\n]/.test(text.replace(/[\r\n]+$/, ""))) return;
    event.preventDefault();
    const box = input(t);
    const whole = box.value.slice(0, box.selectionStart) + text + box.value.slice(box.selectionEnd);
    send(t, whole.replace(/[\r\n]+$/, "").split(/\r\n|\r|\n/));
  }

  // --- the bar above the terminals -------------------------------------------------------------
  const menu = $("term-devices");
  menu.addEventListener("beforetoggle", (event) => {
    if (event.newState !== "open") return;
    const buttons = s.doc.devices.map((d) => {
      const button = el("button", { type: "button", class: "ghost", text: `${d.name} — ${types[d.type].label || d.type}` });
      button.addEventListener("click", () => { menu.hidePopover(); open(d.id); });
      return button;
    });
    menu.replaceChildren(...(buttons.length ? buttons : [el("p", { class: "muted", text: "Add a device first." })]));
  });

  function size(step) {
    prefs.size = Math.max(11, Math.min(22, prefs.size + step));
    $("term-size").textContent = `${prefs.size} px`;
    panes.style.setProperty("--term-size", `${prefs.size}px`);
    remember();
  }
  document.querySelectorAll("#term-settings [data-size]").forEach((b) => b.addEventListener("click", () => size(Number(b.dataset.size))));
  const times = document.querySelector('[data-setting="times"]');
  times.checked = prefs.times;
  times.addEventListener("change", () => { prefs.times = times.checked; remember(); });
  const explain = document.querySelector('[data-setting="explain"]');
  explain.checked = prefs.explain && config.cli.explain;
  explain.disabled = !config.cli.explain;
  $("term-explain-note").hidden = config.cli.explain;
  explain.addEventListener("change", () => { prefs.explain = explain.checked; remember(); });
  document.querySelectorAll('[name="term-packets"]').forEach((radio) => {
    radio.checked = radio.value === prefs.packets;
    radio.addEventListener("change", () => { prefs.packets = radio.value; remember(); });
  });
  size(0);

  const dockArea = document.querySelector('[data-area="events"]');
  document.querySelectorAll("[data-term]").forEach((button) => button.addEventListener("click", () => {
    const what = button.dataset.term;
    if (what === "help") $("term-help").showModal();
    else if (what === "full") {
      if (document.fullscreenElement) document.exitFullscreen();
      else dockArea.requestFullscreen?.().catch(() => Sim.message("This browser would not open full screen."));
    } else if (what === "close" && active) close(active);
  }));
  document.addEventListener("fullscreenchange", () => document.querySelector('[data-term="full"]')
    .setAttribute("aria-pressed", String(document.fullscreenElement === dockArea)));

  // Keys a touch keyboard lacks.
  const KEYS = [["Tab", (t) => assist(t, "complete", input(t).value)], ["?", (t) => assist(t, "help", input(t).value)],
    ["↑", (t) => recall(t, -1)], ["↓", (t) => recall(t, 1)], ["Ctrl+C", cancel], ["end", (t) => send(t, ["end"])]];
  $("term-keys").replaceChildren(...KEYS.map(([text, run]) => {
    const button = el("button", { type: "button", class: "ghost", text });
    button.addEventListener("click", () => { if (active) { run(active); input(active).focus(); } });
    return button;
  }));

  // --- from the canvas -------------------------------------------------------------------------
  function selected() {
    const ids = [...s.selected];
    if (ids.length === 1) { open(ids[0]); return; }
    reveal();
    menu.showPopover();
  }
  document.querySelectorAll('[data-cmd="terminal"]').forEach((b) => b.addEventListener("click", selected));
  $("canvas").addEventListener("keydown", (event) => {
    const node = event.target.closest?.(".node");
    if (!node || event.key.toLowerCase() !== "t" || event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    select([node.dataset.id]);
    open(node.dataset.id);
  });

  Sim.terminal = { open };
  (config.cli.sessions || []).forEach(add);
  show(terms[0] || null);
})();
