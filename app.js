(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const root = document.documentElement;

  const themeBtn = $("#theme");
  const isDark = () => root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  const label = () => { themeBtn.textContent = isDark() ? "Light mode" : "Dark mode"; };
  themeBtn.hidden = false; label();
  themeBtn.addEventListener("click", () => {
    root.dataset.theme = isDark() ? "light" : "dark";
    try { localStorage.setItem("theme", root.dataset.theme); } catch (e) { /* storage blocked: theme lasts for this visit */ }
    label();
  });

  // Race: bars grow on one shared clock per job, 10 times faster than measured.
  const replay = $("#replay");
  let frame = 0;
  const jobs = $$(".job").map(job => ({
    lanes: ["next", "idle"].map(k => ({ t: +job.dataset[k], el: $("." + k, job) })),
    max: +job.dataset.idle,
  }));
  const draw = now => jobs.forEach(({ lanes, max }) => lanes.forEach(({ t, el }) => {
    const at = Math.min(now, t);
    $("i", el).style.setProperty("--w", (at / max * 100) + "%");
    $("output", el).textContent = (at === t ? t : at.toFixed(1)) + " s";
  }));
  const play = () => {
    cancelAnimationFrame(frame);
    const start = performance.now(), end = Math.max(...jobs.map(j => j.max));
    const step = ts => {
      const now = Math.max(0, (ts - start) / 1000 * 10);
      draw(now);
      if (now < end) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
  };
  replay.hidden = false;
  replay.addEventListener("click", play);
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) play();

  const tabs = $$("[role=tab]");
  const select = tab => tabs.forEach(t => {
    const on = t === tab;
    t.setAttribute("aria-selected", on);
    t.tabIndex = on ? 0 : -1;
    $("#" + t.getAttribute("aria-controls")).hidden = !on;
  });
  select(tabs[0]);
  tabs.forEach((tab, i) => {
    tab.addEventListener("click", () => select(tab));
    tab.addEventListener("keydown", e => {
      const to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
      if (to === undefined) return;
      e.preventDefault();
      const next = tabs[(to + tabs.length) % tabs.length];
      select(next); next.focus();
    });
  });

  const copy = $(".copy");
  if (navigator.clipboard) {
    copy.hidden = false;
    copy.addEventListener("click", () => navigator.clipboard.writeText($(".cmd code").textContent)
      .then(() => { copy.textContent = "Copied"; }, () => { copy.textContent = "Copy failed"; }));
  }

  const filter = $("#filter");
  filter.parentElement.hidden = false;
  filter.addEventListener("input", () => {
    const q = filter.value.trim().toLowerCase();
    let shown = 0;
    $$(".keys table").forEach(table => {
      let any = false;
      $$("tbody tr", table).forEach(row => {
        const hit = row.textContent.toLowerCase().includes(q);
        row.hidden = !hit; any = any || hit; shown += hit;
      });
      table.hidden = !any;
    });
    $("#count").textContent = q ? shown + " shortcuts match" : "";
  });
})();
