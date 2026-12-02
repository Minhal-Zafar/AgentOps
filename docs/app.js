// AgentOps replay site. Data: data/site.json, built by eval/build_site.py.
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const MODES = [["plan-act", "Plan-act", "pa"], ["reflect", "Reflect", "rf"]];
const SHOWCASE = ["34", "32", "23"]; // big card, then the pair
const LISTED = ["19", "22", "27", "30"];

// Tiny markdown for agent summaries: escape first, then `code`, **bold**, headings, bullets.
function md(text) {
  const inline = (s) => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  return text.trim().split(/\n{2,}/).map((block) => {
    const lines = block.split("\n").map((l) => l.replace(/^#{1,6}\s*/, (h) => (h ? "\u0000" : "")));
    return "<p>" + lines.map((l) => l.startsWith("\u0000") ? `<strong>${inline(l.slice(1))}</strong>`
      : /^\s*[-*]\s+/.test(l) ? "• " + inline(l.replace(/^\s*[-*]\s+/, "")) : inline(l)).join("<br>") + "</p>";
  }).join("");
}

function termLines(sc, n) {
  const calls = (sc.replay?.events || []).filter((e) => e.kind === "call").slice(0, n);
  return calls.map((e) => `<div class="ln${e.write ? " w" : ""}"><b>${esc(e.tool)}</b> ${esc(e.args)}${e.write ? ` <span class="ok">· ${e.approved === false ? "denied" : "approval ✓"}</span>` : ""}</div>`).join("");
}

function resultChips(sc) {
  return MODES.map(([m, label]) => {
    const r = sc.results[m];
    return r ? `<span class="chip${r.success ? "" : " fail"}">${label} ${r.success ? "pass" : "fail"}</span>` : `<span class="chip none">${label} pending</span>`;
  }).join("");
}

function card(sc) {
  return `<button class="card" data-id="${sc.num}">
    <div class="visual"><div class="term"><div class="bar"><i></i><i></i><i></i></div>${termLines(sc, 7)}</div>
      <div class="overlay"><p>${esc(sc.replay?.root_cause || sc.prompt)}</p></div></div>
    <div class="foot-row"><div><div class="c-title">${esc(sc.name)}</div><div class="tags">${esc(sc.group)} · s${sc.num}</div></div><span class="arrow" aria-hidden="true"></span></div>
  </button>`;
}

function row(sc) {
  return `<li><button class="row" data-id="${sc.num}">
    <span class="thumb" aria-hidden="true"><span class="tl">${termLines(sc, 3)}</span><span class="num">${sc.num}</span></span>
    <span><span class="r-title">${esc(sc.name)}</span><span class="tags" style="display:block">${esc(sc.group)}</span></span>
    <span class="res">${resultChips(sc)}</span><span class="arrow" aria-hidden="true"></span>
  </button></li>`;
}

function renderMetrics(summary) {
  const items = [["Passed", (s) => `${s.passed}/${s.n}`], ["Avg steps", (s) => s.avg_steps],
    ["Avg tokens", (s) => `${Math.round(s.avg_tokens / 100) / 10}k`], ["Avg time", (s) => `${s.avg_seconds}s`]];
  $("#metrics").innerHTML = items.map(([label, f]) => `<dl class="metric"><dt>${label}</dt><dd>${MODES.map(([m, name, cls]) =>
    `<span class="v ${cls}">${summary[m] ? esc(f(summary[m])) : "–"}<small>${name}</small></span>`).join("")}</dd></dl>`).join("");
}

function renderDots(data) {
  $("#dots").innerHTML = data.groups.map((g) => `<div class="dcol"><div class="dlist">${data.scenarios.filter((s) => s.group === g).map((s) =>
    `<button class="dotpair" data-id="${s.num}" aria-label="s${s.num} ${esc(s.name)}: ${MODES.map(([m, n]) => `${n} ${s.results[m] ? (s.results[m].success ? "passed" : "failed") : "pending"}`).join(", ")}">${MODES.map(([m, , cls]) =>
      `<i class="${cls} ${s.results[m] ? (s.results[m].success ? "" : "fail") : "none"}"></i>`).join("")}</button>`).join("")}</div><span class="glabel">${esc(g)}</span></div>`).join("");
  const tip = $("#tip"), panel = $("#eval");
  const show = (btn) => {
    const s = data.scenarios.find((x) => x.num === btn.dataset.id);
    tip.innerHTML = `<b>s${s.num} · ${esc(s.name)}</b><br>${MODES.map(([m, n]) => { const r = s.results[m];
      return `${n}: ${r ? `${r.success ? "pass" : "fail"}, ${r.steps} steps` : "pending"}`; }).join("<br>")}`;
    tip.hidden = false;
    const b = btn.getBoundingClientRect(), p = panel.getBoundingClientRect();
    tip.style.left = Math.min(b.left - p.left, p.width - 280) + "px";
    tip.style.top = b.bottom - p.top + 10 + "px";
  };
  $("#dots").addEventListener("mouseover", (e) => { const b = e.target.closest(".dotpair"); if (b) show(b); });
  $("#dots").addEventListener("focusin", (e) => { const b = e.target.closest(".dotpair"); if (b) show(b); });
  $("#dots").addEventListener("mouseleave", () => (tip.hidden = true));
  $("#dots").addEventListener("focusout", () => (tip.hidden = true));
}

function renderAll(data) {
  const groups = ["All", ...data.groups];
  let current = "All";
  const draw = () => {
    $("#chips").innerHTML = groups.map((g) => `<button role="tab" aria-selected="${g === current}">${esc(g)}</button>`).join("");
    $("#all-rows").innerHTML = data.scenarios.filter((s) => current === "All" || s.group === current).map(row).join("");
  };
  $("#chips").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { current = b.textContent; draw(); } });
  draw();
}

