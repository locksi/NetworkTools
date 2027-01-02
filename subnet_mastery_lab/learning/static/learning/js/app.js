// Theme, sidebar and time zone. Loaded in <head> so preferences apply before painting.
(function () {
  const root = document.documentElement;
  const saved = localStorage.getItem("theme");
  if (saved) root.dataset.theme = saved;
  const nav = localStorage.getItem("nav");
  if (nav) root.dataset.nav = nav;

  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (zone) document.cookie = `tz=${zone};path=/;max-age=31536000;SameSite=Lax`;
  } catch (e) { /* days are then counted in UTC */ }

  document.addEventListener("DOMContentLoaded", () => {
    if (document.getElementById("sidebar")) shell();     // the sign-in page has none

    document.getElementById("theme-toggle").addEventListener("click", () => {
      const dark = root.dataset.theme
        ? root.dataset.theme === "dark"
        : matchMedia("(prefers-color-scheme: dark)").matches;
      root.dataset.theme = dark ? "light" : "dark";
      localStorage.setItem("theme", root.dataset.theme);
    });
  });

  // Sidebar: expanded or compact on wide screens, a drawer on narrow ones.
  function shell() {
    const sidebar = document.getElementById("sidebar");
    const page = document.querySelector(".page");
    const backdrop = document.querySelector(".backdrop");
    const opener = document.querySelector('[data-nav="open"]');
    const toggle = document.querySelector('[data-nav="compact"]');
    const drawer = matchMedia("(max-width: 900px)");
    const narrow = matchMedia("(max-width: 1200px)");
    const compact = () => !drawer.matches && (root.dataset.nav ? root.dataset.nav === "compact" : narrow.matches);

    function paint() {
      const small = compact();
      root.classList.toggle("nav-compact", small);
      toggle.setAttribute("aria-pressed", String(small));
      toggle.querySelector(".label").textContent = small ? "Expand menu" : "Collapse menu";
      sidebar.querySelectorAll("a, .nav-toggle").forEach((item) => {
        if (small) item.title = item.dataset.tip || item.textContent.trim();
        else item.removeAttribute("title");
      });
    }
    function setOpen(open) {
      const was = root.classList.contains("nav-open");
      root.classList.toggle("nav-open", open);
      opener.setAttribute("aria-expanded", String(open));
      backdrop.hidden = !open;
      page.inert = open;
      if (open) (sidebar.querySelector("[aria-current]") || sidebar.querySelector("nav a")).focus();
      else if (was) opener.focus();
    }
    toggle.addEventListener("click", () => {
      root.dataset.nav = compact() ? "expanded" : "compact";
      localStorage.setItem("nav", root.dataset.nav);
      paint();
    });
    opener.addEventListener("click", () => setOpen(true));
    document.querySelectorAll('[data-nav="close"]').forEach((b) => b.addEventListener("click", () => setOpen(false)));
    drawer.addEventListener("change", () => { setOpen(false); paint(); });
    narrow.addEventListener("change", paint);
    window.addEventListener("preferences", paint);

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && root.classList.contains("nav-open")) return setOpen(false);
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.target.closest("input, textarea, select, [contenteditable]")) return;
      if (event.key === "/") {
        event.preventDefault();
        document.getElementById("site-search").focus();
      } else if (event.key === "\\" && !drawer.matches) toggle.click();
    });

    paint();
    // The current entry should be in view when the menu is taller than the window.
    sidebar.querySelector("[aria-current]")?.scrollIntoView({ block: "nearest" });
  }

  window.addEventListener("DOMContentLoaded", () => {
    // Settings page: theme and menu preferences are stored in this browser only.
    document.querySelectorAll("[data-pref]").forEach((input) => {
      const key = input.dataset.pref;
      input.checked = (localStorage.getItem(key) || "") === input.value;
      input.addEventListener("change", () => {
        if (input.value) {
          localStorage.setItem(key, input.value);
          root.dataset[key] = input.value;
        } else {
          localStorage.removeItem(key);
          delete root.dataset[key];
        }
        window.dispatchEvent(new Event("preferences"));
      });
    });
  });
})();

// A table or strip that scrolls sideways can be reached and scrolled with the keyboard.
window.addEventListener("DOMContentLoaded", () => {
  let queued = false;
  const mark = () => {
    queued = false;
    document.querySelectorAll(".scroll").forEach((box) => {
      if (box.scrollWidth > box.clientWidth + 1 || box.scrollHeight > box.clientHeight + 1) {
        box.tabIndex = 0;
        if (!box.hasAttribute("role")) { box.setAttribute("role", "region"); box.setAttribute("aria-label", box.querySelector("caption")?.textContent || "Scrollable table"); }
      }
    });
  };
  const later = () => { if (!queued) { queued = true; requestAnimationFrame(mark); } };
  new MutationObserver(later).observe(document.body, { childList: true, subtree: true });
  window.addEventListener("resize", later);
  later();
});
