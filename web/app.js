/* 古籍对勘工作台前端（原生 JavaScript，无框架、无依赖） */
"use strict";

const KIND_LABEL = {
  variant: "异文", omission: "脱文", addition: "衍文",
  transposition: "倒文", punct: "标点", mixed: "差异",
};
const DRAFT_KEY = "duikan-draft-v1";

const state = {
  versions: [],          // 卡片模型 {id,label,name,text}
  activeVersions: [],    // 本次对勘实际提交的版本（非空）
  baseId: "v1",
  result: null,
  decisions: {},         // siteId / dislocationId -> {adopt,note,an}
  selectedId: null,
  nav: [],               // [{id,order,label}]
  punctNav: false,
  generated: null,
  genTimer: null,
  seq: 0,
};

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}
function shortName(name) {
  const n = String(name || "");
  for (const sep of ["·", "•", "・", "（", "(", "【", "—", "-", "　"]) {
    if (n.includes(sep)) return n.split(sep)[0].trim();
  }
  return n.trim();
}
function countCjk(text) {
  return (String(text).match(/[一-鿿㐀-䶿]/g) || []).length;
}
function toast(msg, type = "ok") {
  const el = $("#toast");
  el.textContent = msg;
  el.className = "toast" + (type === "error" ? " error" : "");
  el.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { el.hidden = true; }, 2600);
}
async function api(path, opts) {
  const r = await fetch(path, opts);
  let data = null;
  try { data = await r.json(); } catch (_) { /* ignore */ }
  if (!r.ok) throw new Error((data && data.error) || `HTTP ${r.status}`);
  return data;
}

/* ------------------------------------------------------------------ */
/* 版本卡片                                                            */
/* ------------------------------------------------------------------ */
function renderVersionCards() {
  const box = $("#versionCards");
  box.innerHTML = state.versions.map((v) => `
    <article class="vcard ${v.id === state.baseId ? "is-base" : ""}" data-vid="${esc(v.id)}">
      <div class="vcard-head">
        <button class="base-btn" type="button" data-act="base" title="设为底本" aria-pressed="${v.id === state.baseId}">底</button>
        <input class="vname" data-field="name" value="${esc(v.name)}" aria-label="版本名称" spellcheck="false">
        <button class="del-btn" type="button" data-act="del" title="删除此版本" aria-label="删除此版本">×</button>
      </div>
      <textarea class="vtext" data-field="text" spellcheck="false"
        placeholder="粘贴该本录文……可在缺笔字后加〔缺笔〕标记">${esc(v.text)}</textarea>
      <div class="vcard-foot">
        <span>${esc(v.label || shortName(v.name))}</span>
        <span class="vcount">${countCjk(v.text)} 汉字</span>
      </div>
    </article>`).join("");
}

function bindVersionCards() {
  const box = $("#versionCards");
  box.addEventListener("input", (e) => {
    const card = e.target.closest(".vcard");
    if (!card) return;
    const v = state.versions.find((x) => x.id === card.dataset.vid);
    if (!v) return;
    const field = e.target.dataset.field;
    if (field === "name") {
      v.name = e.target.value;
      const labelEl = $(".vcard-foot span:first-child", card);
      if (labelEl) labelEl.textContent = v.label || shortName(v.name);
    } else if (field === "text") {
      v.text = e.target.value;
      $(".vcount", card).textContent = `${countCjk(v.text)} 汉字`;
      scheduleDraftSave();
    }
  });
  box.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-act]");
    if (!btn) return;
    const card = e.target.closest(".vcard");
    const vid = card.dataset.vid;
    const act = btn.dataset.act;
    if (act === "base") {
      state.baseId = vid;
      $$(".vcard", box).forEach((c) => {
        c.classList.toggle("is-base", c.dataset.vid === vid);
        const b = $(".base-btn", c);
        b.setAttribute("aria-pressed", c.dataset.vid === vid ? "true" : "false");
      });
      scheduleDraftSave();
      toast(`底本已设为「${shortName(state.versions.find((v) => v.id === vid).name)}」`);
    } else if (act === "del") {
      if (state.versions.length <= 2) { toast("至少保留两个版本", "error"); return; }
      state.versions = state.versions.filter((v) => v.id !== vid);
      if (state.baseId === vid) state.baseId = state.versions[0].id;
      renderVersionCards();
      scheduleDraftSave();
    }
  });
}

