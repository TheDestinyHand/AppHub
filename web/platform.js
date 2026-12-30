/* Layer leggero "1 Core, 3 Client" (Web / Android Host / Windows Host). Zero dipendenze. */
(function () {
  "use strict";

  const ua = (navigator.userAgent || "").toLowerCase();
  const hasNativeHost = Boolean(window.AppHubHost);
  const isTouch = Boolean(
    ("ontouchstart" in window) ||
    (navigator.maxTouchPoints && navigator.maxTouchPoints > 0) ||
    (window.matchMedia && window.matchMedia("(pointer: coarse)").matches)
  );
  const isDesktop = !isTouch && window.innerWidth >= 900;

  let runtimeClient = "web_desktop";
  if (hasNativeHost) {
    if (ua.includes("windows") || (window.AppHubHost && window.AppHubHost.platform === "windows")) {
      runtimeClient = "windows_host";
    } else {
      runtimeClient = "android_host";
    }
  } else if (isTouch || window.innerWidth < 768) {
    runtimeClient = "web_mobile";
  }

  const _escStack = [];
  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && _escStack.length > 0) {
      const top = _escStack[_escStack.length - 1];
      if (typeof top === "function") {
        e.preventDefault();
        top();
      }
    }
  });

  function registerEscapeHandler(fn) {
    if (typeof fn !== "function") return () => {};
    _escStack.push(fn);
    return () => {
      const idx = _escStack.lastIndexOf(fn);
      if (idx >= 0) _escStack.splice(idx, 1);
    };
  }

  function isCompactLayout() {
    return window.innerWidth < 768;
  }

  function triggerHaptic(ms) {
    if (!isTouch) return false;
    try {
      if (localStorage.getItem("apphub_haptics") !== "1") return false;
      if (navigator.vibrate) {
        navigator.vibrate(Math.max(5, Math.min(80, Number(ms) || 15)));
        return true;
      }
    } catch (_) {}
    return false;
  }

  window.AppHubPlatform = {
    isTouch,
    isDesktop,
    hasNativeHost,
    runtimeClient,
    isCompactLayout,
    triggerHaptic,
    registerEscapeHandler,
  };
})();
