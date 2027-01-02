(() => {
  if (!("serviceWorker" in navigator)) return;

  let updateRequested = false;

  function showUpdatePrompt(worker) {
    if (!worker || document.getElementById("pwa-update-banner")) return;

    const banner = document.createElement("div");
    banner.id = "pwa-update-banner";
    banner.className = "pwa-update-banner";
    banner.setAttribute("role", "status");

    const message = document.createElement("span");
    message.textContent = "A new version of Portfolio Tracker is available.";

    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "Refresh";
    button.addEventListener("click", () => {
      updateRequested = true;
      worker.postMessage({ type: "SKIP_WAITING" });
    });

    banner.append(message, button);
    document.body.appendChild(banner);
  }

  navigator.serviceWorker.register("/service-worker.js", {
    scope: "/",
    updateViaCache: "none"
  }).then(registration => {
    if (registration.waiting && navigator.serviceWorker.controller) {
      showUpdatePrompt(registration.waiting);
    }

    registration.addEventListener("updatefound", () => {
      const installing = registration.installing;
      if (!installing) return;

      installing.addEventListener("statechange", () => {
        if (
          installing.state === "installed" &&
          navigator.serviceWorker.controller
        ) {
          showUpdatePrompt(registration.waiting || installing);
        }
      });
    });

    // Check for a newer worker when the app is opened.
    registration.update().catch(() => {});
  }).catch(error => {
    console.warn("Portfolio Tracker service worker registration failed:", error);
  });

  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (updateRequested) window.location.reload();
  });
})();