function addVersionCard() {
  if (state.versions.length >= 6) { toast("最多支持六个版本对勘", "error"); return; }
  state.seq += 1;
  const id = `u${Date.now().toString(36)}${state.seq}`;
  const n = state.versions.length + 1;
  state.versions.push({ id, label: `新本${n}`, name: `新本 · 第${n}本录文`, text: "" });
  renderVersionCards();
  const cards = $$(".vcard");
  const last = cards[cards.length - 1];
  if (last) {
    last.scrollIntoView({ behavior: "smooth", block: "center" });
    $(".vtext", last).focus();
  }
  scheduleDraftSave();
}

/* ------------------------------------------------------------------ */
/* 草稿持久化                                                          */
/* ------------------------------------------------------------------ */
function saveDraft() {
  try {
    localStorage.setItem(DRAFT_KEY, JSON.stringify({
      versions: state.versions,
      baseId: state.baseId,
      title: $("#titleInput").value,
      punctNav: $("#optPunctNav").checked,
      appendix: $("#optAppendixChk").checked,
      normalize: $("#optNormalizeChk").checked,
      onlySites: $("#onlySitesChk").checked,
      showMerged: $("#showMergedChk").checked,
    }));
  } catch (_) { /* 隐私模式等情况下忽略 */ }
}
let draftTimer = null;
function scheduleDraftSave() { clearTimeout(draftTimer); draftTimer = setTimeout(saveDraft, 400); }

function loadDraft() {
  try {
    const raw = localStorage.getItem(DRAFT_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch (_) { return null; }
}

async function loadSample({ autoRun = false } = {}) {
  const data = await api("/api/sample");
  state.versions = data.versions.map((v) => ({ ...v }));
  state.baseId = data.base_id;
  $("#titleInput").value = data.title || "云壑草堂记";
  renderVersionCards();
  saveDraft();
  toast(`已载入虚构样例《${data.title}》五个版本`);
  if (autoRun) await runCollate();
}

/* ------------------------------------------------------------------ */
/* 对勘                                                                */
/* ------------------------------------------------------------------ */
async function runCollate() {
  const active = state.versions.filter((v) => v.text && v.text.trim());
  if (active.length < 2) { toast("请至少在两个版本卡片中粘贴录文", "error"); return; }
  const base = active.find((v) => v.id === state.baseId);
  if (!base) { state.baseId = active[0].id; }
  else if (!base.text.trim()) { toast("所选底本的录文为空，请先粘贴", "error"); return; }

  state.activeVersions = active;
  const runBtn = $("#runBtn");
  runBtn.disabled = true;
  runBtn.textContent = "对勘中…";
  try {
    const res = await api("/api/collate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        versions: active.map(({ id, name, text }) => ({ id, name, text })),
        base_id: state.baseId,
      }),
    });
    state.result = res;
    initDecisions(res);
    buildNav();
    renderStats(res);
    renderDislo(res);
    renderGrid(res);
    renderLedger(res);
    $("#resultSection").hidden = false;
    if (state.nav[0]) selectSite(state.nav[0].id);  // 选中首处并把网格横滚到该处
    await generateRecord(true);
    $("#resultSection").scrollIntoView({ behavior: "smooth", block: "start" });
    toast(`对勘完成：${res.stats.real_site_count} 处校点、${res.stats.dislocation_count} 段错简、${res.stats.merge_columns} 列归并`);
  } catch (e) {
    toast("对勘失败：" + e.message, "error");
  } finally {
    runBtn.disabled = false;
    runBtn.textContent = "开始对勘";
  }
}

