// Progress page: tick each step as it finishes, and open the results after the last one.
document.addEventListener("htmx:sseMessage", (e) => {
  const step = e.target.closest?.(".steps li");
  if (step) step.classList.add("done");
});
document.addEventListener("htmx:sseClose", (e) => {
  if (e.target.id === "progress") location.reload();
});

// Chat: clear the box after sending, keep the newest message in view, and send suggested questions.
const form = document.getElementById("ask");
if (form) {
  const box = document.getElementById("question");
  const messages = document.getElementById("messages");
  const toEnd = () => { messages.scrollTop = messages.scrollHeight; };
  form.addEventListener("htmx:afterRequest", (e) => { if (e.detail.successful && e.target === form) box.value = ""; });
  new MutationObserver(toEnd).observe(messages, { childList: true, subtree: true });
  box.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
  });
  messages.addEventListener("click", (e) => {
    if (!e.target.matches(".suggest button")) return;
    box.value = e.target.textContent;
    e.target.closest(".suggest").remove();
    form.requestSubmit();
  });
  toEnd();
}

// The page is updated in place after the chat changes the plan. Keep the tables open that the reader had open.
let open = [];
document.addEventListener("htmx:beforeSwap", () => { open = [...document.querySelectorAll("details[open]")].map((d) => d.id); });
document.addEventListener("htmx:oobAfterSwap", () => open.forEach((id) => document.getElementById(id)?.setAttribute("open", "")));

// The list of changes closes on Escape or a click elsewhere, like any drop-down.
document.addEventListener("click", (e) => {
  const list = document.getElementById("changes-list");
  if (list?.open && !list.contains(e.target)) list.open = false;
});
document.addEventListener("keydown", (e) => {
  const list = document.getElementById("changes-list");
  if (e.key === "Escape" && list?.open) { list.open = false; list.querySelector("summary").focus(); }
});

const canvas = document.getElementById("population");
if (canvas) {
  const d = JSON.parse(canvas.dataset.chart);
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const years = [...d.history_years, ...d.forecast_years];
  const gap = Array(d.history_years.length - 1).fill(null);
  const last = d.history.at(-1);
  // Forecast lines start at the last known year, so they join the history line.
  const ahead = (values, start = last) => [...gap, start, ...values];
  const line = (label, data, color, extra = {}) => ({ label, data, borderColor: color, backgroundColor: color, borderWidth: 2, pointRadius: 0, pointHitRadius: 12, ...extra });
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.color = css("--muted");
  new Chart(canvas, {
    type: "line",
    data: {
      labels: years,
      datasets: [
        line("Residents", d.history, css("--ink")),
        line("Middle forecast", ahead(d.middle), css("--accent"), { borderDash: [6, 4] }),
        line("High forecast", ahead(d.high), css("--band-line"), { borderWidth: 1, fill: "+1", backgroundColor: css("--band") }),
        line("Low forecast", ahead(d.low), css("--band-line"), { borderWidth: 1 }),
        line("Aged 65 and over", [...d.history_seniors, ...d.middle_seniors], css("--senior")),
      ],
    },
    options: {
      maintainAspectRatio: false, animation: false, interaction: { mode: "index", intersect: false },
      scales: { y: { beginAtZero: true, grid: { color: css("--rule") }, border: { display: false } }, x: { grid: { display: false }, ticks: { maxRotation: 0, autoSkipPadding: 16 } } },
      plugins: { legend: { position: "bottom", labels: { boxWidth: 18, boxHeight: 2 } } },
    },
  });
}
