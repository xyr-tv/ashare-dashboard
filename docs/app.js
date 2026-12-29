/* A股估值看板 · 纯静态版（data/idx 分片：首屏只拉第 0 片 100 只，其余后台补齐） */
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = {
  pct: (v, d = 2) => v == null ? '—' : (v > 0 ? '+' : '') + Number(v).toFixed(d) + '%',
  num: (v, d = 2) => v == null ? '—' : Number(v).toFixed(d),
  mcap: v => v == null ? '—' : v >= 10000 ? (v / 10000).toFixed(2) + ' 万亿' : v.toFixed(0) + ' 亿',
  cash: v => v == null ? '—' : parseFloat(Number(v).toFixed(3)) + ''
};
const pc = v => v == null || v === 0 ? 'flat' : v > 0 ? 'up' : 'down';

const DIV = [[null, '不限'], [2, '≥2%'], [3, '≥3%'], [4, '≥4%'], [5, '≥5%']];
const PEB = [['all', '不限'], ['0-10', '0–10'], ['10-20', '10–20'], ['20-30', '20–30'], ['30+', '30以上']];
const PAGE_SIZE = 30;

const state = {
  all: [], indexes: [], meta: {},
  shardSize: 100, totalShards: 0, totalCount: 0, loadedShards: 0, filled: 0, loadedAll: false,
  q: '', sort: 'div', page: 1, filtered: [],
  watch: new Set(JSON.parse(localStorage.getItem('ashare_watch') || '[]')),
  filters: { divMin: null, divMax: null, peMin: null, peMax: null },
  temp: { divMin: null, divMax: null, peMin: null, peMax: null },
  current: null
};
const saveW = () => localStorage.setItem('ashare_watch', JSON.stringify([...state.watch]));

/* ---------- 本地筛选 / 排序 / 分页 ---------- */
function inRange(v, lo, hi, positive) {
  if (lo == null && hi == null) return true;
  if (v == null) return false;
  if (positive && !(v > 0)) return false;
  if (lo != null && v < lo) return false;
  if (hi != null && v > hi) return false;
  return true;
}
function nullCmp(key, dir) {
  return (a, b) => {
    const x = a[key], y = b[key];
    if (x == null && y == null) return 0;
    if (x == null) return 1;
    if (y == null) return -1;
    return (x - y) * dir;
  };
}
// PE 排序：亏损（PE<=0）或缺失视为无效，统一排末尾，避免“最便宜”被负值占位
function peCmp(a, b) {
  const x = a.pe > 0 ? a.pe : null, y = b.pe > 0 ? b.pe : null;
  if (x == null && y == null) return 0;
  if (x == null) return 1;
  if (y == null) return -1;
  return x - y;
}
function computeFiltered() {
  const q = state.q.trim().toLowerCase();
  const f = state.filters;
  let arr = state.all.filter(s => {
    if (q && !(s.code.includes(q) || (s.name || '').toLowerCase().includes(q) || (s.symbol || '').includes(q))) return false;
    if (!inRange(s.avg_div_yield_5y, f.divMin, f.divMax, false)) return false;
    if (!inRange(s.pe, f.peMin, f.peMax, true)) return false;
    return true;
  });
  const sorts = {
    div: nullCmp('div_yield_ttm', -1),
    avgdiv: nullCmp('avg_div_yield_5y', -1),
    pe: peCmp,
    npg: nullCmp('avg_np_growth5', -1),
    cagr: nullCmp('cagr5', -1),
    mcap: nullCmp('mcap_yi', -1),
    pct: nullCmp('pct', -1)
  };
  return arr.sort(sorts[state.sort] || sorts.div);
}

