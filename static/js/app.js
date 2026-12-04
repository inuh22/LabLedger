/* LabLedger progressive-enhancement client script (strict CSP compatible, zero inline JS). */
(function () {
  "use strict";

  // Automatically attach per-session CSRF token to all HTMX requests.
  document.addEventListener("htmx:configRequest", function (event) {
    var meta = document.querySelector('meta[name="csrf-token"]');
    if (meta && meta.content) {
      event.detail.headers["X-CSRF-Token"] = meta.content;
    }
  });

  // Responsive sidebar toggle for narrow viewports.
  document.addEventListener("click", function (event) {
    var toggle = event.target.closest("[data-sidebar-toggle]");
    if (toggle) {
      var sidebar = document.getElementById("app-sidebar");
      if (sidebar) {
        sidebar.classList.toggle("open");
      }
      return;
    }

    var dismissBtn = event.target.closest("[data-dismiss-alert]");
    if (dismissBtn) {
      var alertEl = dismissBtn.closest(".alert");
      if (alertEl) {
        alertEl.remove();
      }
      return;
    }

    // Close mobile sidebar when tapping outside it.
    var openSidebar = document.querySelector("#app-sidebar.open");
    if (openSidebar && !event.target.closest("#app-sidebar")) {
      openSidebar.classList.remove("open");
    }
  });

  // Accessible confirmation prompt for destructive forms/buttons via data-confirm.
  document.addEventListener("submit", function (event) {
    var form = event.target;
    var msg = form && form.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) {
      event.preventDefault();
    }
  });
})();
