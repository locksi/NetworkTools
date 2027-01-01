// The lab panel: brief, hints, questions and server-side verification.
"use strict";
(() => {
  const { s, config, post, queue, flush, el, button, message } = Sim;
  const panel = document.querySelector('#sim [data-area="lab"]');
  if (!panel) return;
  let lab = config.lab;
  const answers = { ...lab.answers };

  function call(action, extra = {}) {
    return queue(async () => {
      const reply = await post(config.urls.lab, { action, ...extra });
      message("");
      lab = reply.lab;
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

  function draw(repeat) {
    const parts = [el("h2", { text: `Lab: ${lab.title}` }),
      el("p", { class: "tag", text: { guided: "Guided", independent: "Independent", troubleshooting: "Troubleshooting" }[lab.mode] }),
      lab.difficulty ? el("p", { class: "muted", text: `Difficulty: ${lab.difficulty}` }) : null,
      el("p", { text: lab.brief }),
      ...(lab.addressing.length ? [el("h3", { text: "Addressing" }), list(lab.addressing)] : []),
      el("h3", { text: "You will practise" }), list(lab.objectives_learning),
      el("h3", { text: "Required" }), list(lab.tasks)];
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
    if (lab.worked.length) parts.push(el("h3", { text: "Worked explanation" }), ...lab.worked.map((t) => el("p", { text: t })));
    panel.replaceChildren(...parts.filter(Boolean));
  }
  draw(false);
})();
