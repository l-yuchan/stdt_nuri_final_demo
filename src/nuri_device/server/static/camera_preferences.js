"use strict";

const demoCameraPreference = (() => {
  const key = "nuri-demo-camera";
  let fallback = "";
  let writeBlocked = false;

  return {
    get() {
      if (!writeBlocked) {
        try {
          fallback = localStorage.getItem(key) ?? "";
        } catch {
          // Keep the current page's choice if storage is unavailable.
        }
      }
      return fallback;
    },
    set(id) {
      fallback = id;
      try {
        if (id) localStorage.setItem(key, id);
        else localStorage.removeItem(key);
        writeBlocked = false;
      } catch {
        writeBlocked = true;
      }
      return !writeBlocked;
    },
  };
})();
