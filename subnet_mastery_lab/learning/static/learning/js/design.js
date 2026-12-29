// Planning aids for subnet blocks: a to-scale preview, stepping and tap-to-place,
// plus the step-by-step demonstrations and the study timer.
// Nothing here judges a plan; the server validates every submission.
(function () {
  const toInt = (ip) => {
    const parts = ip.split(".");
    if (parts.length !== 4 || !parts.every((p) => /^\d{1,3}$/.test(p) && Number(p) <= 255)) return null;
    return parts.reduce((total, p) => total * 256 + Number(p), 0);
  };
  const toIp = (n) => [24, 16, 8, 0].map((s) => Math.floor(n / 2 ** s) % 256).join(".");
  const parse = (text) => {
    const match = /^\s*([\d.]+)\s*\/\s*(\d{1,2})\s*$/.exec(text);
    const address = match && toInt(match[1]);
    return match && address !== null && Number(match[2]) <= 32 ? { address, prefix: Number(match[2]) } : null;
  };

  function planner(box) {
    const parentInput = document.getElementById("parent");
    const map = box.querySelector("[data-map]");
    const fields = [...box.closest("form").querySelectorAll("input[data-alloc]")];
    if (!fields.length) return;
    let active = fields[0];
    const parent = () => parse(parentInput ? parentInput.value : box.dataset.parent);

    function draw() {
      const p = parent();
      map.replaceChildren();
      if (!p) return;
      const size = 2 ** (32 - p.prefix);
      fields.forEach((field) => {
        const block = parse(field.value);
        if (!block) return;
        const left = (block.address - p.address) / size;
        const width = 2 ** (32 - block.prefix) / size;
        if (left + width <= 0 || left >= 1) return;
        const mark = document.createElement("span");
        mark.className = "planner-block" + (field === active ? " is-active" : "");
        mark.style.left = `${Math.max(left, 0) * 100}%`;
        mark.style.width = `${Math.min(width, 1) * 100}%`;
        mark.textContent = field.dataset.alloc;
        map.appendChild(mark);
      });
    }

    function choose(field) {
      active = field;
      fields.forEach((f) => f.closest(".field").classList.toggle("is-active", f === field));
      draw();
    }

    // Snap an offset inside the parent to a boundary of the block's own size.
    function place(field, address, prefix) {
      const p = parent();
      if (!p) return;
      const size = 2 ** (32 - prefix);
      const last = p.address + 2 ** (32 - p.prefix) - size;
      const snapped = Math.floor(address / size) * size;
      field.value = `${toIp(Math.min(Math.max(snapped, p.address), Math.max(last, p.address)))}/${prefix}`;
      draw();
    }

    fields.forEach((field) => {
      const tools = document.createElement("span");
      tools.className = "planner-tools";
      const select = document.createElement("select");
      select.setAttribute("aria-label", `Prefix for ${field.dataset.alloc}`);
      select.add(new Option("prefix", ""));
      const p = parent();
      for (let n = p ? p.prefix : 16; n <= 30; n++) select.add(new Option(`/${n}`, n));
      const current = () => parse(field.value);
      if (current()) select.value = current().prefix;
      const step = (direction, label, text) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "ghost";
        button.textContent = text;
        button.setAttribute("aria-label", `${label} ${field.dataset.alloc}`);
        button.addEventListener("click", () => {
          const block = current();
          if (!block) return;
          choose(field);
          place(field, block.address + direction * 2 ** (32 - block.prefix), block.prefix);
        });
        return button;
      };
      select.addEventListener("change", () => {
        choose(field);
        const p = parent();
        if (select.value && p) place(field, current() ? current().address : p.address, Number(select.value));
      });
      field.addEventListener("focus", () => choose(field));
      field.addEventListener("input", () => {
        if (current()) select.value = current().prefix;
        draw();
      });
      tools.append(select, step(-1, "Move earlier:", "◀"), step(1, "Move later:", "▶"));
      field.closest(".field").appendChild(tools);
      field.plannerSelect = select;
    });

    map.addEventListener("click", (event) => {
      const p = parent();
      if (!p || !active) return;
      const prefix = Number(active.plannerSelect.value) || (parse(active.value) || {}).prefix;
      if (!prefix) {
        active.plannerSelect.focus();
        return;
      }
      const rect = map.getBoundingClientRect();
      const offset = Math.floor(((event.clientX - rect.left) / rect.width) * 2 ** (32 - p.prefix));
      place(active, p.address + offset, prefix);
    });
    if (parentInput) parentInput.addEventListener("input", draw);
    const help = document.createElement("p");
    help.className = "muted";
    help.textContent = "Pick a segment's prefix, then tap the strip to place it, or use ◀ ▶. This preview does not check the plan.";
    map.after(help);
    if (active) choose(active);
  }

  function panels(box) {
    const steps = [...box.querySelectorAll("[data-panel]")];
    const controls = box.querySelector("[data-panel-controls]");
    if (steps.length < 2) return;
    let at = 0;
    const show = () => {
      steps.forEach((s, i) => (s.hidden = i !== at));
      controls.querySelector("[data-prev]").disabled = at === 0;
      controls.querySelector("[data-next]").disabled = at === steps.length - 1;
      controls.querySelector("[data-counter]").textContent = `Step ${at + 1} of ${steps.length}`;
    };
    controls.hidden = false;
    controls.querySelector("[data-prev]").addEventListener("click", () => { at -= 1; show(); });
    controls.querySelector("[data-next]").addEventListener("click", () => { at += 1; show(); });
    show();
  }

  function studyTimer(head) {
    if (head.dataset.running !== "1") return;
    const clocks = [...head.querySelectorAll("[data-clock]")];
    const onBreak = head.querySelector('[data-clock="active"]').dataset.kind === "break";
    const planned = head.querySelector('[data-clock="stage"]');
    const limit = Number(/of (\d+) min/.exec(planned.parentElement.textContent)[1]) * 60;
    const format = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    const started = Date.now();
    const tick = () => {
      const gone = Math.floor((Date.now() - started) / 1000);
      clocks.forEach((c) => {
        const counts = c.dataset.clock === "stage" || (c.dataset.clock === "rest") === onBreak;
        c.textContent = format(Number(c.dataset.seconds) + (counts ? gone : 0));
      });
      head.querySelector("[data-over]").hidden = Number(planned.dataset.seconds) + gone < limit;
    };
    tick();
    setInterval(tick, 1000);
    const token = document.querySelector("input[name=csrfmiddlewaretoken]");
    setInterval(() => {
      if (!document.hidden && token) {
        fetch(head.dataset.heartbeat, { method: "POST", headers: { "X-CSRFToken": token.value } }).catch(() => {});
      }
    }, 30000);
  }

  document.querySelectorAll("[data-planner]").forEach(planner);
  document.querySelectorAll("[data-panels]").forEach(panels);
  document.querySelectorAll("[data-study]").forEach(studyTimer);
})();