function card(s) {
  const fav = state.watch.has(s.code);
  const deepTag = s.deep
    ? ''
    : '<span class="flag" style="color:var(--ink3);background:#F2F2F7;border-color:var(--line)">深度排队中</span>';
  return `<div class="stock-card" data-code="${s.code}">
   <div class="stock-main">
     <div class="stock-name">${esc(s.name)} ${deepTag}</div>
     <div class="stock-code">${s.code} · 市值 ${fmt.mcap(s.mcap_yi)}</div>
     <div class="stock-metrics">
       <div class="metric"><div class="k">股息TTM</div>
         <div class="v gold">${s.div_yield_ttm != null ? fmt.num(s.div_yield_ttm) + '%' : '—'}</div>
         <div class="sub2">5均 ${s.avg_div_yield_5y != null ? fmt.num(s.avg_div_yield_5y) + '%' : '—'}</div></div>
       <div class="metric"><div class="k">PE</div>
         <div class="v">${fmt.num(s.pe, 1)}</div>
         <div class="sub2">PB ${fmt.num(s.pb, 2)}</div></div>
       <div class="metric"><div class="k">利润增速</div>
         <div class="v ${pc(s.avg_np_growth5)}">${s.avg_np_growth5 != null ? fmt.pct(s.avg_np_growth5, 1) : '—'}</div>
         <div class="sub2">${s.deep ? '21–25均值' : '待回填'}</div></div>
     </div>
   </div>
   <div class="stock-right">
     <button class="fav-btn ${fav ? 'on' : ''}" data-fav="${s.code}">${fav ? '★' : '☆'}</button>
     <div style="text-align:right"><div class="stock-price">${fmt.num(s.price)}</div>
     <div class="stock-pct ${pc(s.pct)}">${fmt.pct(s.pct)}</div></div>
   </div></div>`;
}

function renderList(reset) {
  if (reset) state.page = 1;
  state.filtered = computeFiltered();
  paint();
}
function metaText() {
  const shown = Math.min(state.page * PAGE_SIZE, state.filtered.length);
  const loading = state.loadedAll ? '' : ` · 数据载入中 ${state.filled}/${state.totalCount}`;
  return `共 ${state.filtered.length} 只 · 已显示 ${shown}${loading}`;
}
function paint() {
  const shown = state.filtered.slice(0, state.page * PAGE_SIZE);
  $('#stock-list').innerHTML = shown.map(card).join('') ||
    `<div class="empty"><div class="big">🔍</div><h3>没有匹配股票</h3><p>调整搜索词或筛选条件。</p></div>`;
  $('#result-meta').textContent = metaText();
  $('#load-more').style.display = shown.length < state.filtered.length ? 'block' : 'none';
}
function loadMore() { state.page++; paint(); }

function renderWatch() {
  const arr = state.all.filter(s => state.watch.has(s.code));
  $('#watch-count').textContent = state.watch.size + ' 只';
  $('#watch-list').innerHTML = arr.length ? arr.map(card).join('') :
    `<div class="empty"><div class="big">⭐</div><h3>暂无自选</h3><p>在市场页点 ☆ 加入；自选保存在本设备浏览器。</p></div>`;
}

/* ---------- 筛选弹层 ---------- */
const numOrNull = v => {
  const t = String(v ?? '').trim();
  if (t === '') return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
};
function writeInputs() {
  const f = state.temp;
  $('#f-div-min').value = f.divMin ?? '';
  $('#f-div-max').value = f.divMax ?? '';
  $('#f-pe-min').value = f.peMin ?? '';
  $('#f-pe-max').value = f.peMax ?? '';
}
function readInputs() {
  state.temp.divMin = numOrNull($('#f-div-min').value);
  state.temp.divMax = numOrNull($('#f-div-max').value);
  state.temp.peMin = numOrNull($('#f-pe-min').value);
  state.temp.peMax = numOrNull($('#f-pe-max').value);
}
function renderChips() {
  const f = state.temp;
  const divHit = v => v === null ? (f.divMin == null && f.divMax == null)
    : (f.divMin === v && f.divMax == null);
  const peHit = (lo, hi) => lo === null ? (f.peMin == null && f.peMax == null)
    : (f.peMin === lo && f.peMax === hi);
  $('#f-div').innerHTML = DIV.map(([v, l]) => `<button class="f-chip ${divHit(v) ? 'active' : ''}" data-div="${v ?? ''}">${l}</button>`).join('');
  $('#f-pe').innerHTML = PEB.map(([v, l]) => {
    const [lo, hi] = v === 'all' ? [null, null]
      : v === '0-10' ? [0, 10] : v === '10-20' ? [10, 20] : v === '20-30' ? [20, 30] : [30, null];
    return `<button class="f-chip ${peHit(lo, hi) ? 'active' : ''}" data-lo="${lo ?? ''}" data-hi="${hi ?? ''}" data-pe="${v}">${l}</button>`;
  }).join('');
}
const openF = () => { state.temp = { ...state.filters }; renderChips(); writeInputs(); $('#filter-mask').classList.add('open'); $('#filter-sheet').classList.add('open'); };
const closeF = () => { $('#filter-mask').classList.remove('open'); $('#filter-sheet').classList.remove('open'); };
function syncBadge() {
  const f = state.filters;
  const n = (f.divMin != null || f.divMax != null ? 1 : 0) + (f.peMin != null || f.peMax != null ? 1 : 0);
  $('#filter-btn').classList.toggle('active', n > 0);
  $('#filter-btn').classList.toggle('has', n > 0);
  $('#filter-badge').textContent = n;
}

