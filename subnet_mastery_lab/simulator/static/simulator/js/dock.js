// The tabbed area at the bottom: terminals, packet events and diagnostics.
"use strict";
(() => {
  const { s, config, listeners, el, select, device } = Sim;
  const $ = (id) => document.getElementById(id);
  const root = document.querySelector('[data-area="events"]');
  const tabs = [...root.querySelectorAll("[data-dock]")];
  const KEY = "dock-tab";
  let current = "events";

  // The chosen tab belongs to one network, so that a network opened for the first time shows the ping form.
  function stored() {
    try {
      const { path, tab } = JSON.parse(localStorage.getItem(KEY)) || {};
      return path === window.location.pathname ? tab : "";
    } catch {
      return "";
    }
  }

  function show(name) {
    current = name;
    tabs.forEach((tab) => {
      const on = tab.dataset.dock === name;
      tab.setAttribute("aria-selected", String(on));
      tab.tabIndex = on ? 0 : -1;
      $(`dock-${tab.dataset.dock}`).hidden = !on;
    });
    root.querySelectorAll("[data-for]").forEach((bar) => { bar.hidden = bar.dataset.for !== name; });
    if (name !== "diagnostics") mark(name, "");     // that one is a count, not news
    localStorage.setItem(KEY, JSON.stringify({ path: window.location.pathname, tab: name }));
    dock.onshow.forEach((fn) => fn(name));
  }

  // A dot or a number on a tab, with words for people who do not see it.
  function mark(name, text, words = "") {
    if (text && name === current && name !== "diagnostics") return;
    const spot = $(`dock-tab-${name}`).querySelector(".dock-mark");
    if (spot.dataset.text === `${text}${words}`) return;
    spot.dataset.text = `${text}${words}`;
    spot.replaceChildren(...(text ? [el("span", { "aria-hidden": "true", text }), el("span", { class: "sr", text: words })] : []));
  }

  tabs.forEach((tab, n) => {
    tab.addEventListener("click", () => show(tab.dataset.dock));
    tab.addEventListener("keydown", (event) => {
      const last = tabs.length - 1;
      const to = { ArrowRight: n === last ? 0 : n + 1, ArrowLeft: n === 0 ? last : n - 1, Home: 0, End: last }[event.key];
      if (to === undefined) return;
      event.preventDefault();
      event.stopPropagation();
      tabs[to].focus();
      show(tabs[to].dataset.dock);
    });
  });

  // --- diagnostics --------------------------------------------------------------------------
  const WORDS = { error: "Error", warning: "Warning", info: "Note" };

  function finding(item) {
    const severity = el("span", { class: `severity ${item.severity}`, text: WORDS[item.severity] || "Note" });
    if (!device(item.device)) return el("li", {}, severity, el("span", { text: item.text }));
    const open = el("button", { type: "button", class: "linkish", text: item.text, title: `Select ${device(item.device).name}` });
    open.addEventListener("click", () => {
      Sim.showPanel("props", true);
      select([item.device]);
    });
    return el("li", {}, severity, open);
  }

  let drawn = "";
  function draw() {
    if (!s.state) return;
    const { diagnostics, warnings = [] } = s.state;
    const names = s.doc.devices.map((d) => `${d.id}${d.name}`);
    const key = JSON.stringify([diagnostics, warnings, names]);
    if (key === drawn) return;      // keep the focus and the scroll position when nothing is different
    drawn = key;
    const items = [...warnings.map((text) => ({ severity: "warning", text })), ...(diagnostics || [])];
    const parts = [];
    if (!diagnostics) {
      parts.push(el("p", { text: "Configuration findings are not shown while you work on this exercise: finding the "
        + "problem is the task. Use show commands, the tables and pings. They are shown again when the exercise is finished." }));
    }
    if (items.length) parts.push(el("ul", { class: "findings" }, ...items.map(finding)));
    else if (diagnostics) {
      parts.push(el("p", { text: "No mismatches found in the configuration." }), el("p", { class: "muted",
        text: "These checks compare settings: trunks, VLANs, addresses and gateways. They do not send traffic, so test with a ping too." }));
    }
    $("dock-diagnostics").replaceChildren(...parts);
    mark("diagnostics", items.length ? String(items.length) : "", items.length === 1 ? " finding" : " findings");
  }
  listeners.render.push(draw);

  const dock = Sim.dock = { show, mark, current: () => current, onshow: [], stored };
  const last = stored();
  if (last === "diagnostics" || last === "terminal" && config.cli?.sessions?.length) show(last);
})();
