/** Sign in and sign up. */
import { ApiError, login, signup } from "./api.js";
import { toast } from "./ui.js";

function setMode(mode) {
  const isSignup = mode === "signup";
  // The rules only apply when creating an account. On sign-in they must not, or a
  // password that the server accepts gets refused by the browser.
  const hint = document.getElementById("password-hint");
  if (hint) hint.hidden = !isSignup;
  const password = document.getElementById("password");
  if (password) {
    password.setAttribute("autocomplete", isSignup ? "new-password" : "current-password");
  }
  document.getElementById("login-title").textContent = isSignup ? "Create your account" : "Welcome back";
  document.getElementById("login-submit").textContent = isSignup ? "Create account" : "Sign in";
  document.getElementById("toggle-mode").textContent = isSignup
    ? "Already have an account? Sign in" : "New here? Create an account";
  document.getElementById("name-field").hidden = !isSignup;
  document.getElementById("mode").value = mode;
}

export function initLogin() {
  const form = document.getElementById("login-form");
  const errorBox = document.getElementById("login-error");
  let mode = "signin";
  setMode(mode);

  document.getElementById("reveal")?.addEventListener("click", (event) => {
    const field = document.getElementById("password");
    const shown = field.type === "text";
    field.type = shown ? "password" : "text";
    event.currentTarget.textContent = shown ? "Show" : "Hide";
    event.currentTarget.setAttribute("aria-label", shown ? "Show password" : "Hide password");
  });

  document.getElementById("toggle-mode").addEventListener("click", (event) => {
    event.preventDefault();
    mode = mode === "signin" ? "signup" : "signin";
    setMode(mode);
    document.getElementById("email").focus();
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    errorBox.textContent = "";
    const email = form.elements.email.value.trim();
    const password = form.elements.password.value;
    const name = form.elements.full_name?.value.trim() ?? "";
    const submit = document.getElementById("login-submit");
    submit.disabled = true;
    try {
      if (mode === "signup") await signup(email, password, name);
      else await login(email, password);
      location.href = "./index.html";
    } catch (error) {
      errorBox.textContent = error instanceof ApiError
        ? error.message : "Could not reach the API. Is it running?";
      submit.disabled = false;
    }
  });
}

if (typeof document !== "undefined") {
  window.addEventListener("DOMContentLoaded", () => {
    if (document.getElementById("login-form")) initLogin();
  });
}
