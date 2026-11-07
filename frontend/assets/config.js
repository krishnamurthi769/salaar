/**
 * Runtime configuration.
 *
 * Loaded before the app. In production, point `apiBase` at the deployed API. In
 * `demo` mode the app talks to a local scripted transport instead of the network,
 * which is how the UI can be reviewed without a backend running.
 */
window.SALAAR_CONFIG = {
  apiBase: window.SALAAR_CONFIG?.apiBase ?? "http://localhost:8000",
  demo: window.SALAAR_CONFIG?.demo ?? false,
  requestTimeoutMs: 30000,
};