/* ---------- PE 图 ---------- */
function peBlock(pe) {
  if (!pe || !pe.stats) return `<div class="section"><h3>PE 历史分位（近5年）</h3><div class="no-data">该股票 PE 历史尚未回填，将在每日批次中更新。</div></div>`;
  const st = pe.stats;
  const series = pe.series || [];
  const W = 320, H = 130, P = 8;
  const pts = series.filter(p => p.pe > 0);
  let path = '', cur = [W - P, H - P];
  if (pts.length > 1) {
    const vals = pts.map(p => p.pe);
    const min = Math.min(...vals), max = Math.max(...vals);
    const xy = pts.map((p, i) => {
      const x = P + i / (pts.length - 1) * (W - 2 * P);
      const y = H - P - ((p.pe - min) / (max - min || 1)) * (H - 2 * P);
      return [x, y];
    });
    path = xy.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ');
    cur = xy[xy.length - 1];
  }
  return `<div class="section"><h3>PE 历史分位（近5年）</h3>
    <div class="h-note">${st.start_date} 至 ${st.end_date} · ${st.points} 个交易日</div>
    <div class="pe-gauge">
      <div class="pe-track"><div class="pe-marker" style="left:${st.percentile}%"></div></div>
      <div class="pe-labels"><span>低估区</span><span>当前分位 <b style="color:var(--ink)">${st.percentile}%</b></span><span>高估区</span></div>
    </div>
    <svg class="pe-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
      ${path ? `<path d="${path}" fill="none" stroke="#0A84FF" stroke-width="2" vector-effect="non-scaling-stroke"/>` : ''}
      <circle cx="${cur[0]}" cy="${cur[1]}" r="3.5" fill="#0A84FF"/>
    </svg>
    <div class="pe-stats">
      <div class="pe-stat"><div class="k">当前PE</div><div class="v">${st.current}</div></div>
      <div class="pe-stat"><div class="k">最低</div><div class="v down">${st.min}</div></div>
      <div class="pe-stat"><div class="k">中位</div><div class="v">${st.median}</div></div>
      <div class="pe-stat"><div class="k">最高</div><div class="v up">${st.max}</div></div>
    </div></div>`;
}

