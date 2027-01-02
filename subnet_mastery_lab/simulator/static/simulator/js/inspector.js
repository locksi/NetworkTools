// The packet inspector: what was on the wire, layer by layer, and what each field is for.
"use strict";
(() => {
  const { s, el, device, hooks } = Sim;

  // meaning, why it exists, effect on forwarding, what goes wrong
  const FIELDS = {
    iface: ["The physical interface the frame left or arrived on.", "Every bit has to enter and leave somewhere.",
      "Switches learn addresses against the arrival port and choose a departure port.", "A shut down or unplugged interface carries nothing."],
    status: ["Whether the link can carry signals.", "Layer 1 must work before anything above it.",
      "Frames are only sent over links that are up.", "A disabled interface or missing cable stops all traffic on that link."],
    src_mac: ["The layer 2 address of the interface that sent this frame.", "So the receiver knows whom to answer.",
      "Switches learn it: this address lives behind the arrival port.", "A duplicated MAC makes the switch's entry jump between ports."],
    dst_mac: ["The layer 2 address the frame is for. ff:ff:ff:ff:ff:ff means everyone.", "To pick the receiver on the local segment.",
      "Known: sent to one port. Unknown or broadcast: flooded within the VLAN.", "A stale ARP entry sends frames to a MAC that is no longer there."],
    ethertype: ["What the frame carries: 0x0800 is IPv4, 0x0806 is ARP.", "So the receiver knows how to read the payload.",
      "Switches ignore it; hosts and routers use it to pick a protocol.", "A wrong value makes the payload unreadable."],
    tpid: ["Tag protocol identifier 0x8100: this frame carries an 802.1Q tag.", "To tell tagged frames from untagged ones.",
      "A trunk reads the tag to choose the VLAN.", "An access port or ordinary host does not expect a tag and discards the frame."],
    vlan: ["The 12-bit VLAN ID, 1 to 4094.", "To keep several LANs apart on one link.",
      "Decides which MAC table and which ports apply.", "A wrong or disallowed VLAN means the frame is filtered."],
    pcp: ["Priority code point, 0 to 7. Shown as the educational default 0.", "For quality of service.",
      "Not used by this simulator.", "In real networks a wrong value can starve voice traffic."],
    dei: ["Drop eligible indicator. Shown as the educational default 0.", "Marks frames that may be dropped first.",
      "Not used by this simulator.", "Rarely matters outside congested provider networks."],
    src_ip: ["The IPv4 address of the original sender.", "So the destination can reply.",
      "Unchanged by switches and routers along the way.", "A wrong address or mask means replies never come back."],
    dst_ip: ["The IPv4 address of the final destination.", "Routers choose a path from it.",
      "Matched against the routing table, longest prefix first.", "No matching route: the packet is discarded."],
    ttl: ["Time to live: how many more routers may forward the packet.", "So a routing loop cannot go on for ever.",
      "Each router lowers it by one and discards at zero.", "Routers pointing at each other show up as TTL expired."],
    protocol: ["What the IPv4 packet carries. 1 is ICMP.", "So the destination hands it to the right handler.",
      "Routers here ignore it.", "Filtering devices can block one protocol and not another."],
    type: ["ICMP message type: 8 echo request, 0 echo reply, 3 unreachable, 11 time exceeded.", "ICMP reports and tests IP delivery.",
      "Routers treat it like any packet.", "Filtering ICMP makes working paths look broken."],
    code: ["Detail within the ICMP type, for example 0 network or 1 host unreachable.", "To say more precisely what happened.",
      "No effect on forwarding.", "Reading it wrongly sends troubleshooting in the wrong direction."],
    seq: ["Echo sequence number.", "To match each reply to its request.", "No effect on forwarding.", "Gaps show lost requests."],
    op: ["ARP request or reply.", "IPv4 needs a MAC address before it can send on a LAN.",
      "Requests are broadcast and replies are unicast.", "Requests never cross a router, so a wrong mask or gateway leaves them unanswered."],
    sender_ip: ["The IPv4 address of whoever sends this ARP message.", "So others can cache the pairing.",
      "Hosts learn it.", "A duplicate address makes caches flap between two machines."],
    sender_mac: ["The sender's MAC address.", "This is the answer an ARP reply provides.", "Cached and used as a destination MAC.",
      "A stale cache entry sends traffic nowhere."],
    target_ip: ["The address being asked about.", "Only its owner replies.", "Everyone in the VLAN hears the question.",
      "If it is in another VLAN nobody answers."],
    root: ["The root bridge ID the sender believes in: priority.MAC.", "All switches must agree on one root.",
      "Paths are measured towards it.", "An unexpected root leads to poor paths."],
    cost: ["The sender's cost to reach the root.", "To compare paths.", "Lowest total wins the root port.",
      "A wrong port cost sends traffic the long way round."],
    bridge: ["The bridge ID of the switch sending this BPDU.", "Breaks ties between equal costs.", "Lowest wins.",
      "Leaving priorities at default lets the oldest MAC decide."],
    port_id: ["Sending port's priority and number.", "The final tie-breaker.", "Lowest wins.", "Two links between two switches: the higher one blocks."],
  };
  const LABELS = { iface: "Interface", status: "Link status", src_mac: "Source MAC", dst_mac: "Destination MAC",
    ethertype: "EtherType", tpid: "TPID", vlan: "VLAN ID", pcp: "PCP", dei: "DEI", src_ip: "Source IPv4",
    dst_ip: "Destination IPv4", ttl: "TTL", protocol: "Protocol", type: "ICMP type", code: "Code", seq: "Sequence number",
    op: "ARP operation", sender_ip: "Sender IPv4", sender_mac: "Sender MAC", target_ip: "Target IPv4",
    root: "Root ID", cost: "Root path cost", bridge: "Sender bridge ID", port_id: "Sender port ID" };

  function layers(pdu) {
    if (!pdu) return {};
    const out = { "Layer 2 · Ethernet": { src_mac: pdu.src_mac, dst_mac: pdu.dst_mac, ethertype: pdu.ethertype } };
    out["802.1Q tag"] = pdu.tag ? { tpid: pdu.tag.tpid, vlan: pdu.tag.vlan, pcp: pdu.tag.pcp, dei: pdu.tag.dei } : {};
    if (pdu.arp) out["ARP"] = { op: pdu.arp.op, sender_ip: pdu.arp.sender_ip, sender_mac: pdu.arp.sender_mac, target_ip: pdu.arp.target_ip };
    if (pdu.ip) out["Layer 3 · IPv4"] = { src_ip: pdu.ip.src, dst_ip: pdu.ip.dst, ttl: pdu.ip.ttl, protocol: pdu.ip.protocol };
    if (pdu.icmp) out["ICMP"] = { type: pdu.icmp.type, code: pdu.icmp.code, seq: pdu.icmp.seq };
    if (pdu.bpdu) out["Spanning Tree BPDU"] = pdu.bpdu;
    return out;
  }

  const closed = new Set(); // layers the reader has folded away stay folded

  hooks.inspect = (event, target) => {
    const name = (id) => (id ? device(id)?.name || id : "—");
    const after = layers(event.pdu);
    const before = event.before ? layers(event.before) : null;
    const explain = el("div", { class: "explain", role: "region", "aria-live": "polite" },
      el("p", { class: "muted", text: "Choose a field to learn what it does." }));
    const fieldButton = (key) => {
      const b = el("button", { type: "button", class: "field-name", text: LABELS[key] || key });
      b.addEventListener("click", () => {
        const info = FIELDS[key] || ["", "", "", ""];
        explain.replaceChildren(el("strong", { text: LABELS[key] || key }),
          ...["Meaning", "Why it exists", "Forwarding", "If misconfigured"].map((h, n) => el("p", {}, el("b", { text: `${h}: ` }), info[n])));
      });
      return b;
    };
    const section = (title, head, rows) => {
      const box = el("details", { class: "layer" }, el("summary", {}, el("h4", { text: title })),
        el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ...head.map((h) => el("th", { text: h })))),
          el("tbody", {}, ...rows))));
      box.open = !closed.has(title);
      box.addEventListener("toggle", () => (box.open ? closed.delete(title) : closed.add(title)));
      return box;
    };
    const cell = (v) => el("td", { class: "mono", text: v === undefined || v === null || v === "" ? "—" : String(v) });
    // Preparation steps (tagging, rewriting) name only the port; the next event carries the frame across.
    const across = event.peer ? ` → ${name(event.peer)} ${event.ingress}` : event.action === "drop" ? " → not delivered" : "";
    const link = event.egress ? `${event.egress}${across}` : event.ingress || "—";
    const parts = [el("p", {}, el("strong", { text: event.text })),
      el("p", { class: "muted", text: `Event ${event.n} at ${name(event.device)} · ${event.action}${event.vlan ? ` · VLAN ${event.vlan}` : ""}` }),
      section("Layer 1 · Physical", ["Field", "Value"], [el("tr", {}, el("td", {}, fieldButton("iface")), cell(link)),
        el("tr", {}, el("td", {}, fieldButton("status")), cell(event.action === "drop" ? "frame discarded" : "up"))])];
    const titles = [...new Set([...Object.keys(before || {}), ...Object.keys(after)])];
    for (const title of titles) {
      const now = after[title] || {};
      const then = before?.[title] || {};
      const keys = [...new Set([...Object.keys(then), ...Object.keys(now)])];
      if (!keys.length) {
        if (title === "802.1Q tag" && event.pdu) parts.push(el("p", { class: "muted", text: "802.1Q: untagged frame." }));
        continue;
      }
      parts.push(section(title, before ? ["Field", "Before", "After"] : ["Field", "Value"], keys.map((k) => {
        const changed = before && String(then[k]) !== String(now[k]);
        return el("tr", { class: changed ? "changed" : "" }, el("td", {}, fieldButton(k), changed ? el("small", { text: " changed" }) : null),
          ...(before ? [cell(then[k])] : []), cell(now[k]));
      })));
    }
    target.replaceChildren(...parts, explain);
  };

  // --- the event list ---------------------------------------------------------------------
  const $ = (id) => document.getElementById(id);
  const name = (id) => (id ? device(id)?.name || id : "");
  const filters = ["event-search", "f-protocol", "f-layer", "f-device", "f-iface", "f-result"];
  let events = [];
  let open_ = () => {};
  let chosen = null;

  const row = (e) => ({
    n: e.n, protocol: e.protocol === "BPDU" ? "STP" : e.protocol || "—",
    source: e.src_ip || e.src_mac || e.pdu?.src_mac || "—", destination: e.dst_ip || e.dst_mac || "—",
    device: name(e.device), iface: e.egress || e.ingress || "—", vlan: e.vlan ?? "—",
    result: e.action === "drop" || e.action === "filter" ? "Dropped" : e.action === "ignore" ? "Ignored" : "OK",
    text: e.text,
  });

  function matches(e) {
    const r = row(e);
    const wanted = $("event-search").value.trim().toLowerCase();
    const protocol = $("f-protocol").value;
    const layer = $("f-layer").value;
    const result = $("f-result").value;
    if (protocol && e.protocol !== protocol) return false;
    if (layer === "ethernet" && !e.pdu) return false;
    if (layer === "ipv4" && !e.pdu?.ip) return false;
    if (layer === "vlan" && !(e.vlan || e.pdu?.tag)) return false;
    if ($("f-device").value && e.device !== $("f-device").value) return false;
    if ($("f-iface").value && r.iface !== $("f-iface").value) return false;
    if (result === "ok" && r.result !== "OK") return false;
    if (result === "drop" && r.result !== "Dropped") return false;
    return !wanted || Object.values(r).join(" ").toLowerCase().includes(wanted);
  }

  function choices(select, any, entries) {
    const previous = select.value;
    select.replaceChildren(new Option(any, ""), ...entries.map(([value, text]) => new Option(text, value)));
    select.value = entries.some(([value]) => value === previous) ? previous : "";
  }

  function draw(follow) {
    const shown = events.filter(matches);
    const held = document.activeElement?.closest?.("#log tr")?.dataset.n;
    $("log").replaceChildren(...shown.map((e) => {
      const r = row(e);
      const pick = el("button", { type: "button", class: "linkish event", text: String(r.n), "aria-label": `Event ${r.n}: ${r.text}` });
      const line = el("tr", { "data-n": e.n, class: r.result === "Dropped" ? "bad" : "" }, el("td", {}, pick),
        el("td", { text: r.protocol }), el("td", { class: "mono", text: r.source }), el("td", { class: "mono", text: r.destination }),
        el("td", { text: r.device }), el("td", { class: "mono", text: r.iface }), el("td", { class: "mono", text: String(r.vlan) }),
        el("td", { text: r.result }), el("td", { class: "why", text: r.text }));
      line.addEventListener("click", () => { open_(e); });
      return line;
    }));
    mark();
    $("shown").textContent = events.length ? `${shown.length} of ${events.length} events shown` : "";
    if (held) $("log").querySelector(`tr[data-n="${held}"] button`)?.focus();
    const wrap = $("log").closest(".log-wrap");
    if (follow) wrap.scrollTop = wrap.scrollHeight;
  }

  function mark() {
    $("log").querySelectorAll("tr").forEach((line) => {
      const on = chosen && Number(line.dataset.n) === chosen.n;
      line.classList.toggle("chosen", Boolean(on));
      line.setAttribute("aria-selected", String(Boolean(on)));
    });
  }

  // Show on the canvas where the chosen event happened.
  function trace() {
    document.querySelectorAll(".link.traced, .node.traced").forEach((n) => n.classList.remove("traced"));
    if (!chosen) return;
    document.querySelector(`#nodes .node[data-id="${chosen.device}"]`)?.classList.add("traced");
    const port = chosen.egress || chosen.ingress;
    const index = s.doc.links.findIndex((l) => [l.a, l.b].some(([id, p]) => id === chosen.device && p === port));
    if (index >= 0) document.querySelector(`#links .link[data-link="${index}"]`)?.classList.add("traced");
  }

  hooks.log = (list, open) => {
    events = list;
    if (open) open_ = open;
    if (!events.length) chosen = null;
    choices($("f-device"), "Any device", [...new Set(events.map((e) => e.device))].map((id) => [id, name(id)]));
    choices($("f-iface"), "Any interface", [...new Set(events.map((e) => row(e).iface).filter((i) => i !== "—"))].sort().map((i) => [i, i]));
    draw(true);
    trace();
  };
  hooks.select = (event) => { chosen = event; mark(); trace(); };
  Sim.listeners.render.push(trace);
  filters.forEach((id) => $(id).addEventListener(id === "event-search" ? "input" : "change", () => draw(false)));

  // Up and down move through the listed events.
  $("log").addEventListener("keydown", (event) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    event.stopPropagation();
    const lines = [...$("log").rows];
    const next = lines[lines.indexOf(event.target.closest("tr")) + step];
    if (next) { next.querySelector("button").focus(); next.click(); }
  });
})();
