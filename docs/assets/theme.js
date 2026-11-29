(() => {
  const storageKey = "repo-templates-theme";
  const root = document.documentElement;

  function readPreference() {
    try {
      const saved = localStorage.getItem(storageKey);
      return saved === "light" || saved === "dark" ? saved : "system";
    } catch {
      return "system";
    }
  }

  function applyTheme(theme) {
    if (theme === "system") {
      delete root.dataset.theme;
    } else {
      root.dataset.theme = theme;
    }
  }

  let theme = readPreference();
  applyTheme(theme);

  document.addEventListener("DOMContentLoaded", () => {
    const select = document.getElementById("site-theme");
    select.value = theme;
    select.addEventListener("change", () => {
      theme = select.value;
      applyTheme(theme);
      try {
        if (theme === "system") {
          localStorage.removeItem(storageKey);
        } else {
          localStorage.setItem(storageKey, theme);
        }
      } catch {
        // The current page still honors the selection when storage is unavailable.
      }
    });
    select.closest("label").hidden = false;

    window.addEventListener("pageshow", (event) => {
      if (event.persisted) {
        theme = readPreference();
        applyTheme(theme);
        select.value = theme;
      }
    });
  });
})();
