/* LifeLink shared client-side interactivity (CSP-safe, zero inline JS). */
(function () {
  "use strict";

  // Mobile sidebar drawer toggle
  const sidebarToggle = document.querySelector("[data-sidebar-toggle]");
  const sidebar = document.getElementById("llSidebar");
  const backdrop = document.getElementById("llSidebarBackdrop");
  if (sidebarToggle && sidebar && backdrop) {
    const closeSidebar = function () {
      sidebar.classList.remove("show");
      backdrop.classList.remove("show");
    };
    sidebarToggle.addEventListener("click", function () {
      sidebar.classList.toggle("show");
      backdrop.classList.toggle("show");
    });
    backdrop.addEventListener("click", closeSidebar);
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        closeSidebar();
      }
    });
  }

  // Password visibility toggle buttons
  document.querySelectorAll("[data-toggle-password]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const targetId = btn.getAttribute("data-toggle-password");
      const input = document.getElementById(targetId);
      if (!input) return;
      const isHidden = input.type === "password";
      input.type = isHidden ? "text" : "password";
      const icon = btn.querySelector("i");
      if (icon) {
        icon.classList.toggle("bi-eye", !isHidden);
        icon.classList.toggle("bi-eye-slash", isHidden);
      }
      btn.setAttribute("aria-label", isHidden ? "Hide password" : "Show password");
    });
  });

  // Confirmation prompt for destructive or state-changing forms
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      const message = form.getAttribute("data-confirm");
      if (message && !window.confirm(message)) {
        event.preventDefault();
      }
    });
  });

  // Dynamic province -> city datalist updater (does not restrict custom city names)
  document.querySelectorAll("select[data-city-target]").forEach(function (provSelect) {
    provSelect.addEventListener("change", function () {
      const datalistId = provSelect.getAttribute("data-city-target");
      const datalist = document.getElementById(datalistId);
      if (!datalist) return;
      const province = encodeURIComponent(provSelect.value || "");
      fetch("/api/cities?province=" + province, {
        headers: { "X-Requested-With": "XMLHttpRequest" },
      })
        .then(function (resp) {
          return resp.ok ? resp.json() : null;
        })
        .then(function (data) {
          if (!data || !Array.isArray(data.cities)) return;
          datalist.innerHTML = "";
          data.cities.forEach(function (city) {
            const option = document.createElement("option");
            option.value = city;
            datalist.appendChild(option);
          });
        })
        .catch(function () {
          // Graceful fallback: keep existing datalist options
        });
    });
  });

  // AJAX availability toggle switch (falls back cleanly to form submission)
  const availSwitch = document.querySelector("[data-availability-switch]");
  if (availSwitch) {
    const form = availSwitch.closest("form");
    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const statusLabel = document.getElementById("availabilityStatusText");
    const updatedLabel = document.getElementById("availabilityUpdatedText");
    const statusInput = document.getElementById("availabilityStatusValue");

    availSwitch.addEventListener("change", function () {
      if (!form) return;
      const nextStatus = availSwitch.checked ? "available" : "unavailable";
      if (statusInput) {
        statusInput.value = nextStatus;
      }
      const fd = new FormData(form);
      fd.set("status", nextStatus);
      fetch(form.action, {
        method: "POST",
        body: fd,
        headers: {
          "X-Requested-With": "XMLHttpRequest",
          "X-CSRFToken": csrfMeta ? csrfMeta.content : "",
        },
      })
        .then(function (resp) {
          if (!resp.ok) throw new Error("toggle failed");
          return resp.json();
        })
        .then(function (data) {
          if (statusLabel) {
            statusLabel.textContent = data.status === "available" ? "Available" : "Unavailable";
            statusLabel.classList.toggle("text-success", data.status === "available");
            statusLabel.classList.toggle("text-secondary", data.status !== "available");
          }
          if (updatedLabel && data.updated_at) {
            updatedLabel.textContent = "Updated " + data.updated_at;
          }
          const cardBadge = document.getElementById("availabilityCardValue");
          if (cardBadge) {
            cardBadge.textContent = data.status === "available" ? "Available" : "Unavailable";
          }
        })
        .catch(function () {
          form.submit();
        });
    });
  }

  // Auto-select donor response action inside donor request detail page
  document.querySelectorAll("[data-response-action]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const actionInput = document.getElementById("donorResponseAction");
      if (actionInput) {
        actionInput.value = btn.getAttribute("data-response-action");
      }
    });
  });
})();
