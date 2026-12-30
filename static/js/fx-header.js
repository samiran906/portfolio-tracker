(() => {
    "use strict";

    const REFRESH_INTERVAL_MS = 60_000;

    const rateElement = document.getElementById("header-fx-rate");
    const sourceElement = document.getElementById("header-fx-source");

    if (!rateElement || !sourceElement) return;

    const formatter = new Intl.NumberFormat("en-IN", {
        minimumFractionDigits: 4,
        maximumFractionDigits: 4
    });

    async function refreshHeaderFx() {
        try {
            const response = await fetch("/api/fx/current", {
                headers: { "Accept": "application/json" },
                cache: "no-store"
            });

            if (!response.ok) {
                throw new Error(`FX endpoint returned HTTP ${response.status}`);
            }

            const data = await response.json();

            if (data.rate === null || data.rate === undefined) {
                rateElement.textContent = "—";
                sourceElement.textContent = "FX unavailable";
                sourceElement.classList.remove("stale");
                return;
            }

            const rate = Number(data.rate);
            if (!Number.isFinite(rate) || rate <= 0) {
                throw new Error("FX endpoint returned an invalid rate");
            }

            rateElement.textContent = `₹${formatter.format(rate)}`;

            const source = data.source === "INTRADAY"
                ? "Intraday"
                : "Daily";

            sourceElement.textContent =
                data.status === "STALE"
                    ? `${source} · Stale`
                    : source;

            sourceElement.classList.toggle(
                "stale",
                data.status === "STALE"
            );
        } catch (error) {
            console.warn("Unable to refresh header FX rate:", error);
            sourceElement.textContent = "FX unavailable";
            sourceElement.classList.remove("stale");
        }
    }

    refreshHeaderFx();
    window.setInterval(refreshHeaderFx, REFRESH_INTERVAL_MS);
})();
