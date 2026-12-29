// Run before H5 bootstrap. Explicit routes and installed apps never auto-redirect.
(() => {
  const { pathname, search, hash } = location;
  const key = "smarthome.layout";
  let pref;
  try {
    pref = localStorage.getItem(key);
    const choice = new URLSearchParams(search).get("prefer");
    if ((pathname === "/admin" && choice === "desktop") || (pathname === "/h5" && choice === "mobile")) {
      localStorage.setItem(key, choice);
      history.replaceState(history.state, "", pathname + hash);
    }
  } catch { /* Explicit URLs also work with storage blocked. */ }
  if (pathname !== "/" || search || hash || navigator.standalone ||
      matchMedia("(display-mode: standalone)").matches || /Android|iPhone|iPad|Mobile/i.test(navigator.userAgent) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1)) return;
  if (pref === "desktop" || (pref !== "mobile" && matchMedia("(min-width: 1024px)").matches)) {
    location.replace("/admin");
  }
})();