/* ---------- 详情 ---------- */
async function openDetail(code) {
  state.current = code;
  let base = state.all.find(s => s.code === code);
  if (!base && allPromise) {  // 深链打开时该股可能还在后面的分片里
    await Promise.race([allPromise, new Promise(r => setTimeout(r, 8000))]);
    base = state.all.find(s => s.code === code);
  }
  base = base || { code };
  $('#d-nav-title').textContent = base.name || '加载中';
  $('#detail-body').innerHTML = '<div class="loading"><div class="spinner"></div>正在读取本地数据…</div>';
  $('#detail').classList.add('open');
  history.pushState({ stock: code }, '', '#/stock/' + code);
  const fav = state.watch.has(code);
  $('#d-fav').textContent = fav ? '★' : '☆';
  $('#d-fav').classList.toggle('on', fav);

  let deep = null;
  try {
    const r = await fetch(`data/deep/${code}.json`);
    if (r.ok) deep = await r.json();
  } catch (e) { /* 静态文件缺失时按未回填处理 */ }

  const s = { ...base, ...(deep || {}) };
  $('#d-nav-title').textContent = esc(s.name);
  const years = ['2021', '2022', '2023', '2024', '2025'];
  const yoy = s.yoy || {}, np = s.np || {}, by = s.div_by_year || {};
  const maxAbs = Math.max(10, ...years.map(y => Math.abs(yoy[y] || 0)));
  const bars = years.map((y, i) => {
    const v = yoy[y], left = `left:${i * 20}%`;
    if (v == null) return `<div class="bar-col" style="${left}"><span class="bar-year">${y.slice(2)}</span></div>`;
    const h = Math.max(3, Math.abs(v) / maxAbs * 58), pos = v >= 0;
    return `<div class="bar-col" style="${left};--h:${h}px">
      <div class="bar-val ${pos ? 'pos' : 'neg'}">${v.toFixed(1)}</div>
      <div class="bar ${pos ? 'pos' : 'neg'}" style="height:${h}px"></div><span class="bar-year">${y.slice(2)}</span></div>`;
  }).join('');
  const pfRows = years.slice().reverse().map(y => {
    const v = yoy[y];
    return `<tr><td>${y}年${Math.abs(v || 0) >= 50 ? '<span class="flag">波动</span>' : ''}</td>
      <td class="nowrap">${np[y] != null ? Number(np[y]).toFixed(2) + ' 亿' : '—'}</td>
      <td class="nowrap ${pc(v)}" style="font-weight:700">${fmt.pct(v, 2)}</td></tr>`;
  }).join('');
  const yRows = years.slice().reverse().map(y => {
    const d = by[y] || {};
    return `<tr><td>${y}</td><td class="nowrap">${d.dps ? fmt.cash(d.dps) : '0'}</td>
      <td class="nowrap">${d.total_yi != null ? fmt.num(d.total_yi, 1) : '—'}</td>
      <td class="nowrap" style="color:var(--gold);font-weight:700">${d.yield != null ? fmt.num(d.yield) + '%' : '—'}</td></tr>`;
  }).join('');
  const div5 = s.div5 || [];
  const p = s.profile || {};
  const site = (p.website || '').replace(/^https?:\/\//, '');
  const introLong = (p.intro || '').length > 120;
  const warn = Math.abs(yoy['2025'] || 0) >= 50 ? `<div class="notice"><div class="t">⚠ 数据波动提示</div>
    <p>第三方源显示 2025 年同比 ${fmt.pct(yoy['2025'], 2)}，可能存在口径错位，请以公司年报为准。</p></div>` : '';
  const pending = deep ? '' : `<div class="notice"><div class="t">⏳ 深度数据排队中</div>
    <p>该股票的近5年分红、利润、公司简介与 PE 历史尚未包含在当前批次。云端任务按市值分批回填；可在 GitHub Actions 手动触发并填入代码优先更新。</p></div>`;

  $('#detail-body').innerHTML = `
   <div class="d-head">
     <div class="d-name">${esc(s.name)}</div>
     <div class="d-code">${s.code} · 市值 ${fmt.mcap(s.mcap_yi)} · PB ${fmt.num(s.pb, 2)}</div>
     <div class="d-price-row"><span class="d-price">${fmt.num(s.price)}</span>
       <span class="d-pct ${pc(s.pct)}">${fmt.pct(s.pct)} 今日</span></div>
   </div>
   <div class="cards3">
     <div class="kpi"><div class="k">股息TTM</div><div class="v gold">${s.div_yield_ttm != null ? fmt.num(s.div_yield_ttm) + '%' : '—'}</div>
       <div class="sub">每股 ${s.dps_ttm != null ? fmt.cash(s.dps_ttm) : '—'}</div></div>
     <div class="kpi"><div class="k">5年均股息</div><div class="v gold">${s.avg_div_yield_5y != null ? fmt.num(s.avg_div_yield_5y) + '%' : '—'}</div>
       <div class="sub">2021–2025</div></div>
     <div class="kpi"><div class="k">5年利润增速</div><div class="v ${pc(s.avg_np_growth5)}">${s.avg_np_growth5 != null ? fmt.pct(s.avg_np_growth5, 1) : '—'}</div>
       <div class="sub">2021–2025 同比均值</div></div>
   </div>
   ${peBlock(s.pe)}
   ${pending}
   ${warn}
   <div class="section"><h3>公司简介</h3>
     <div class="tag-row">${p.industry ? `<span class="tag">${esc(p.industry)}</span>` : ''}
       ${p.list_date ? `<span class="tag">上市 ${esc(p.list_date)}</span>` : ''}</div>
     ${p.main_business ? `<div class="biz"><b>主营业务：</b>${esc(p.main_business)}</div>` : ''}
     ${p.intro ? `<div class="intro" id="intro">${esc(p.intro)}</div>${introLong ? '<button class="link-btn" id="intro-btn">展开全部 ▾</button>' : ''}` : '<div class="no-data">暂无简介（待回填）</div>'}
     ${site ? `<div style="margin-top:8px"><a class="website" href="https://${esc(site)}" target="_blank" rel="noopener">${esc(site)}</a></div>` : ''}
   </div>
   <div class="section"><h3>近5年分红</h3>
     <div class="h-note">按除息日，税前；年度股息率＝当年分红总额÷当年末市值（每股为税前每股派息）</div>
     <div class="div-summary">
       <div class="div-sum"><div class="k">5年累计</div><div class="v">${s.div5y_total_yi != null ? fmt.num(s.div5y_total_yi, 0) + ' 亿' : '—'}</div></div>
       <div class="div-sum"><div class="k">年均分红</div><div class="v">${s.div5y_total_yi != null ? fmt.num(s.div5y_total_yi / 5, 1) + ' 亿' : '—'}</div></div>
       <div class="div-sum"><div class="k">平均股息率</div><div class="v gold">${s.avg_div_yield_5y != null ? fmt.num(s.avg_div_yield_5y) + '%' : '—'}</div></div>
     </div>
     <div class="h-note" style="margin-top:-4px">平均股息率 ＝ 年均分红总额 ÷ 当前总市值（现价口径）${s.avg_div_yield_5y_ye != null ? `；年末价口径对照 ${fmt.num(s.avg_div_yield_5y_ye)}%` : ''}</div>
     <table class="pf-table"><thead><tr><th>年度</th><th>每股</th><th>总额/亿</th><th>股息率</th></tr></thead><tbody>${yRows}</tbody></table>
     <div class="div-list-title">逐笔除息（${div5.length}）</div>
     ${div5.length ? div5.map(e => `<div class="div-item"><span class="div-date">${e.date}</span><span class="div-cash">${fmt.cash(e.dps)} 元</span></div>`).join('') : '<div class="no-data">暂无记录（待回填）</div>'}
   </div>
   <div class="section"><h3>近5年利润增速</h3>
     <div class="chart"><div class="zero-line"></div><div class="bars">${bars}</div></div></div>
   <div class="section"><h3>归母净利润</h3>
     <table class="pf-table"><thead><tr><th>年度</th><th>净利润</th><th>同比</th></tr></thead><tbody>${pfRows}</tbody></table></div>`;
}
const hideDetail = () => { $('#detail').classList.remove('open'); state.current = null; };

/* ---------- 事件 ---------- */
document.querySelectorAll('.tab').forEach(b => b.onclick = () => {
  state.view = b.dataset.view;
  ['market', 'watch', 'about'].forEach(x => $('#view-' + x).style.display = x === state.view ? 'block' : 'none');
  document.querySelectorAll('.tab').forEach(x => x.classList.toggle('active', x === b));
  if (state.view === 'watch') renderWatch();
  history.replaceState(null, '', '#/' + state.view);
});
let timer;
$('#search').oninput = e => { clearTimeout(timer); timer = setTimeout(() => { state.q = e.target.value; renderList(true); }, 250); };
$('#sort-row').onclick = e => {
  const p = e.target.closest('.pill'); if (!p) return;
  document.querySelectorAll('.pill').forEach(x => x.classList.remove('active'));
  p.classList.add('active'); state.sort = p.dataset.sort; renderList(true);
};
$('#load-more').onclick = loadMore;
$('#filter-btn').onclick = openF;
$('#filter-mask').onclick = closeF;
$('#f-div').onclick = e => {
  const c = e.target.closest('.f-chip'); if (!c) return;
  const v = c.dataset.div === '' ? null : Number(c.dataset.div);
  state.temp.divMin = v; state.temp.divMax = null;
  writeInputs(); renderChips();
};
$('#f-pe').onclick = e => {
  const c = e.target.closest('.f-chip'); if (!c) return;
  const lo = c.dataset.lo === '' ? null : Number(c.dataset.lo);
  const hi = c.dataset.hi === '' ? null : Number(c.dataset.hi);
  state.temp.peMin = lo; state.temp.peMax = hi;
  writeInputs(); renderChips();
};
document.querySelectorAll('#f-div-min,#f-div-max,#f-pe-min,#f-pe-max').forEach(inp => {
  inp.oninput = () => { readInputs(); renderChips(); };
});
$('#f-reset').onclick = () => {
  state.filters = { divMin: null, divMax: null, peMin: null, peMax: null };
  state.temp = { ...state.filters };
  syncBadge(); closeF(); renderList(true);
};
$('#f-apply').onclick = () => {
  readInputs();
  const f = state.temp;
  if (f.divMin != null && f.divMax != null && f.divMin > f.divMax) [f.divMin, f.divMax] = [f.divMax, f.divMin];
  if (f.peMin != null && f.peMax != null && f.peMin > f.peMax) [f.peMin, f.peMax] = [f.peMax, f.peMin];
  state.filters = { ...f };
  syncBadge(); closeF(); renderList(true);
};
document.addEventListener('click', e => {
  const ib = e.target.closest('#intro-btn');
  if (ib) { const box = $('#intro'), on = box.classList.toggle('expanded'); ib.textContent = on ? '收起 ▴' : '展开全部 ▾'; return; }
  const f = e.target.closest('[data-fav]');
  if (f) { e.stopPropagation(); const c = f.dataset.fav; state.watch.has(c) ? state.watch.delete(c) : state.watch.add(c); saveW();
    if (state.view === 'watch') renderWatch(); else renderList(false); return; }
  const card = e.target.closest('.stock-card');
  if (card) openDetail(card.dataset.code);
});
$('#detail-back').onclick = () => { if (history.state && history.state.stock) history.back(); else { hideDetail(); history.replaceState(null, '', '#/market'); } };
$('#d-fav').onclick = () => {
  if (!state.current) return;
  state.watch.has(state.current) ? state.watch.delete(state.current) : state.watch.add(state.current); saveW();
  const on = state.watch.has(state.current);
  $('#d-fav').textContent = on ? '★' : '☆'; $('#d-fav').classList.toggle('on', on);
};
window.addEventListener('popstate', () => { if (!location.hash.startsWith('#/stock')) hideDetail(); });

/* ---------- 分片加载（首屏 100 只，其余后台补齐） ---------- */
let allPromise = null;

async function fetchShard(i) {
  const r = await fetch(`data/idx/${i}.json`, { cache: 'force-cache' });
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}
function placeShard(i, arr) {
  const base = i * state.shardSize;
  for (let k = 0; k < arr.length; k++) state.all[base + k] = arr[k];
  state.filled += arr.length;
  state.loadedShards++;
}
function updateMetaLine() {
  const d = state.meta;
  let t = `交易日 ${d.trade_date || '—'} · 更新 ${d.generated_at || '—'} · 共 ${state.totalCount} 只`;
  if (!state.loadedAll) t += ` · 载入 ${state.loadedShards}/${state.totalShards} 片`;
  $('#meta-line').textContent = t;
}
function afterBatch() {
  updateMetaLine();
  // 用户停在顶部且未进详情时才重排，避免阅读中列表跳动
  if (!state.current && window.scrollY < 240) { renderList(false); return; }
  $('#result-meta').textContent = metaText();
}
async function loadRemaining() {
  const CONC = 4;
  for (let i = 1; i < state.totalShards; i += CONC) {
    const jobs = [];
    for (let k = 0; k < CONC && i + k < state.totalShards; k++) {
      const idx = i + k;
      jobs.push(fetchShard(idx).then(a => placeShard(idx, a))
        .catch(() => { state.loadedShards++; }));
    }
    await Promise.all(jobs);
    afterBatch();
  }
  state.loadedAll = true;
  updateMetaLine();
  renderList(false);
  if (state.view === 'watch') renderWatch();
}

/* ---------- 启动 ---------- */
(async function boot() {
  syncBadge();
  try {
    const d = await fetch('data/idx/meta.json').then(r => {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    });
    state.shardSize = d.shard_size || 100;
    state.totalShards = d.shards || 0;
    state.totalCount = d.count || 0;
    state.meta = { generated_at: d.generated_at, trade_date: d.trade_date };
    state.indexes = d.indexes || [];
    state.all = new Array(state.totalCount);
    $('#index-bar').innerHTML = state.indexes.map(x => `<div class="idx-card"><div class="idx-name">${esc(x.name)}</div>
      <div class="idx-val">${fmt.num(x.price)}</div><div class="idx-pct ${pc(x.pct)}">${fmt.pct(x.pct)}</div></div>`).join('');
  } catch (e) {
    $('#meta-line').textContent = '数据加载失败';
    $('#stock-list').innerHTML = `<div class="empty"><div class="big">⚠️</div><h3>无法加载 data/idx/meta.json</h3>
      <p>请通过静态服务器或 GitHub Pages 访问（不要直接双击 index.html）。<br>${esc(e.message)}</p></div>`;
    return;
  }
  updateMetaLine();

  // 首屏：只拉第 0 片（100 只，大市值在前）
  if (state.totalShards > 0) {
    try { placeShard(0, await fetchShard(0)); } catch (e) { /* 首片失败则退化为空列表 */ }
  }
  renderList(true);
  updateMetaLine();

  if (state.totalShards > 1) allPromise = loadRemaining();
  else { state.loadedAll = true; updateMetaLine(); renderList(false); }

  const m = location.hash.match(/^#\/stock\/(\d{6})/);
  if (m) openDetail(m[1]);

  if (allPromise) await allPromise;
})();