function initDecisions(res) {
  state.decisions = {};
  for (const s of res.sites) {
    state.decisions[s.id] = { adopt: res.base_id, note: !!s.note_default, an: "" };
  }
  for (const d of res.dislocations) {
    state.decisions[d.id] = { note: true, an: "" };
  }
}

function buildNav() {
  const res = state.result;
  const items = [];
  for (const s of res.sites) {
    if (s.kind === "punct" && !state.punctNav) continue;
    items.push({ id: s.id, order: s.col_start, label: `${s.id} ${KIND_LABEL[s.kind] || s.kind}${s.no ? "·第" + s.no + "处" : ""}` });
  }
  for (const d of res.dislocations) {
    items.push({ id: d.id, order: d.anchor_ci || 0, label: `${d.id} 错简·${shortName(versionName(d.vid))}` });
  }
  items.sort((a, b) => a.order - b.order);
  state.nav = items;
  const sel = $("#siteJump");
  if (sel) {
    sel.innerHTML = items.map((it) => `<option value="${esc(it.id)}">${esc(it.label)}</option>`).join("");
    if (state.selectedId && items.some((it) => it.id === state.selectedId)) sel.value = state.selectedId;
  }
}

function versionName(vid) {
  const v = state.activeVersions.find((x) => x.id === vid);
  return v ? v.name : vid;
}

/* ------------------------------------------------------------------ */
/* 统计 / 错简 / 台账                                                  */
/* ------------------------------------------------------------------ */
function renderStats(res) {
  const st = res.stats;
  const baseName = shortName(versionName(res.base_id));
  const chips = [
    ["版本", st.version_count, ""],
    ["底本", baseName, ""],
    ["底本汉字", st.base_chars, ""],
    ["对齐列", st.column_count, ""],
    ["校点", st.real_site_count, ""],
    ["异文", st.variant, "k-variant"],
    ["脱文", st.omission, "k-omission"],
    ["衍文", st.addition, "k-addition"],
    ["倒文", st.transposition, "k-transposition"],
    ["错简", st.dislocation_count, "k-dislocation"],
    ["归并列", st.merge_columns, "k-merge"],
    ["标点异文", st.punct, ""],
  ];
  $("#statsBar").innerHTML = chips
    .map(([label, val, cls]) => `<span class="stat-chip ${cls}">${esc(label)}<b>${esc(val)}</b></span>`)
    .join("");
}

function renderDislo(res) {
  const box = $("#disloBox");
  if (!res.dislocations.length) { box.innerHTML = ""; return; }
  box.innerHTML = res.dislocations.map((d) => {
    const name = shortName(versionName(d.vid));
    const moved = d.members.find((m) => m.base_para === d.moved_base_para) || d.members[0];
    const other = d.members.find((m) => m.base_para !== d.moved_base_para) || d.members[1];
    return `
    <div class="dislo-card" data-disl="${esc(d.id)}">
      <span class="dislo-icon">错</span>
      <div class="dislo-body">
        <h3>错简检测：${esc(name)} 整段移置（${esc(d.id)}）</h3>
        <p>「${esc(moved.snippet)}……」（约 ${d.moved_len} 字）在该本中移置于「${esc(other ? other.snippet : "")}……」一段之后，段落次第与底本相反。</p>
        <p style="color:var(--ink-soft)">引擎已按段落内容锚点把错段归位对齐，未因段序颠倒而扰乱逐字对齐；校定正文仍依底本次第，并将出具错简校记。</p>
      </div>
      <button class="btn" type="button" data-goto="${esc(d.id)}">查看取舍</button>
    </div>`;
  }).join("");
}

