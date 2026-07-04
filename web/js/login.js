import { getMe, login } from "./api.js";

const form = document.getElementById("login-form");
const usernameInput = document.getElementById("username-input");
const passwordInput = document.getElementById("password-input");
const errorEl = document.getElementById("login-error");
const submitBtn = document.getElementById("login-submit");

/** Only ever redirect to a same-origin relative path - `next` comes from a
 * URL query param an attacker fully controls, so anything else (a
 * protocol-relative "//evil.com" or an absolute "https://evil.com") would be
 * an open redirect. */
function safeNextPath() {
  const raw = new URLSearchParams(window.location.search).get("next") || "/";
  if (raw.startsWith("/") && !raw.startsWith("//") && !raw.includes("://")) return raw;
  return "/";
}

async function redirectIfAlreadyLoggedIn() {
  const user = await getMe();
  if (user) window.location.href = safeNextPath();
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  errorEl.classList.add("hidden");
  submitBtn.disabled = true;
  try {
    await login(usernameInput.value, passwordInput.value);
    window.location.href = safeNextPath();
  } catch (err) {
    errorEl.textContent = err.message || "Login failed";
    errorEl.classList.remove("hidden");
    submitBtn.disabled = false;
  }
});

redirectIfAlreadyLoggedIn();
