// Thème clair / sombre : choix mémorisé dans le navigateur, sinon celui du système.
const THEME_STORE = "mlhub_theme";

export function initialTheme() {
  const saved = localStorage.getItem(THEME_STORE);
  if (saved === "light" || saved === "dark") return saved;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function applyTheme(theme, remember = false) {
  document.documentElement.dataset.theme = theme;
  if (remember) localStorage.setItem(THEME_STORE, theme);
}