function renderLedger(res) {
  const groups = res.merge_groups || [];
  $("#ledgerTotal").textContent = `共 ${res.stats.merge_columns} 个归并列 · ${groups.length} 组规则`;
  const catOrder = ["避讳", "异体字", "繁简/字形", "字形", "标点"];
  const byCat = new Map();
  for (const g of groups) {
    if (!byCat.has(g.cat_label)) byCat.set(g.cat_label, []);
    byCat.get(g.cat_label).push(g);
  }
  const labels = catOrder.filter((l) => byCat.has(l))
    .concat([...byCat.keys()].filter((l) => !catOrder.includes(l)));
  $("#ledgerBox").innerHTML = labels.map((label) => {
    const gs = byCat.get(label);
    const cols = gs.reduce((a, g) => a + g.columns, 0);
    const chips = [];
    for (const g of gs) {
      for (const p of g.pairs) chips.push(p);
      if (g.missing_columns) chips.push(`「${g.canon}」避讳缺笔`);
    }
    const uniq = [...new Set(chips)];
    const catCls = label === "避讳" ? "cat-taboo" : label === "异体字" ? "cat-variant" : "cat-script";
    return `
    <div class="ledger-section ${catCls}">
      <h4>${esc(label)}归并 <span class="cat-tag">${gs.length} 个规范字 · 涉 ${cols} 对齐列</span></h4>
      <div class="ledger-chips">${uniq.map((p) => `<span class="ledger-chip">${esc(p)}</span>`).join("")}</div>
    </div>`;
  }).join("");
}

/* ------------------------------------------------------------------ */
/* 对齐网格                                                            */
/* ------------------------------------------------------------------ */
function renderGrid(res) {
  const cols = res.columns;
  const siteById = new Map(res.sites.map((s) => [s.id, s]));

  // 表头：校点首列渲染跨列组头，其余列逐列渲染
  let head = `<tr><th class="corner">版本 ＼ 对齐列</th>`;
  for (let ci = 0; ci < cols.length; ci++) {
    const c = cols[ci];
    if (c.kind === "break") { head += `<th class="col-head" data-ci="${ci}"></th>`; continue; }
    if (c.site_id) {
      const s = siteById.get(c.site_id);
      if (ci === s.col_start) {
        const span = s.col_end - s.col_start + 1;
        head += `<th class="site-head k-${s.kind}" colspan="${span}" data-site="${s.id}" title="校点 ${s.id}">`
          + `${KIND_LABEL[s.kind] || s.kind}${s.no ? " " + s.no : ""}</th>`;
        ci = s.col_end; // 跳过被 colspan 覆盖的列
      }
    } else {
      const mergeCls = c.status === "merged" ? " merge-head" : "";
      head += `<th class="col-head${mergeCls}" data-ci="${ci}" data-status="${c.status || ""}"></th>`;
    }
  }
  head += `</tr>`;

  // 表体：每版本一行
  let body = "";
  for (const v of state.activeVersions) {
    const isBase = v.id === res.base_id;
    body += `<tr class="${isBase ? "row-base" : ""}" data-vid="${esc(v.id)}">`;
    body += `<th class="row-head"><span class="rh-name" title="${esc(v.name)}">${esc(v.name)}</span>`
      + (isBase ? `<span class="rh-base">底本</span>` : "")
      + `<span class="rh-count">${countCjk(v.text)} 汉字</span></th>`;
    for (const c of cols) {
      if (c.kind === "break") {
        body += `<td class="cell col-break" data-ci="${c.ci}"></td>`;
        continue;
      }
      const cell = c.cells ? c.cells[v.id] : null;
      const siteAttr = c.site_id ? ` data-site="${c.site_id}"` : "";
      const swapCls = c.swap && c.swap.includes(v.id) ? " has-swap" : "";
      if (!cell) {
        body += `<td class="cell st-gap site-cell" data-ci="${c.ci}" data-status="gap"${siteAttr}>`
          + `<span class="gap-mark">·</span></td>`;
        continue;
      }
      const cls = [
        "cell",
        `st-${c.status || "equal"}`,
        c.site_id ? "site-cell" : "",
        c.status === "merged" && !c.site_id ? "merge-col" : "",
        swapCls,
        cell.missing ? "missing-char" : "",
      ].filter(Boolean).join(" ");
      let title = "";
      if (cell.missing) title = "避讳缺笔标记";
      if (c.status === "merged" && c.mr && c.mr.length) title = `归并：${c.mr.join("、")}`;
      if (c.site_id) title = (title ? title + "；" : "") + `点击查看校点 ${c.site_id}`;
      body += `<td class="${cls}" data-ci="${c.ci}" data-status="${c.status || ""}"${siteAttr}`
        + (title ? ` title="${esc(title)}"` : "") + `>${esc(cell.ch)}</td>`;
    }
    body += `</tr>`;
  }
  $("#alignGrid").innerHTML = `<thead>${head}</thead><tbody>${body}</tbody>`;
  $("#gridCount").textContent = `共 ${cols.length} 个对齐列 · ${res.sites.length} 个校点（其中标点 ${res.stats.punct}）`;
  applyGridToggles();
}

