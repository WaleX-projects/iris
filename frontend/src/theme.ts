/** Sets data-theme="light" | "dark" on <html>, from the saved choice or the system. */
export function applyTheme() {
  let pref = "system";
  try {
    pref = JSON.parse(localStorage.getItem("iris.settings") || "{}").theme || "system";
  } catch {
    /* ignore */
  }
  const dark = pref === "dark" || (pref === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}

/** Apply now, and follow changes (the other window saving a choice, or the system switching). */
export function watchTheme() {
  applyTheme();
  window.addEventListener("storage", applyTheme);
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applyTheme);
}