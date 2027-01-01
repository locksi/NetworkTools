// The lab panel: brief, hints, questions and server-side verification.
"use strict";
(() => {
  const { s, config, post, queue, flush, el, button, message } = Sim;
  const panel = document.querySelector('#sim [data-area="lab"]');
  if (!panel) return;
  let lab = config.lab;
  let live = null;     // requirement states from the live checklist, when it is on
  let watching = false;
  const answers = { ...lab.answers };

  function call(action, extra = {}) {
    return queue(async () => {
      const reply = await post(config.urls.lab, { action, ...extra });
      message("");
      lab = reply.lab;
      if (reply.live) live = reply.live;
      else if (action === "check") live = null;
      if (reply.document) {
        Sim.markSaved(reply.revision, reply.document);
        if (action === "reset") window.location.reload();
      }
      draw(reply.repeat);
      return true;
    });
  }

  async function verify() {
    if (!(await flush())) return;
    await call("check", { document: s.doc, revision: s.revision, answers });
    panel.querySelector(".results")?.scrollIntoView({ block: "nearest" });
  }

  const list = (items) => el("ul", {}, ...items.map((t) => el("li", { text: t })));

  // The devices handed out. Troubleshooting exercises do not list them here.
  function topology() {
    if (!lab.devices) return [];
    return [
      el("h3", { text: "Topology" }),
      el("div", { class: "scroll" }, el("table", {},
        el("thead", {}, el("tr", {}, el("th", { text: "Device" }), el("th", { text: "Type" }))),
        el("tbody", {}, ...lab.devices.map((d) => el("tr", {}, el("td", { text: d.name }), el("td", { text: d.type })))))),
      el("p", { class: "muted", text: lab.cables ? `${lab.cables} cable${lab.cables === 1 ? "" : "s"} already connected.` : "No cables connected yet." }),
    ];
  }

  // Each requirement with where it stood at the last look: met, not met or not yet checked.
  function checklist() {
    const known = live || lab.results || [];
    const how = live ? "live" : lab.results ? "at your last check" : "";
    const box = el("ul", { class: "checklist" }, ...lab.tasks.map((task) => {
      const found = known.find((r) => r.text === task);
      const state = found ? (found.passed ? "met" : "unmet") : "unknown";
      return el("li", { "data-state": state, text: task,
        title: found ? `${found.passed ? "Met" : "Not met"} ${how}` : "Not checked yet" });
    }));
    return box;
  }

  function liveControl() {
    const button_ = button(watching ? "Live checklist is on" : "Turn on live checklist", () => {
      if (watching) return;
      if (!lab.live_used && !window.confirm("The checklist will update as you work. This attempt will then count as assisted. Turn it on?")) return;
      watching = true;
      look();
    });
    button_.setAttribute("aria-pressed", String(watching));
    return button_;
  }

  async function look() {
    if (!watching || !lab.live_allowed) return;
    if (await flush()) await call("live", { document: s.doc });
  }
  let timer = null;
  Sim.listeners.changed.push(() => {
    clearTimeout(timer);
    if (watching) timer = setTimeout(look, 300);
  });

  function completion() {
    const r = lab.summary;
    const minutes = Math.floor(r.seconds / 60);
    const rows = [["Requirements achieved", `${r.achieved}`], ["Incorrect configuration attempts", `${r.incorrect}`],
      ["Hints used", `${r.hints}${r.solution_viewed ? ", and the worked explanation" : ""}${r.live ? ", with the live checklist" : ""}`],
      ["Time from start to pass", minutes ? `${minutes} min ${r.seconds % 60} s` : `${r.seconds} s`]];
    const part = (title, items) => (items.length ? [el("h4", { text: title }), list(items)] : []);
    return el("div", { class: "completion" }, el("h3", { text: "Completion summary" }),
      el("dl", {}, ...rows.flatMap(([k, v]) => [el("dt", { text: k }), el("dd", { text: v })])),
      ...part("Concepts demonstrated", r.concepts), ...part("What took more than one try", r.missed),
      el("h4", { text: "Recommended revision" }),
      r.revision.length ? el("ul", {}, ...r.revision.map((m) => el("li", {}, el("a", { href: m.url, text: m.title }))))
        : el("p", { text: "Nothing specific: you passed without help." }),
      el("h4", { text: "Recommended next laboratory" }),
      r.next ? el("p", {}, el("a", { href: `/simulator/labs/#lab-${r.next.slug}`, text: r.next.title }))
        : el("p", { text: "You have passed every laboratory." }));
  }

  function draw(repeat) {
    const parts = [el("h2", { text: `Lab: ${lab.title}` }),
      el("p", { class: "tag", text: { guided: "Guided", independent: "Independent", troubleshooting: "Troubleshooting" }[lab.mode] }),
      lab.difficulty ? el("p", { class: "muted", text: `Difficulty: ${lab.difficulty}` }) : null,
      lab.minutes ? el("p", { class: "muted", text: `About ${lab.minutes} minutes (estimate)` }) : null,
      el("p", { text: lab.brief }),
      ...topology(),
      ...(lab.addressing.length ? [el("h3", { text: "Addressing" }), list(lab.addressing)] : []),
      el("h3", { text: "You will practise" }), list(lab.objectives_learning),
      el("h3", { text: "Required" }), checklist()];
    if (lab.steps.length) parts.push(el("h3", { text: "Steps" }), el("ol", {}, ...lab.steps.map((t) => el("li", { text: t }))));
    if (lab.hints.length) parts.push(el("h3", { text: "Hints" }), list(lab.hints));
    const help = el("div", { class: "row" });
    if (lab.hints.length < lab.hint_total && !lab.passed) {
      help.append(button(`Show a hint (${lab.hint_total - lab.hints.length} left)`, () => call("hint")));
    }
    if (lab.can_reveal) {
      help.append(button("Show the worked explanation", () => {
        const warning = lab.mode === "troubleshooting" ? "This ends the exercise as unsolved. Show the faults?"
          : "This attempt will count as assisted. Show it?";
        if (window.confirm(warning)) call("reveal");
      }));
    }
    if (lab.live_allowed) help.append(liveControl());
    parts.push(help);
    lab.questions.forEach((q) => {
      const set = el("fieldset", {}, el("legend", { text: q.text }));
      q.choices.forEach(([value, text]) => {
        const radio = el("input", { type: "radio", name: `q-${q.id}`, value });
        radio.checked = answers[q.id] === value;
        radio.addEventListener("change", () => { answers[q.id] = value; });
        set.append(el("label", { class: "check" }, radio, ` ${text}`));
      });
      parts.push(set);
    });
    parts.push(el("div", { class: "row" }, button("Check my network", verify, ""),
      button("Reset lab", () => {
        if (window.confirm("Put the network back to the starting point? Your changes are lost.")) {
          s.saved = JSON.stringify(s.doc);
          call("reset");
        }
      })));
    if (lab.results) {
      const passed = lab.results.every((r) => r.passed);
      parts.push(el("div", { class: "results", role: "status" },
        el("p", { class: passed ? "ok" : "bad" }, el("strong", { text: passed ? "All requirements met" : "Not yet" })),
        repeat ? el("p", { class: "muted", text: "Nothing has changed since your last check, so no new attempt was recorded." }) : null,
        el("ul", { class: "checks" }, ...lab.results.map((r) => el("li", { class: r.passed ? "ok" : "bad" },
          `${r.passed ? "✓" : "✗"} ${r.text}`, r.why ? el("small", { text: ` ${r.why}` }) : null)))));
    }
    if (lab.passed) {
      parts.push(el("p", { class: "notice", text: lab.success === "independent"
        ? "Completed independently: first check, no hints." : "Completed with help or after earlier checks." }));
      const box = el("textarea", { rows: 4, maxlength: 4000, "aria-label": "Your explanation of the result" });
      box.value = lab.explanation;
      if (lab.mode !== "troubleshooting") {
        parts.push(el("h3", { text: "Explain the result in your own words" }), box,
          button("Save my explanation", () => call("explain", { text: box.value })));
      }
      const next = lab.again || { url: `/simulator/labs/${lab.slug}/start/`, name: "mode", value: lab.mode };
      const again = el("form", { method: "post", action: next.url },
        el("input", { type: "hidden", name: "csrfmiddlewaretoken", value: document.querySelector("input[name=csrfmiddlewaretoken]").value }),
        el("input", { type: "hidden", name: next.name, value: next.value }),
        el("button", { text: "Try a similar problem" }));
      parts.push(again);
    }
    if (lab.summary) parts.push(completion());
    if (lab.worked.length) parts.push(el("h3", { text: "Worked explanation" }), ...lab.worked.map((t) => el("p", { text: t })));
    panel.replaceChildren(...parts.filter(Boolean));
  }
  draw(false);
})();