function applyGridToggles() {
  const grid = $("#alignGrid");
  grid.classList.toggle("only-sites", $("#onlySitesChk").checked);
  grid.classList.toggle("hide-merged", !$("#showMergedChk").checked);
}

/* ------------------------------------------------------------------ */
/* 校点选择与右栏检视器                                                 */
/* ------------------------------------------------------------------ */
function selectSite(id, { scrollGrid = true } = {}) {
  state.selectedId = id;
  $$("#alignGrid .sel").forEach((el) => el.classList.remove("sel"));
  $$(`#alignGrid [data-site="${CSS && CSS.escape ? CSS.escape(id) : id}"]`).forEach((el) => el.classList.add("sel"));
  const jump = $("#siteJump");
  if (jump && state.nav.some((it) => it.id === id)) jump.value = id;
  renderInspector(id);
  if (scrollGrid) {
    const el = $(`#alignGrid td.site-cell[data-site="${id}"]`);
    if (el) {
      const sc = $("#gridScroll");
      const r = el.getBoundingClientRect();
      const cr = sc.getBoundingClientRect();
      sc.scrollLeft += (r.left - cr.left) - 120;
    }
  }
}

function renderInspector(id) {
  const box = $("#inspector");
  if (!state.result || !id) {
    box.innerHTML = `<div class="insp-empty">对勘完成后，此处显示所选校点的各本异文与取舍控件。</div>`;
    return;
  }
  if (id.startsWith("D")) {
    renderDislocationInspector(id, box);
    return;
  }
  const site = state.result.sites.find((s) => s.id === id);
  if (!site) { box.innerHTML = ""; return; }
  const dec = state.decisions[id] || { adopt: state.result.base_id, note: site.note_default, an: "" };
  const baseId = state.result.base_id;
  const hasMergeInside = site.cols.some((ci) => state.result.columns[ci].status === "merged");

  const cards = state.activeVersions.map((v) => {
    const chosen = dec.adopt === v.id;
    const isBase = v.id === baseId;
    let text;
    let gapCls = "";
    if (site.kind === "punct") {
      text = site.readings[v.id] || "∅";
    } else {
      text = site.cjk[v.id] || "";
      if (!text) { text = "（此本无对应文字 · 脱／空位）"; gapCls = " is-gap"; }
    }
    return `
    <label class="reading-card ${chosen ? "chosen" : ""}" data-vid="${esc(v.id)}">
      <input type="radio" name="adopt" value="${esc(v.id)}" ${chosen ? "checked" : ""}>
      <div class="rc-main">
        <div class="rc-name">${esc(v.name)}
          ${isBase ? `<span class="rc-base-tag">底本</span>` : ""}
        </div>
        <div class="rc-text${gapCls}">${esc(text)}</div>
      </div>
    </label>`;
  }).join("");

  const idx = state.nav.findIndex((it) => it.id === id);
  const jumpOpts = state.nav.map((it) =>
    `<option value="${esc(it.id)}" ${it.id === id ? "selected" : ""}>${esc(it.label)}</option>`).join("");

  box.innerHTML = `
    <div class="insp-head">
      <span class="kind-badge k-${site.kind}">${KIND_LABEL[site.kind] || site.kind}</span>
      <span class="insp-id">${site.id}${site.no ? ` · 校点 ${site.no}` : ""}</span>
      ${site.dislocation ? `<span class="disl-tag">错简段内</span>` : ""}
      ${hasMergeInside ? `<span class="disl-tag" style="color:var(--merge);border-color:var(--merge)">跨度含归并字</span>` : ""}
    </div>
    <div class="context-box">
      <span class="ctx-label">底本上下文（黄底为校点跨度）</span>
      ${esc(site.before)}<mark>${esc(site.base_span || site.cjk[baseId] || "")}</mark>${esc(site.after)}
    </div>
    <div class="reading-list" role="radiogroup" aria-label="选择所从版本">${cards}</div>
    <div class="decision-row">
      <label class="chk"><input type="checkbox" class="note-chk" ${dec.note ? "checked" : ""}> 出校（写入校勘记）</label>
    </div>
    <textarea class="an-input" placeholder="校按（可选，将附在本条校记之后）">${esc(dec.an || "")}</textarea>
    <div class="insp-nav">
      <button class="btn" type="button" id="prevSite" ${idx <= 0 ? "disabled" : ""}>← 上一处</button>
      <select class="site-jump" id="siteJump" aria-label="跳转到校点">${jumpOpts}</select>
      <button class="btn" type="button" id="nextSite" ${idx >= state.nav.length - 1 ? "disabled" : ""}>下一处 →</button>
    </div>`;
}

