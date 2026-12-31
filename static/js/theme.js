(() => {
    "use strict";

    const storageKey = "portfolio-theme";
    const root = document.documentElement;
    const button = document.getElementById("theme-toggle");

    function currentTheme() {
        return root.getAttribute("data-theme") === "dark" ? "dark" : "light";
    }

    function updateButton() {
        if (!button) return;

        const dark = currentTheme() === "dark";
        const icon = button.querySelector(".theme-toggle-icon");

        if (icon) icon.textContent = dark ? "☀" : "☾";

        button.setAttribute(
            "aria-label",
            dark ? "Switch to light theme" : "Switch to dark theme"
        );
        button.setAttribute(
            "title",
            dark ? "Switch to light theme" : "Switch to dark theme"
        );
        button.setAttribute("aria-pressed", String(dark));
    }

    function applyTheme(theme, persist) {
        const safeTheme = theme === "dark" ? "dark" : "light";
        root.setAttribute("data-theme", safeTheme);

        if (persist) {
            try {
                localStorage.setItem(storageKey, safeTheme);
            } catch (error) {
                // Theme still works for this page if storage is unavailable.
            }
        }

        updateButton();
    }

    if (button) {
        button.addEventListener("click", () => {
            applyTheme(currentTheme() === "dark" ? "light" : "dark", true);
        });
    }

    updateButton();
})();