function openReplay(sc) {
  const r = sc.replay;
  $("#replay-meta").textContent = `s${sc.num} · ${sc.group} · replay from ${r ? r.mode : "—"} run`;
  $("#replay-title").textContent = sc.name;
  const ev = [`<div class="ev incident"><div class="lbl">Incident</div><div class="txt">${esc(sc.prompt)}</div></div>`];
  for (const e of r?.events || []) {
    if (e.kind === "plan") ev.push(`<div class="ev"><div class="lbl">Plan</div><div class="txt md">${md(e.text)}</div></div>`);
    else if (e.kind === "call") ev.push(`<div class="ev${e.write ? " write" : ""}"><div class="lbl">${e.write ? "Write · held for approval" : "Read"}${e.write ? `<span class="gate${e.approved === false ? " denied" : ""}">${e.approved === false ? "denied" : "approved"}</span>` : ""}</div>
      <span class="call">${esc(e.tool)}(${esc(e.args)})</span>${e.result ? `<details><summary>output</summary><pre>${esc(e.result)}</pre></details>` : ""}</div>`);
    else if (e.kind === "reflect") ev.push(`<div class="ev reflect"><div class="lbl">Reflect</div><div class="txt md">${md(e.text)}</div></div>`);
    else if (e.kind === "summary") ev.push(`<div class="ev summary"><div class="lbl">Summary</div><div class="txt md">${md(e.text)}</div></div>`);
  }
  if (!r?.events?.some((e) => e.kind === "summary")) ev.push(`<div class="ev summary"><div class="lbl">Summary</div><div class="txt">The agent ended without writing a summary.</div></div>`);
  $("#replay-body").innerHTML = ev.join("");
  $("#replay").showModal();
  $("#replay-body").scrollTop = 0;
}

function wireChrome() {
  const btn = $("#menu-btn"), menu = $("#menu");
  const setMenu = (open) => { menu.hidden = !open; btn.setAttribute("aria-expanded", open); btn.setAttribute("aria-label", open ? "Close menu" : "Open menu"); };
  btn.addEventListener("click", () => setMenu(menu.hidden));
  menu.addEventListener("click", (e) => { if (e.target.closest("a")) setMenu(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") setMenu(false); });
  new IntersectionObserver(([en]) => document.body.classList.toggle("scrolled", !en.isIntersecting)).observe($("#mark"));
  const dlg = $("#replay");
  $("#replay-close").addEventListener("click", () => dlg.close());
  dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
}

fetch("data/site.json").then((r) => r.json()).then((data) => {
  wireChrome();
  const by = Object.fromEntries(data.scenarios.map((s) => [s.num, s]));
  $("#placeholder-banner").hidden = !data.placeholder;
  $("#model-name").textContent = data.model;
  const [big, ...pair] = SHOWCASE.map((n) => by[n]);
  $("#cards").innerHTML = card(big) + `<div class="card-pair">${pair.map(card).join("")}</div>`;
  $("#rows").innerHTML = LISTED.map((n) => row(by[n])).join("");
  $("#featured").innerHTML = `<span class="f-text"><span class="f-kicker">Featured replay</span><span class="f-title" style="display:block">${esc(big.name)}</span><span class="f-sub">${esc(big.replay?.root_cause || "")}</span></span><span class="f-thumb" aria-hidden="true">${(big.replay?.events || []).filter((e) => e.kind === "call").slice(0, 8).map((e) => `<div>${esc(e.tool)}</div>`).join("")}</span>`;
  $("#featured").addEventListener("click", (e) => { e.preventDefault(); openReplay(big); });
  renderMetrics(data.summary);
  renderDots(data);
  renderAll(data);
  document.addEventListener("click", (e) => {
    const t = e.target.closest("[data-id]");
    if (t && !t.closest("#replay")) openReplay(by[t.dataset.id]);
  });
});