function renderDislocationInspector(id, box) {
  const d = state.result.dislocations.find((x) => x.id === id);
  if (!d) { box.innerHTML = ""; return; }
  const dec = state.decisions[id] || { note: true, an: "" };
  const name = shortName(versionName(d.vid));
  const relatedSite = state.result.sites.find((s) => s.dislocation === d.id);
  box.innerHTML = `
    <div class="insp-head">
      <span class="kind-badge k-variant" style="background:var(--accent)">错简</span>
      <span class="insp-id">${d.id} · ${esc(name)}</span>
    </div>
    <div class="disl-insp">
      <div class="dislo-detail">
        ${d.members.map((m) => `<p>底本第 ${m.base_para + 1} 段「${esc(m.snippet)}……」→ ${esc(name)}第 ${m.v_para + 1} 行</p>`).join("")}
      </div>
      <p>整段移置已由段落锚点识别并归位，对齐表按底本次序展示；此条默认写入校勘记，说明错简情况与整理办法（依底本次第归位）。</p>
      <div class="decision-row">
        <label class="chk"><input type="checkbox" class="note-chk" ${dec.note ? "checked" : ""}> 出校（写入校勘记）</label>
      </div>
      <textarea class="an-input" placeholder="校按（可选，如考订错简成因）">${esc(dec.an || "")}</textarea>
      <div class="insp-nav">
        ${relatedSite ? `<button class="btn primary" type="button" id="gotoRelated">定位段内首个校点（${relatedSite.id}）</button>` : ""}
      </div>
    </div>`;
}

