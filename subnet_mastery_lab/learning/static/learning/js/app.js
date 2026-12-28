// Theme and time zone. Loaded in <head> so the theme applies before painting.
(function () {
  const root = document.documentElement;
  const saved = localStorage.getItem("theme");
  if (saved) root.dataset.theme = saved;

  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (zone) document.cookie = `tz=${zone};path=/;max-age=31536000;SameSite=Lax`;
  } catch (e) { /* days are then counted in UTC */ }

  document.addEventListener("DOMContentLoaded", () => {
    // Keep the current page visible in the swipeable phone menu.
    const nav = document.querySelector("nav");
    const current = nav && nav.querySelector("[aria-current]");
    if (current) nav.scrollLeft = current.offsetLeft - nav.offsetLeft - 16;

    document.getElementById("theme-toggle").addEventListener("click", () => {
      const dark = root.dataset.theme
        ? root.dataset.theme === "dark"
        : matchMedia("(prefers-color-scheme: dark)").matches;
      root.dataset.theme = dark ? "light" : "dark";
      localStorage.setItem("theme", root.dataset.theme);
    });
  });
})();
