/**
 * Runtime configuration.
 *
 * Loaded before the app. In `demo` mode the app talks to a local scripted transport
 * instead of the network, which is how the UI can be reviewed without a backend running.
 *
 * DEPLOY-03: by default a deployed page calls its own origin, which nginx proxies to the
 * API under /v1/. Only a page served from this machine calls the local API on port 8000.
 * Set `window.SALAAR_CONFIG.apiBase` before this file to override either.
 */
window.SALAAR_CONFIG = (() => {
  const localPage =
    window.location?.protocol === "file:" ||
    ["localhost", "127.0.0.1", "[::1]"].includes(window.location?.hostname);
  return {
    apiBase: window.SALAAR_CONFIG?.apiBase ?? (localPage ? "http://localhost:8000" : ""),
    demo: window.SALAAR_CONFIG?.demo ?? false,
    requestTimeoutMs: 30000,
  };
})();