function bindInspector() {
  const box = $("#inspector");
  box.addEventListener("change", (e) => {
    const id = state.selectedId;
    if (!id) return;
    if (e.target.matches('input[name="adopt"]')) {
      state.decisions[id].adopt = e.target.value;
      $$(".reading-card", box).forEach((c) => c.classList.toggle("chosen", c.dataset.vid === e.target.value));
      scheduleGenerate();
    } else if (e.target.classList.contains("note-chk")) {
      state.decisions[id].note = e.target.checked;
      scheduleGenerate();
    }
  });
  box.addEventListener("input", (e) => {
    if (e.target.classList.contains("an-input") && state.selectedId) {
      state.decisions[state.selectedId].an = e.target.value;
      scheduleGenerate();
    }
  });
  box.addEventListener("click", (e) => {
    if (e.target.closest("#prevSite")) navigateNav(-1);
    else if (e.target.closest("#nextSite")) navigateNav(1);
    else if (e.target.closest("#gotoRelated")) {
      const d = state.result.dislocations.find((x) => x.id === state.selectedId);
      const s = state.result.sites.find((x) => x.dislocation === d.id);
      if (s) selectSite(s.id);
    }
  });
  box.addEventListener("change", (e) => {
    if (e.target.id === "siteJump") selectSite(e.target.value);
  });
}

function navigateNav(delta) {
  const i = state.nav.findIndex((it) => it.id === state.selectedId);
  const j = i + delta;
  if (j >= 0 && j < state.nav.length) selectSite(state.nav[j].id);
}

/* 网格点击委托 */
function bindGrid() {
  $("#alignGrid").addEventListener("click", (e) => {
    const hit = e.target.closest("[data-site]");
    if (hit) selectSite(hit.dataset.site);
  });
  $("#disloBox").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-goto]");
    if (btn) {
      selectSite(btn.dataset.goto);
      $("#inspector").scrollIntoView({ behavior: "smooth", block: "start" });
    }
  });
  document.addEventListener("keydown", (e) => {
    if (!state.result || $("#resultSection").hidden) return;
    const tag = (e.target.tagName || "").toLowerCase();
    if (["input", "textarea", "select"].includes(tag)) return;
    if (e.key === "ArrowLeft") { e.preventDefault(); navigateNav(-1); }
    if (e.key === "ArrowRight") { e.preventDefault(); navigateNav(1); }
  });
}

/* ------------------------------------------------------------------ */
/* 校勘记生成 / 复制 / 下载                                            */
/* ------------------------------------------------------------------ */
async function generateRecord(initial = false) {
  if (!state.result) return;
  const status = $("#genStatus");
  if (status) status.textContent = initial ? "正在生成…" : "取舍已更新，重新生成…";
  clearTimeout(state.genTimer);
  const doGen = async () => {
    try {
      const data = await api("/api/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          versions: state.activeVersions.map(({ id, name, text }) => ({ id, name, text })),
          base_id: state.baseId,
          decisions: state.decisions,
          options: {
            title: $("#titleInput").value.trim() || "文集",
            appendix: $("#optAppendixChk").checked,
            normalize_output: $("#optNormalizeChk").checked,
          },
        }),
      });
      state.generated = data;
      $("#recordView").textContent = data.record;
      $("#textView").textContent = data.critical_text;
      if (status) status.textContent = `已生成 · ${data.entries.length} 条校记 · ${new Date().toLocaleTimeString()}`;
    } catch (e) {
      if (status) status.textContent = "生成失败：" + e.message;
      toast("校勘记生成失败：" + e.message, "error");
    }
  };
  if (initial) await doGen();
  else state.genTimer = setTimeout(doGen, 350);
}
function scheduleGenerate() { if (state.result) generateRecord(false); }

async function copyText(text, okMsg) {
  try {
    if (navigator.clipboard && window.isSecureContext !== false) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    toast(okMsg || "已复制到剪贴板");
  } catch (_) {
    toast("复制失败，请手动选择文本复制", "error");
  }
}
function downloadFile(filename, text, mime) {
  const blob = new Blob([text], { type: `${mime};charset=utf-8` });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 3000);
  toast(`已下载 ${filename}`);
}

