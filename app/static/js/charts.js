/* LifeLink Chart.js renderer reading CSP-safe <script type="application/json"> data nodes. */
(function () {
  "use strict";

  if (typeof window.Chart === "undefined") {
    return;
  }

  Chart.defaults.font.family =
    '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif';
  Chart.defaults.color = "#4B5563";

  function readJson(id) {
    const el = document.getElementById(id);
    if (!el) return null;
    try {
      return JSON.parse(el.textContent || "null");
    } catch (e) {
      return null;
    }
  }

  function hasData(counts) {
    return Array.isArray(counts) && counts.some(function (n) { return Number(n) > 0; });
  }

  function showEmpty(canvasId, message) {
    const canvas = document.getElementById(canvasId);
    if (!canvas || !canvas.parentElement) return;
    canvas.classList.add("d-none");
    const box = document.createElement("div");
    box.className = "ll-chart-empty";
    const icon = document.createElement("i");
    icon.className = "bi bi-bar-chart fs-2 mb-2";
    const text = document.createElement("p");
    text.className = "mb-0 small";
    text.textContent = message || "No recorded data yet for this period.";
    box.appendChild(icon);
    box.appendChild(text);
    canvas.parentElement.appendChild(box);
  }

  function renderBarChart(canvasId, dataset, color, emptyMsg) {
    const el = document.getElementById(canvasId);
    if (!el || !dataset) return;
    if (!hasData(dataset.counts)) {
      showEmpty(canvasId, emptyMsg);
      return;
    }
    new Chart(el, {
      type: "bar",
      data: {
        labels: dataset.labels,
        datasets: [
          {
            label: dataset.label || "Count",
            data: dataset.counts,
            backgroundColor: color,
            borderRadius: 6,
            maxBarThickness: 38,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: "#F3F4F6" } },
          x: { grid: { display: false } },
        },
      },
    });
  }

  function renderLineChart(canvasId, dataset, color, emptyMsg) {
    const el = document.getElementById(canvasId);
    if (!el || !dataset) return;
    if (!hasData(dataset.counts)) {
      showEmpty(canvasId, emptyMsg);
      return;
    }
    new Chart(el, {
      type: "line",
      data: {
        labels: dataset.labels,
        datasets: [
          {
            label: dataset.label || "Count",
            data: dataset.counts,
            borderColor: color,
            backgroundColor: "rgba(220, 38, 38, 0.1)",
            fill: true,
            tension: 0.35,
            pointRadius: 4,
            pointBackgroundColor: color,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: "#F3F4F6" } },
          x: { grid: { display: false } },
        },
      },
    });
  }

  function renderDoughnutChart(canvasId, dataset, colors, emptyMsg) {
    const el = document.getElementById(canvasId);
    if (!el || !dataset) return;
    if (!hasData(dataset.counts)) {
      showEmpty(canvasId, emptyMsg);
      return;
    }
    new Chart(el, {
      type: "doughnut",
      data: {
        labels: dataset.labels,
        datasets: [
          {
            data: dataset.counts,
            backgroundColor: colors,
            borderWidth: 2,
            borderColor: "#FFFFFF",
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "62%",
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 12, padding: 12 } },
        },
      },
    });
  }

  // Donor dashboard / history chart
  const donorActivity = readJson("donorActivityData");
  if (donorActivity) {
    renderBarChart(
      "donorActivityChart",
      { labels: donorActivity.labels, counts: donorActivity.counts, label: "Confirmed Donations" },
      "#DC2626",
      "No confirmed donations recorded in the last 6 months."
    );
  }

  // Admin dashboard / analytics charts
  const analytics = readJson("adminAnalyticsData");
  if (analytics) {
    renderBarChart(
      "bloodGroupChart",
      { labels: analytics.blood_groups.labels, counts: analytics.blood_groups.counts, label: "Registered Donors" },
      "#DC2626",
      "No registered donors yet."
    );
    renderLineChart(
      "registrationTrendChart",
      { labels: analytics.registrations.labels, counts: analytics.registrations.counts, label: "New Donors" },
      "#991B1B",
      "No donor registrations in this date range."
    );
    renderBarChart(
      "monthlyDonationsChart",
      { labels: analytics.donations.labels, counts: analytics.donations.counts, label: "Confirmed Donations" },
      "#16A34A",
      "No confirmed donations in this date range."
    );
    renderDoughnutChart(
      "requestStatusChart",
      analytics.request_status,
      ["#F59E0B", "#2563EB", "#16A34A", "#6B7280", "#DC2626"],
      "No blood requests recorded yet."
    );
    renderDoughnutChart(
      "availabilityChart",
      analytics.availability,
      ["#16A34A", "#9CA3AF"],
      "No active donor availability data."
    );
    renderBarChart(
      "urgencyChart",
      { labels: analytics.request_urgency.labels, counts: analytics.request_urgency.counts, label: "Requests" },
      "#B91C1C",
      "No blood requests in this date range."
    );
  }
})();
