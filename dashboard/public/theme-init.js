// A light or dark choice saved on this browser, applied before the page draws (src/core/theme.js).
// A file rather than an inline script, so the page's Content-Security-Policy can forbid inline scripts.
try { var t = localStorage.getItem("kms.theme"); if (t === "light" || t === "dark") document.documentElement.dataset.theme = t; } catch (e) {}
