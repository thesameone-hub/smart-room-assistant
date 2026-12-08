"use strict";
(() => {
  const form = document.getElementById("login-form");
  const user = document.getElementById("login-user");
  const pass = document.getElementById("login-pass");
  const submit = document.getElementById("login-submit");
  const err = document.getElementById("login-error");
  if (!form || !user || !pass || !submit || !err) return;
  const showError = msg => { err.textContent = msg; err.hidden = false; };
  form.addEventListener("submit", async event => {
    event.preventDefault();
    err.hidden = true;
    submit.disabled = true;
    try {
      const res = await fetch("/api/v1/auth/login", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: user.value, password: pass.value })
      });
      pass.value = "";
      if (res.ok) { window.location.replace("/"); return; }
      if (res.status === 429) {
        const wait = res.headers.get("Retry-After");
        showError(wait ? `Too many attempts. Wait ${wait} seconds.` : "Too many attempts. Try again later.");
      } else if (res.status === 401) {
        showError("Invalid username or password.");
      } else if (res.status === 503) {
        showError("Authentication is not configured on the router.");
      } else {
        showError("Sign-in failed. Check your connection.");
      }
    } catch {
      showError("Could not reach the router.");
    } finally {
      submit.disabled = false;
    }
  });
})();
