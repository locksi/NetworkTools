// Draws a subnet from server-calculated data. No subnet arithmetic happens here.
(function () {
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function values(d) {
    const list = el("dl", "values");
    [
      ["Subnet mask", d.mask],
      ["Network address", d.network],
      ["Broadcast address", d.broadcast || "None"],
      ["First usable host", d.first_usable],
      ["Last usable host", d.last_usable],
      ["Total addresses", d.total_addresses.toLocaleString("en-US")],
      ["Usable hosts", d.usable_hosts.toLocaleString("en-US")],
      [`Block size (octet ${d.interesting_octet + 1})`, d.block_size],
    ].forEach(([term, value]) => {
      const item = el("div");
      item.append(el("dt", "", term), el("dd", "mono", value));
      list.append(item);
    });
    return list;
  }

  function neighbourhood(d) {
    const box = el("section");
    box.append(el("h3", "", `Where it sits inside ${d.parent}`));
    const strip = el("div", "blocks");
    d.blocks.forEach((b) => {
      const block = el("div", b.current ? "block current" : "block", b.label);
      block.title = `${b.start} – ${b.end}`;
      if (b.current) block.setAttribute("aria-label", `Your subnet, ${b.start} to ${b.end}`);
      strip.append(block);
    });
    const shown = d.blocks.length < d.block_count
      ? `Showing ${d.blocks.length} of ${d.block_count.toLocaleString("en-US")} blocks near yours. ` : "";
    box.append(strip, el("p", "muted",
      `${shown}Each box is one /${d.prefix} subnet, labelled with its starting value in octet ${d.interesting_octet + 1}.`));
    return box;
  }

  function range(d) {
    const box = el("section");
    box.append(el("h3", "", "Inside this subnet"));
    const track = el("div", "track");
    const bar = el("div", "bar");
    if (d.broadcast) bar.append(el("div", "edge net", "N"), el("div", "usable", "usable hosts"), el("div", "edge bcast", "B"));
    else bar.append(el("div", "usable", "usable hosts"));
    const marker = el("div", "marker", "▼");
    // Keep network and broadcast addresses over their own end caps.
    const inside = `calc(var(--edge) + (100% - 2 * var(--edge)) * ${d.position})`;
    marker.style.left = d.role === "network address" ? "calc(var(--edge) / 2)"
      : d.role === "broadcast address" ? "calc(100% - var(--edge) / 2)" : inside;
    track.append(marker, bar);
    const ends = el("div", "ends mono");
    ends.append(el("span", "", d.network), el("span", "", d.last_address));
    box.append(track, ends, el("p", "", `▼ ${d.ip} is a ${d.role} (position ${d.offset.toLocaleString("en-US")} from the start of the block).`));
    if (d.broadcast) box.append(el("p", "muted", "N = network address, B = broadcast address."));
    if (d.note) box.append(el("p", "notice", d.note));
    return box;
  }

  function bits(d) {
    const box = el("section");
    box.append(el("h3", "", "Binary view"));
    const legend = el("p", "legend");
    legend.append(el("span", "bit n", "1"), document.createTextNode(` ${d.prefix} network bits  `),
      el("span", "bit h", "0"), document.createTextNode(` ${32 - d.prefix} host bits`));
    box.append(legend);
    [
      ["IP address", d.binary.ip],
      ["Subnet mask", d.binary.mask],
      ["Network", d.binary.network],
      [d.broadcast ? "Broadcast" : "Last address", d.binary.last],
    ].forEach(([name, dotted]) => {
      const row = el("div", "bitrow");
      row.append(el("span", "bitname", name));
      const groups = el("span", "octets mono");
      groups.setAttribute("aria-label", dotted);
      let position = 0;
      dotted.split(".").forEach((octet) => {
        const group = el("span", "octet");
        for (const digit of octet) {
          group.append(el("span", position < d.prefix ? "bit n" : "bit h", digit));
          position += 1;
        }
        groups.append(group);
      });
      row.append(groups);
      box.append(row);
    });
    return box;
  }

  function render(target, data) {
    target.replaceChildren();
    if (!data) return;
    const card = el("div", "card");
    card.append(values(data), neighbourhood(data), range(data), bits(data));
    target.append(card);
  }

  document.querySelectorAll(".viz[data-source]").forEach((target) => {
    const source = document.getElementById(target.dataset.source);
    if (source) render(target, JSON.parse(source.textContent));
  });

  const form = document.getElementById("explorer");
  if (!form) return;
  const [ip, prefix, slider] = ["ip", "prefix", "slider"].map((id) => document.getElementById(id));
  const errors = document.getElementById("errors");
  const target = document.getElementById("explorer-viz");
  let timer, latest = 0;

  function showErrors(messages) {
    errors.replaceChildren(...messages.map((m) => el("p", "", m)));
  }

  async function update() {
    const ticket = ++latest;
    const query = new URLSearchParams({ ip: ip.value, prefix: prefix.value });
    let response, data;
    try {
      response = await fetch(`${form.dataset.api}?${query}`);
      data = await response.json();
    } catch (e) {
      if (ticket === latest) { showErrors(["Could not reach the application. Is the server still running?"]); render(target, null); }
      return;
    }
    if (ticket !== latest) return; // a newer request has replaced this one
    if (response.ok) {
      showErrors([]);
      render(target, data);
      slider.value = data.prefix;
      if (form.dataset.history) history.replaceState(null, "", `?${query}`);
    } else {
      showErrors(data.errors);
      render(target, null);
    }
  }

  function later() { clearTimeout(timer); timer = setTimeout(update, 200); }
  slider.addEventListener("input", () => { prefix.value = slider.value; later(); });
  prefix.addEventListener("input", later);
  ip.addEventListener("input", later);
  form.addEventListener("submit", (event) => { event.preventDefault(); clearTimeout(timer); update(); });
})();
