// Interactive demonstrations and the block-placement puzzle.
// Nothing here knows an answer: grading happens on the server.
(function () {
  const PLACES = [128, 64, 32, 16, 8, 4, 2, 1];

  // --- one octet ---
  document.querySelectorAll('[data-playground="octet"]').forEach((box) => {
    const inputs = [...box.querySelectorAll("input[data-place]")];
    const total = box.querySelector("[data-total]");
    const update = () => {
      const on = inputs.filter((i) => i.checked).map((i) => Number(i.dataset.place));
      total.textContent = `${on.join(" + ") || "0"} = ${on.reduce((a, b) => a + b, 0)}`;
    };
    inputs.forEach((i) => i.addEventListener("change", update));
    update();
  });

  // --- a whole address ---
  document.querySelectorAll('[data-playground="address"]').forEach((box) => {
    const address = box.querySelector("[data-address]");
    const prefix = box.querySelector("[data-prefix]");
    const label = box.querySelector("[data-prefix-label]");
    const error = box.querySelector("[data-error]");
    const target = box.querySelector("[data-bits]");

    function read() {
      const parts = address.value.trim().split(".");
      const valid = parts.length === 4 && parts.every((p) => /^\d{1,3}$/.test(p) && Number(p) <= 255);
      return valid ? parts.map(Number) : null;
    }

    function draw() {
      const octets = read();
      label.textContent = prefix.value;
      error.textContent = octets ? "" : "Enter four numbers from 0 to 255 separated by dots.";
      const focused = target.contains(document.activeElement) ? document.activeElement.dataset.bit : null;
      target.replaceChildren();
      if (!octets) return;
      octets.forEach((value, o) => {
        const group = document.createElement("div");
        group.className = "octet-group";
        const bits = document.createElement("div");
        PLACES.forEach((place, b) => {
          const index = o * 8 + b;
          const button = document.createElement("button");
          const on = (value & place) !== 0;
          button.type = "button";
          button.dataset.bit = index;
          button.className = `bit ${index < Number(prefix.value) ? "n" : "h"}`;
          button.textContent = on ? "1" : "0";
          button.setAttribute("aria-pressed", on);
          button.setAttribute("aria-label", `${on ? 1 : 0}: octet ${o + 1}, bit worth ${place}`);
          button.addEventListener("click", () => {
            octets[o] ^= place;
            address.value = octets.join(".");
            draw();
          });
          bits.append(button);
        });
        const number = document.createElement("strong");
        number.className = "mono";
        number.textContent = value;
        group.append(bits, number);
        target.append(group);
      });
      if (focused !== null) target.querySelector(`[data-bit="${focused}"]`).focus();
    }
    address.addEventListener("input", draw);
    prefix.addEventListener("input", draw);
    draw();
  });

  // --- place blocks on a strip ---
  document.querySelectorAll(".arrange").forEach((box) => {
    const strip = box.querySelector("[data-strip]");
    const slots = [...strip.querySelectorAll(".slot")];
    const pieces = [...box.querySelectorAll(".piece")];
    const cellPrefix = Number(box.dataset.cellPrefix);
    let selected = 0;

    // A block's width follows from its prefix, which is printed on the block.
    const width = (piece) => 2 ** (cellPrefix - Number(piece.dataset.prefix.split("/")[1]));

    function paint() {
      slots.forEach((slot) => {
        const cell = Number(slot.dataset.cell);
        const owners = pieces.map((piece, i) => {
          const value = piece.querySelector("select").value;
          return value !== "" && cell >= Number(value) && cell < Number(value) + width(piece) ? i : null;
        }).filter((i) => i !== null);
        slot.className = "slot" + (owners.length ? ` filled c${owners[0] % 5}` : "") + (owners.length > 1 ? " clash" : "");
      });
      pieces.forEach((piece, i) => {
        piece.classList.toggle("selected", i === selected);
        piece.querySelector(".pick").setAttribute("aria-pressed", i === selected);
      });
    }

    strip.hidden = false;
    box.classList.add("enhanced");
    pieces.forEach((piece, i) => {
      const pick = piece.querySelector(".pick");
      pick.hidden = false;
      pick.addEventListener("click", () => { selected = i; paint(); });
      piece.querySelector("select").addEventListener("change", paint);
    });
    slots.forEach((slot) => slot.addEventListener("click", () => {
      const select = pieces[selected].querySelector("select");
      select.value = slot.dataset.cell;
      const next = pieces.findIndex((p) => p.querySelector("select").value === "");
      if (next !== -1) selected = next;
      paint();
    }));
    paint();
  });
})();