function bindRecordTools() {
  $("#genBtn").addEventListener("click", async () => {
    await generateRecord(true);
    $(".tabs").querySelector('[data-tab="record"]').click();
    $(".record-panel").scrollIntoView({ behavior: "smooth", block: "start" });
  });
  $("#copyRecordBtn").addEventListener("click", () => {
    if (state.generated) copyText(state.generated.record, "校勘记已复制");
  });
  $("#copyTextBtn").addEventListener("click", () => {
    if (state.generated) copyText(state.generated.critical_text, "校定正文已复制");
  });
  $("#dlRecordBtn").addEventListener("click", () => {
    if (!state.generated) return;
    const title = ($("#titleInput").value.trim() || "文集").replace(/[\\/:*?"<>|]/g, "");
    downloadFile(`《${title}》校勘记.md`, state.generated.record, "text/markdown");
  });
  $("#dlTextBtn").addEventListener("click", () => {
    if (!state.generated) return;
    const title = ($("#titleInput").value.trim() || "文集").replace(/[\\/:*?"<>|]/g, "");
    downloadFile(`《${title}》校定正文.txt`, state.generated.critical_text, "text/plain");
  });
  $$(".tab").forEach((tab) => tab.addEventListener("click", () => {
    $$(".tab").forEach((t) => t.classList.toggle("active", t === tab));
    const which = tab.dataset.tab;
    $("#recordView").hidden = which !== "record";
    $("#textView").hidden = which !== "text";
  }));
  $("#optAppendixChk").addEventListener("change", scheduleGenerate);
  $("#optNormalizeChk").addEventListener("change", scheduleGenerate);
  $("#titleInput").addEventListener("input", scheduleDraftSave);
}

/* ------------------------------------------------------------------ */
/* 全局开关                                                            */
/* ------------------------------------------------------------------ */
function bindToggles() {
  $("#onlySitesChk").addEventListener("change", applyGridToggles);
  $("#showMergedChk").addEventListener("change", applyGridToggles);
  $("#optPunctNav").addEventListener("change", (e) => {
    state.punctNav = e.target.checked;
    if (state.result) {
      buildNav();
      const cur = state.selectedId;
      if (cur && cur.startsWith("S")) {
        const site = state.result.sites.find((s) => s.id === cur);
        if (site && site.kind === "punct" && !state.punctNav) {
          selectSite(state.nav[0].id);
        } else {
          renderInspector(cur);
        }
      }
    }
    saveDraft();
  });
}

/* ------------------------------------------------------------------ */
/* 启动                                                                */
/* ------------------------------------------------------------------ */
async function init() {
  bindVersionCards();
  bindInspector();
  bindGrid();
  bindRecordTools();
  bindToggles();
  $("#runBtn").addEventListener("click", runCollate);
  $("#addVersionBtn").addEventListener("click", addVersionCard);
  $("#loadSampleBtn").addEventListener("click", () => loadSample({ autoRun: true }).catch((e) => toast("样例加载失败：" + e.message, "error")));

  const draft = loadDraft();
  if (draft && Array.isArray(draft.versions) && draft.versions.length >= 2
      && draft.versions.some((v) => v.text && v.text.trim())) {
    state.versions = draft.versions;
    state.baseId = draft.baseId && draft.versions.some((v) => v.id === draft.baseId) ? draft.baseId : draft.versions[0].id;
    if (draft.title) $("#titleInput").value = draft.title;
    if (typeof draft.punctNav === "boolean") { $("#optPunctNav").checked = draft.punctNav; state.punctNav = draft.punctNav; }
    if (typeof draft.appendix === "boolean") $("#optAppendixChk").checked = draft.appendix;
    if (typeof draft.normalize === "boolean") $("#optNormalizeChk").checked = draft.normalize;
    if (typeof draft.onlySites === "boolean") $("#onlySitesChk").checked = draft.onlySites;
    if (typeof draft.showMerged === "boolean") $("#showMergedChk").checked = draft.showMerged;
    renderVersionCards();
    toast("已恢复上次录入的录文草稿，点击「开始对勘」");
  } else {
    try {
      await loadSample({ autoRun: true });
    } catch (e) {
      renderVersionCards();
      toast("样例加载失败，请确认后端已启动：" + e.message, "error");
    }
  }
}

document.addEventListener("DOMContentLoaded", init);
