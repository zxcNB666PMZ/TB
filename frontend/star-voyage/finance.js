/* ==========================================
   财务工作台前端逻辑
   - 登录（用户名密码换 token）
   - 财务总览（实时数据）
   - 发票台账（搜索/筛选/列表）
   - AI 财务助手（复用后端 agent）
   - 待办（存服务器，多设备同步）
   - 多维表格同步入口
   ========================================== */
(() => {
  "use strict";

  const $ = (s) => document.querySelector(s);
  const $$ = (s) => [...document.querySelectorAll(s)];
  const TOKEN_KEY = "fin-token";
  let token = localStorage.getItem(TOKEN_KEY) || "";
  let me = null;

  /* ---------------- 基础工具 ---------------- */
  function notify(text) {
    const t = $("#toast");
    if (!t) return;
    t.textContent = text;
    t.classList.add("show");
    clearTimeout(t._tid);
    t._tid = setTimeout(() => t.classList.remove("show"), 2800);
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  function money(n) {
    return "¥" + Number(n || 0).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      ...opts,
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: "Bearer " + token } : {}),
        ...(opts.headers || {}),
      },
    });
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (res.status === 401) {
      logout();
      throw new Error("登录已失效，请重新登录");
    }
    if (!res.ok) {
      throw new Error((data && (data.detail || data.message)) || ("请求失败 " + res.status));
    }
    return data;
  }

  /* ---------------- 登录 ---------------- */
  function buildLogin() {
    if ($("#fin-login")) return;
    const mask = document.createElement("div");
    mask.className = "fin-login-mask";
    mask.id = "fin-login";
    mask.innerHTML = `
      <form class="fin-login-card" id="fin-login-form">
        <h1>财务智能工作台</h1>
        <p>发票台账 · AI 查账 · 报销核算 · 多设备同步</p>
        <label>邮箱或用户名<input id="fin-user" autocomplete="username" maxlength="254" required></label>
        <label>密码<input id="fin-pass" type="password" autocomplete="current-password" required></label>
        <button type="submit" id="fin-submit">登 录</button>
        <p class="fin-login-err" id="fin-login-err"></p>
      </form>`;
    document.body.append(mask);
    window.attachEmailAccountUI?.(mask);

    $("#fin-login-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = $("#fin-submit");
      const err = $("#fin-login-err");
      err.textContent = "";
      btn.disabled = true;
      btn.textContent = "登录中…";
      try {
        const data = await api("/api/login", {
          method: "POST",
          body: JSON.stringify({
            username: $("#fin-user").value.trim(),
            password: $("#fin-pass").value,
          }),
        });
        token = data.token;
        me = { username: data.username, role: data.role, pages: data.pages };
        localStorage.setItem(TOKEN_KEY, token);
        mask.remove();
        notify(`欢迎回来，${data.username}`);
        boot();
      } catch (ex) {
        err.textContent = ex.message;
      } finally {
        btn.disabled = false;
        btn.textContent = "登 录";
      }
    });
  }

  function logout(reload = true) {
    stopVipBadge();
    token = "";
    me = null;
    shopApp?.unmount();
    shopApp=null;
    document.getElementById('shop')?.remove();
    localStorage.removeItem(TOKEN_KEY);
    document.querySelectorAll('dialog[open]').forEach(d => d.close());
    document.querySelectorAll('.subpage').forEach(p => { p.innerHTML = ''; p.classList.add('hidden'); });
    const badge = $("#fin-user-badge");
    if (badge) badge.remove();
    document.getElementById('fin-vip-center')?.remove();
    document.getElementById('shop-links')?.remove();
    if (logState.timer) { clearInterval(logState.timer); logState.timer = null; }
    if (reload) buildLogin();
  }

  let shopApp=null;
  async function ensureLogin() {
    if (!token) { buildLogin(); return false; }
    try {
      me = await api("/api/me");
      return true;
    } catch (e) {
      buildLogin();
      return false;
    }
  }

  /* ---------------- 财务总览 ---------------- */
  async function loadOverview() {
    let data;
    try {
      data = await api("/api/overview");
    } catch (e) {
      notify("读取概览失败：" + e.message);
      return;
    }

    const old = $("#fin-stats");
    if (old) old.remove();

    const wrap = document.createElement("div");
    wrap.className = "fin-stats";
    wrap.id = "fin-stats";
    wrap.innerHTML = `
      <div class="fin-stat"><div class="k">发票总金额</div><div class="v">${money(data.total_amount)}</div>
        <div class="s">共 ${data.total_count} 张</div></div>
      <div class="fin-stat"><div class="k">本月开票</div><div class="v">${money(data.this_month_amount)}</div>
        <div class="s">${data.this_month_count} 张</div></div>
      <div class="fin-stat ${data.missing_seller ? "warn" : ""}"><div class="k">缺销售方</div>
        <div class="v">${data.missing_seller}</div><div class="s">需要补录</div></div>
      <div class="fin-stat"><div class="k">最近开票</div>
        <div class="v" style="font-size:18px">${data.recent && data.recent[0] ? esc(data.recent[0]["开票日期"] || "—") : "—"}</div>
        <div class="s">${data.recent && data.recent[0] ? esc((data.recent[0]["销售方名称"] || "未识别") + " " + money(data.recent[0]["价税合计"])) : "暂无记录"}</div></div>`;

    const hero = $("#home .hero");
    if (hero && hero.parentNode) hero.after(wrap);
    else $("#home") && $("#home").prepend(wrap);
  }

  /* ---------------- 待办（服务器版） ---------------- */
  async function loadTodos() {
    const box = $("#tasks");
    if (!box) return;
    let rows = [];
    try {
      const data = await api("/api/todos");
      rows = data.rows || [];
    } catch (e) {
      box.innerHTML = `<p class="empty-tasks">待办读取失败：${esc(e.message)}</p>`;
      return;
    }

    const done = rows.filter((t) => t.done).length;
    const countEl = $("#count");
    const labelEl = $("#progresslabel");
    const barEl = $("#progress");
    if (countEl) countEl.textContent = String(Math.max(0, rows.length - done)).padStart(2, "0");
    if (labelEl) labelEl.textContent = `今日已完成 ${done} / ${rows.length}`;
    if (barEl) barEl.style.width = (rows.length ? Math.round((done / rows.length) * 100) : 0) + "%";

    box.innerHTML = "";
    if (!rows.length) {
      box.innerHTML = '<p class="empty-tasks">今天还没有待办，加一条财务事项吧。</p>';
      return;
    }

    rows.forEach((t) => {
      const row = document.createElement("div");
      row.className = "todo-item" + (t.done ? " done" : "");
      row.innerHTML = `
        <input type="checkbox" ${t.done ? "checked" : ""} aria-label="完成标记">
        <span class="txt">${esc(t.text)}</span>
        <button class="del" type="button">删除</button>`;
      row.querySelector("input").addEventListener("change", async (e) => {
        try {
          await api(`/api/todos/${t.id}`, { method: "PATCH", body: JSON.stringify({ done: e.target.checked }) });
          loadTodos();
        } catch (ex) { notify(ex.message); }
      });
      row.querySelector(".del").addEventListener("click", async () => {
        try {
          await api(`/api/todos/${t.id}`, { method: "DELETE" });
          loadTodos();
        } catch (ex) { notify(ex.message); }
      });
      box.append(row);
    });
  }

  function bindTodoForm() {
    const form = $("#taskform");
    if (!form) return;
    form.onsubmit = async (e) => {
      e.preventDefault();
      const input = $("#newtask");
      const text = input.value.trim();
      if (!text) return;
      try {
        await api("/api/todos", { method: "POST", body: JSON.stringify({ text }) });
        input.value = "";
        loadTodos();
      } catch (ex) { notify(ex.message); }
    };
  }

  /* ---------------- 发票台账 ---------------- */
  let ledgerState = { q: "", missing: false, rows: [], offset:0 };

  function ledgerPage() {
    const sec = $("#projects");
    if (!sec) return;
    sec.innerHTML = `
      <div class="fin-head">
        <div>
          <h1>发票台账</h1>
          <p>按入账日期从新到旧排列；历史未填写日期排在末尾。可搜索号码、销售方、购买方</p>
        </div>
        <div class="fin-actions">
          <button type="button" id="fin-upload-pdf">📄 上传 PDF 识别</button>
          <button type="button" id="fin-add-invoice">＋ 新增发票</button>
          <button type="button" id="fin-export-invoice">导出台账 CSV</button>
          <button type="button" id="fin-bitable-sync">同步到多维表格</button>
          <button type="button" id="fin-report-push">推送汇总到飞书</button>
        </div>
        <input type="file" id="fin-pdf-input" accept=".pdf" multiple hidden>
      </div>
      <div class="fin-toolbar">
        <input type="search" id="fin-q" placeholder="搜索发票号码 / 销售方 / 购买方…">
        <button type="button" class="fin-chip" id="fin-missing" aria-pressed="false">只看缺销售方</button>
        <span class="fin-count" id="fin-count"></span>
        <button id="fin-prev" type="button">上一页</button><button id="fin-next" type="button">下一页</button>
      </div>
      <form id="invoice-filter-form" class="parity-panel" style="margin:12px 0">
        <details open><summary>筛选发票</summary><div style="display:flex;flex-wrap:wrap;gap:12px;margin:12px 0">
        <label>入账日期从<input type="date" name="booking_from"></label><label>至<input type="date" name="booking_to"></label>
        <label>开票日期从<input type="date" name="issued_from"></label><label>至<input type="date" name="issued_to"></label>
        <label>销售方<input name="seller" placeholder="销售方名称"></label><label>购买方<input name="buyer" placeholder="购买方名称"></label>
        <label>最低金额<input type="number" step="0.01" name="min_amount"></label><label>最高金额<input type="number" step="0.01" name="max_amount"></label>
        <label>原件<select name="archive"><option value="">全部</option><option value="yes">已保存原件</option><option value="no">未保存原件</option></select></label>
        <label>入账日期状态<select name="booking_status"><option value="">全部</option><option value="filled">已填写</option><option value="missing">未填写</option></select></label>
        </div><button type="submit">应用筛选</button> <button type="button" id="invoice-filter-reset">清空筛选</button><p id="invoice-filter-status" role="status" aria-live="polite">当前未设置筛选条件</p></details>
      </form>
      <div class="fin-tablewrap">
        <div class="fin-scroll">
          <table class="fin-table">
            <thead><tr>
              <th>入账日期</th><th>开票日期</th><th>发票号码</th><th>发票原件</th><th>销售方</th><th>销售方税号</th><th>购买方</th><th>购买方税号</th><th style="text-align:right">金额</th>${isAdmin()?'<th>管理操作</th>':''}
            </tr></thead>
            <tbody id="fin-rows"><tr><td colspan="5" class="fin-empty">加载中…</td></tr></tbody>
          </table>
        </div>
      </div>`;

    ledgerState.filters={};
    window.invoiceLedgerParams=()=>new URLSearchParams({q:ledgerState.q||'',missing:String(!!ledgerState.missing),...ledgerState.filters});
    $('#invoice-filter-form').onsubmit=e=>{
      e.preventDefault();const values=Object.fromEntries(new FormData(e.currentTarget));
      for(const prefix of ['booking','issued'])if(values[prefix+'_from']&&values[prefix+'_to']&&values[prefix+'_from']>values[prefix+'_to'])return notify('开始日期不能晚于结束日期');
      if(values.min_amount!==''&&values.max_amount!==''&&Number(values.min_amount)>Number(values.max_amount))return notify('最低金额不能大于最高金额');
      ledgerState.filters=Object.fromEntries(Object.entries(values).filter(([k,v])=>v!==''));ledgerState.offset=0;
      $('#invoice-filter-status').textContent=Object.keys(ledgerState.filters).length?'已应用筛选；数量、金额和导出均按当前条件计算':'当前未设置筛选条件';renderLedger();
    };
    $('#invoice-filter-reset').onclick=()=>{
      $('#invoice-filter-form').reset();ledgerState.filters={};ledgerState.q='';$('#fin-q').value='';ledgerState.missing=false;$('#fin-missing').setAttribute('aria-pressed','false');ledgerState.offset=0;$('#invoice-filter-status').textContent='当前未设置筛选条件';renderLedger();
    };
    const q = $("#fin-q");
    let timer = null;
    q.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(() => { ledgerState.q = q.value.trim(); ledgerState.offset=0; renderLedger(); }, 300);
    });
    $("#fin-missing").addEventListener("click", (e) => {
      ledgerState.missing = !ledgerState.missing;
      ledgerState.offset=0;
      e.currentTarget.setAttribute("aria-pressed", String(ledgerState.missing));
      renderLedger();
    });
    $("#fin-add-invoice").addEventListener("click", openInvoiceDialog);
    $('#fin-prev').onclick=()=>{ledgerState.offset=Math.max(0,ledgerState.offset-100);renderLedger();};
    $('#fin-next').onclick=()=>{ledgerState.offset+=100;renderLedger();};

    // ---- PDF 批量识别 ----
    const pdfInput = $("#fin-pdf-input");
    const pdfBtn = $("#fin-upload-pdf");
    if (pdfBtn && pdfInput) {
      pdfBtn.addEventListener("click", () => pdfInput.click());
      pdfInput.addEventListener("change", async () => {
        const files = [...pdfInput.files];
        if (!files.length) return;
        pdfBtn.disabled = true;
        pdfBtn.textContent = "识别中…";
        notify(`正在识别 ${files.length} 个 PDF，请稍候…`);
        try {
          const fd = new FormData();
          files.forEach((f) => fd.append("files", f));
          const res = await fetch("/api/invoices/extract", {
            method: "POST",
            headers: token ? { Authorization: "Bearer " + token } : {},
            body: fd,
          });
          const data = await res.json();
          if (res.status === 401) { logout(); return; }
          if (!res.ok) throw new Error(data.detail || ("请求失败 " + res.status));
          openImportDialog(data);
        } catch (ex) {
          notify("识别失败：" + ex.message);
        } finally {
          pdfBtn.disabled = false;
          pdfBtn.textContent = "📄 上传 PDF 识别";
          pdfInput.value = "";
        }
      });
    }

    $("#fin-export-invoice").addEventListener("click", () => {
      const rows = ledgerState.rows || [];
      if (!rows.length) { notify("当前没有可导出的发票"); return; }
      const head = "开票日期,发票号码,销售方,购买方,金额,发票类型\n";
      const body = rows
        .map((r) => [
          r["开票日期"] || "",
          `"${(r["发票号码"] || "").replace(/"/g, '""')}"`,
          `"${(r["销售方名称"] || "").replace(/"/g, '""')}"`,
          `"${(r["购买方名称"] || "").replace(/"/g, '""')}"`,
          r["价税合计"] || 0,
          `"${(r["发票类型"] || "").replace(/"/g, '""')}"`,
        ].join(","))
        .join("\n");
      downloadCsv(head + body, "发票台账导出.csv");
      notify(`已导出 ${rows.length} 条`);
    });

    $("#fin-bitable-sync").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "同步中…";
      try {
        const r = await api("/api/bitable/sync", { method: "POST" });
        notify(`多维表格：新增 ${r.created} 条，跳过 ${r.skipped} 条`);
        if (r.errors && r.errors.length) notify(r.errors[0]);
      } catch (ex) { notify("同步失败：" + ex.message); }
      finally { btn.disabled = false; btn.textContent = "同步到多维表格"; }
    });
    $("#fin-report-push").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "推送中…";
      try {
        const r = await api("/api/push/report", { method: "POST" });
        notify(r.ok ? "已推送到飞书" : ("推送失败：" + r.msg));
      } catch (ex) { notify("推送失败：" + ex.message); }
      finally { btn.disabled = false; btn.textContent = "推送汇总到飞书"; }
    });
  }

  async function renderLedger() {
    const tbody = $("#fin-rows");
    const countEl = $("#fin-count");
    if (!tbody) return;
    tbody.innerHTML = '<tr><td colspan="5" class="fin-empty">加载中…</td></tr>';
    const params = window.invoiceLedgerParams();
    params.set("limit","100");params.set("offset",String(ledgerState.offset));
    if (ledgerState.q) params.set("q", ledgerState.q);
    if (ledgerState.missing) params.set("missing", "true");

    try {
      const data = await api("/api/invoices/page?" + params.toString());
      ledgerState.rows = data.rows || [];
      if (countEl) countEl.textContent = `共 ${data.count} 条 · ${money(data.total)} · 第 ${Math.floor(ledgerState.offset/100)+1} 页`;
      $('#fin-prev').disabled=ledgerState.offset===0;
      $('#fin-next').disabled=ledgerState.offset+data.rows.length>=data.count;
      if (!data.rows.length) {
        tbody.innerHTML = '<tr><td colspan="5" class="fin-empty">没有匹配的发票</td></tr>';
        return;
      }
      tbody.innerHTML = data.rows.map((r) => `
        <tr>
          <td>${esc(r["入账日期"] || "未填写")}</td><td>${esc(r["开票日期"] || "—")}</td>
          <td>${esc(r["发票号码"] || "—")}</td>
          <td>${r['原件路径']?`<button class="fin-btn" data-archive="${esc(r['原件路径'])}">下载原 PDF</button>`:'<span class="miss">未保存原件</span>'}</td>
          <td class="${r["销售方名称"] ? "" : "miss"}">${esc(r["销售方名称"] || "（缺失）")}</td>
          <td>${esc(r['销售方纳税人识别号'] || '—')}</td>
          <td>${esc(r["购买方名称"] || "—")}</td>
          <td>${esc(r['购买方纳税人识别号'] || '—')}</td>
          <td class="num">${money(r["价税合计"])}</td>
          ${isAdmin()?`<td><button data-edit-invoice="${r.id}">编辑</button> <button data-delete-invoice="${r.id}">删除</button></td>`:''}
        </tr>`).join("");
      tbody.querySelectorAll('[data-archive]').forEach(b=>b.onclick=()=>window.financeParity.downloadOriginal(b.dataset.archive));
      tbody.querySelectorAll('[data-edit-invoice]').forEach(b=>b.onclick=()=>openInvoiceEdit(data.rows.find(r=>String(r.id)===b.dataset.editInvoice)));
      tbody.querySelectorAll('[data-delete-invoice]').forEach(b=>b.onclick=async()=>{
        const row=data.rows.find(r=>String(r.id)===b.dataset.deleteInvoice);
        if(!confirm(`将发票 ${row['发票号码']} 移入回收站？原 PDF 保留，回单匹配将解除。`))return;
        b.disabled=true;
        try{await api('/api/invoices/'+row.id,{method:'DELETE',body:JSON.stringify({confirm:'DELETE'})});notify('发票已删除');await renderLedger();loadOverview();loadCharts();}
        catch(ex){notify(ex.message);b.disabled=false;}
      });
    } catch (e) {
      tbody.innerHTML = `<tr><td colspan="5" class="fin-empty">读取失败：${esc(e.message)}</td></tr>`;
    }
  }

  /* ---------------- PDF 识别结果确认弹窗 ---------------- */
  function openImportDialog(data) {
    if (window.financeParity) return window.financeParity.review(data, "invoice");
    const results = (data && data.results) || [];
    const okCount = (data && data.ok_count) || 0;

    const old = $("#fin-import-dialog");
    if (old) old.remove();

    const dlg = document.createElement("dialog");
    dlg.id = "fin-import-dialog";
    dlg.style.cssText = "max-width:min(1000px,94vw);width:100%;padding:22px;border-radius:20px;border:1px solid var(--line);background:var(--panel);color:var(--ink)";
    dlg.innerHTML = `
      <h2 style="margin:0 0 6px">识别结果</h2>
      <p style="margin:0 0 14px;font-size:13px;opacity:.8">
        共 ${results.length} 个文件，成功识别 <b>${okCount}</b> 个${results.length - okCount ? `，失败 <b>${results.length - okCount}</b> 个` : ""}
        —— 勾选后点「确认入库」，相同发票号码会自动更新
      </p>
      <div style="max-height:52vh;overflow:auto;border:1px solid var(--line);border-radius:14px">
        <table class="fin-table" style="width:100%">
          <thead><tr>
            <th style="width:36px"></th><th>文件</th><th>发票号码</th><th>日期</th><th>销售方</th>
            <th style="text-align:right">金额</th><th>问题</th>
          </tr></thead>
          <tbody>
            ${results
              .map((r, i) => {
                if (r.error) {
                  return `<tr><td></td><td>${esc(r.file)}</td>
                    <td colspan="5" class="miss">❌ ${esc(r.error)}</td></tr>`;
                }
                const rec = r.record || {};
                const problems = (r.problems || []).join("；");
                return `<tr>
                  <td><input type="checkbox" data-idx="${i}" ${rec["发票号码"] ? "checked" : ""} ${rec["发票号码"] ? "" : "disabled"}></td>
                  <td>${esc(r.file)}</td>
                  <td>${esc(rec["发票号码"] || "—")}</td>
                  <td>${esc(rec["开票日期"] || "—")}</td>
                  <td class="${rec["销售方名称"] ? "" : "miss"}">${esc(rec["销售方名称"] || "（缺）")}</td>
                  <td class="num">${money(rec["价税合计"])}</td>
                  <td class="${problems ? "miss" : ""}">${esc(problems || "正常")}</td>
                </tr>`;
              })
              .join("")}
          </tbody>
        </table>
      </div>
      <div class="dialogactions" style="display:flex;gap:10px;justify-content:flex-end;margin-top:16px">
        <button type="button" id="import-cancel">取消</button>
        <button type="button" class="primary" id="import-confirm">确认入库</button>
      </div>`;
    document.body.append(dlg);
    // 关键：dialog 元素默认是隐藏的，必须 showModal() 才能显示
    dlg.showModal();

    $("#import-cancel").addEventListener("click", () => dlg.close());

    $("#import-confirm").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const picked = [...dlg.querySelectorAll('input[type="checkbox"][data-idx]:checked')]
        .map((cb) => results[Number(cb.dataset.idx)].record)
        .filter(Boolean);
      if (!picked.length) { notify("没有勾选任何记录"); return; }

      btn.disabled = true;
      btn.textContent = "入库中…";
      try {
        const r2 = await api("/api/invoices/batch", {
          method: "POST",
          body: JSON.stringify({ records: picked }),
        });
        notify(`已入库 ${r2.upserted} 条${r2.skipped ? `，跳过 ${r2.skipped} 条` : ""}`);
        dlg.close();
        renderLedger();
        loadOverview();
      } catch (ex) {
        notify("入库失败：" + ex.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "确认入库";
      }
    });
  }

  /* ---------------- 新增发票弹窗 ---------------- */
  function buildInvoiceDialog() {
    if ($("#fin-inv-dialog")) return $("#fin-inv-dialog");
    const dlg = document.createElement("dialog");
    dlg.id = "fin-inv-dialog";
    dlg.innerHTML = `
      <form id="fin-inv-form" method="dialog" style="display:grid;gap:12px">
        <h2 style="margin:0 0 6px">新增发票</h2>
        <label>发票号码 *<input id="inv-number" required maxlength="40" placeholder="例如 25117000000123456789"></label>
        <label>入账日期<input id="inv-booking" type="date" required value="${new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai'}).format(new Date())}"></label><label>开票日期<input id="inv-date" type="date"></label>
        <label>销售方名称<input id="inv-seller" maxlength="80" placeholder="例如 滴滴出行科技有限公司"></label>
        <label>购买方名称<input id="inv-buyer" maxlength="80" value=""></label>
        <label>购买方纳税人识别号<input id="inv-buyer-tax" maxlength="20"></label>
        <label>销售方纳税人识别号<input id="inv-seller-tax" maxlength="20"></label>
        <label>价税合计（元）<input id="inv-amount" type="number" step="0.01" min="0" placeholder="例如 123.45"></label>
        <label>发票类型
          <select id="inv-type" style="width:100%;padding:10px;border-radius:10px;background:#ffffff12;border:1px solid #e8cf9b44;color:#fff5e8">
            <option>增值税电子普通发票</option>
            <option>增值税专用发票</option>
            <option>火车票</option>
            <option>出租车票</option>
            <option>航空运输电子客票行程单</option>
          </select>
        </label>
        <p class="fin-login-err" id="inv-err" style="margin:0"></p>
        <div class="dialogactions">
          <button type="button" id="inv-cancel">取消</button>
          <button type="submit" class="primary" id="inv-save">保存</button>
        </div>
      </form>`;
    document.body.append(dlg);

    $("#inv-cancel").addEventListener("click", () => dlg.close());
    dlg.addEventListener("click", (e) => {
      if (e.target === dlg) dlg.close();
    });

    $("#fin-inv-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = $("#inv-save");
      const err = $("#inv-err");
      err.textContent = "";
      const payload = {
        "发票号码": $("#inv-number").value.trim(),
        "入账日期": $("#inv-booking").value || null,
        "购买方纳税人识别号": $("#inv-buyer-tax").value.trim() || null,
        "销售方纳税人识别号": $("#inv-seller-tax").value.trim() || null,
        "开票日期": $("#inv-date").value || null,
        "销售方名称": $("#inv-seller").value.trim() || null,
        "购买方名称": $("#inv-buyer").value.trim() || null,
        "价税合计": $("#inv-amount").value ? Number($("#inv-amount").value) : null,
        "发票类型": $("#inv-type").value,
      };
      if (!payload["发票号码"]) {
        err.textContent = "发票号码必填";
        return;
      }
      btn.disabled = true;
      btn.textContent = "保存中…";
      try {
        await api(dlg.dataset.editId?'/api/invoices/'+dlg.dataset.editId:'/api/invoices', { method: dlg.dataset.editId?'PATCH':'POST', body: JSON.stringify(payload) });
        dlg.close();
        notify(`已${dlg.dataset.editId?'修改':'新增'}发票 ${payload["发票号码"]}`);
        renderLedger();
        loadOverview();
      } catch (ex) {
        err.textContent = ex.message;
      } finally {
        btn.disabled = false;
        btn.textContent = "保存";
      }
    });
    return dlg;
  }

  function openInvoiceDialog() {
    const dlg = buildInvoiceDialog();
    delete dlg.dataset.editId;
    $('#inv-booking').required=true;
    dlg.querySelector('h2').textContent='新增发票';
    $("#fin-inv-form").reset();
    $("#inv-buyer").value = "";
    $("#inv-date").value = new Date().toISOString().slice(0, 10);
    $("#inv-err").textContent = "";
    dlg.showModal();
    setTimeout(() => $("#inv-number").focus(), 50);
  }

  function openInvoiceEdit(row){
    if(!isAdmin())return;
    const dlg=buildInvoiceDialog();$('#fin-inv-form').reset();dlg.dataset.editId=row.id;
    dlg.querySelector('h2').textContent='编辑发票';
    const mapping={'inv-number':'发票号码','inv-booking':'入账日期','inv-date':'开票日期','inv-seller':'销售方名称','inv-buyer':'购买方名称','inv-buyer-tax':'购买方纳税人识别号','inv-seller-tax':'销售方纳税人识别号','inv-amount':'价税合计','inv-type':'发票类型'};
    for(const [id,key] of Object.entries(mapping)){
      const input=$('#'+id),value=row[key]??'';
      if(input.tagName==='SELECT'&&![...input.options].some(o=>o.value===value))input.add(new Option(value,value));
      input.value=value;
    }
    $('#inv-booking').required=false;
    $('#inv-err').textContent='修改发票号码、开票日期或金额后，相关回单需要重新对账。';
    dlg.showModal();
  }

  /* ---------------- AI 财务助手 ---------------- */
  function assistantPage() {
    const sec = $("#ideas");
    if (!sec) return;
    sec.innerHTML = `
      <div class="fin-head">
        <div>
          <h1>AI 财务助手</h1>
          <p>用自然语言查台账、算报销余额、做汇总（与飞书机器人共享同一段对话）</p>
        </div>
      </div>
      <div class="fin-chat">
        <div class="fin-chatlog" id="fin-chatlog"></div>
        <div class="fin-chatbar">
          <textarea id="fin-msg" placeholder="例如：库里一共有多少张发票？ / 我报销上限 5000，滴滴还能报多少？"></textarea>
          <button type="button" id="fin-send">发送</button>
        </div>
        <div class="fin-quick">
          <button type="button" data-q="库里一共有多少张发票？">发票总览</button>
          <button type="button" data-q="按销售方汇总一下金额">按公司汇总</button>
          <button type="button" data-q="我报销上限 5000，滴滴还能报多少？">报销核算</button>
          <button type="button" data-q="你现在用的是哪个大模型？">用什么模型</button>
        </div>
      </div>`;

    $("#fin-send").addEventListener("click", sendChat);
    $("#fin-msg").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); sendChat(); }
    });
    $$(".fin-quick button").forEach((b) => {
      b.addEventListener("click", () => {
        $("#fin-msg").value = b.dataset.q;
        sendChat();
      });
    });
    loadChatHistory();
  }

  function appendMsg(role, text, tools, channel, meta) {
    const log = $("#fin-chatlog");
    if (!log) return;
    const div = document.createElement("div");
    div.className = "fin-msg " + (role === "user" ? "user" : "bot");
    const toolHtml = tools && tools.length
      ? `<details class="tool-details"><summary>本次调用 ${tools.length} 个工具</summary>${tools.map(t => `<h4>${esc(t.name)}</h4><pre>${esc(JSON.stringify(t.args, null, 2))}</pre><pre>${esc(t.result || '')}</pre>`).join('')}</details>` : "";
    div.innerHTML = `<div class="who">${role === "user" ? "我" : "AI 助手"}</div>
      <div class="bubble">${esc(text)}</div>${toolHtml}`;
    log.append(div);
    if(meta) {
      const detail = document.createElement('details'); detail.className='tool-details answer-detail';
      const rows=meta.rows || [];
      detail.innerHTML=`<summary>查询依据：${esc(meta.queried_at || '')} · ${meta.total_count || 0} 条 · ${money(meta.total_amount)}</summary><p>${esc(Object.entries(meta.filters || {}).map(([k,v])=>k+'：'+v).join('；'))}</p><p>明细展示 ${rows.length} 条</p><div class="fin-scroll"><table class="fin-table"><thead><tr><th>发票号码</th><th>开票日期</th><th>销售方</th><th>金额</th></tr></thead><tbody>${rows.map(r=>`<tr><td>${esc(r['发票号码'])}</td><td>${esc(r['开票日期'])}</td><td>${esc(r['销售方名称'])}</td><td>${money(r['价税合计'])}</td></tr>`).join('')}</tbody></table></div>`;
      div.append(detail);
    }
    if (channel === 'feishu') div.querySelector('.who').append(' · 来自飞书');
    if (role !== 'user' && text) {
      const pushButton = document.createElement('button');
      pushButton.className = 'fin-btn chat-push';
      pushButton.textContent = '发送这条回答到飞书';
      pushButton.addEventListener('click', async () => {
        if (!confirm('确认把这条回答发送到你绑定的飞书账号？')) return;
        pushButton.disabled = true;
        try {
          const result = await api('/api/chat/push', {method:'POST', body:JSON.stringify({text})});
          notify(result.ok ? '已发送到飞书' : result.msg);
        } catch(e) { notify(e.message); }
        finally { pushButton.disabled = false; }
      });
      div.append(pushButton);
    }
    log.scrollTop = log.scrollHeight;
  }

  async function loadChatHistory() {
    try {
      const data = await api("/api/chat/history?limit=60");
      const log = $("#fin-chatlog");
      if (!log) return;
      log.innerHTML = "";
      if (!data.rows.length) {
        appendMsg("assistant", "你好，我是财务助手。可以问我：库里有几张发票、某家公司花了多少、报销额度还剩多少。");
        return;
      }
      data.rows.forEach((m) => appendMsg(m.role === "user" ? "user" : "assistant", m.content, null, m.channel));
    } catch (e) {
      notify('读取对话历史失败：' + e.message);
    }
  }

  async function sendChat() {
    const input = $("#fin-msg");
    const btn = $("#fin-send");
    const text = (input.value || "").trim();
    if (!text) return;
    input.value = "";
    appendMsg("user", text);
    btn.disabled = true;
    btn.textContent = "思考中…";
    try {
      const r = await api("/api/chat", { method: "POST", body: JSON.stringify({ message: text }) });
      appendMsg("assistant", r.answer, r.tools, null, r.meta);
      if (r.error) notify("模型提示：" + r.error);
    } catch (e) {
      appendMsg("assistant", "出错了：" + e.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "发送";
    }
  }

  /* ---------------- 快捷入口 & 顶部工具 ---------------- */
  function bindShortcuts() {
    const quick = document.querySelector(".shortcuts");
    if (!quick) return;
    quick.innerHTML = `
      <button class="shortcut stagger" data-fin-go="projects"><span class="symbol">▤</span>发票台账</button>
      <button class="shortcut stagger" data-fin-go="ideas"><span class="symbol">✦</span>AI 助手</button>
      <button class="shortcut stagger" id="fin-sync-quick"><span class="symbol">⇅</span>同步多维表格</button>
      <button class="shortcut stagger" data-fin-go="home"><span class="symbol">▥</span>财务总览</button>`;

    $$("[data-fin-go]").forEach((b) => {
      b.addEventListener("click", () => {
        const page = b.dataset.finGo;
        const tab = document.querySelector(`[data-page="${page}"]`);
        if (tab) tab.click();
      });
    });

    const syncBtn = $("#fin-sync-quick");
    if (syncBtn) {
      syncBtn.addEventListener("click", async () => {
        notify("正在同步多维表格…");
        try {
          const r = await api("/api/bitable/sync", { method: "POST" });
          notify(`同步完成：新增 ${r.created} 条，跳过 ${r.skipped} 条`);
        } catch (e) { notify("同步失败：" + e.message); }
      });
    }
  }

  let stopVipBadge=()=>{};
  function trackVip(button) {
    const initial=Array.from(me.username.trim())[0]?.toUpperCase() || 'V';
    let timer,version=0;
    async function refresh(){
      const id=++version;
      clearTimeout(timer);
      try {
        const state=await api('/api/vip');
        if(id!==version||!button.isConnected)return;
        button.classList.toggle('vip-active',state.active);
        button.dataset.initial=initial;
        button.title=state.active?'VIP 会员 · 点击查看权益':'会员中心';
        button.setAttribute('aria-label',state.active?'VIP 会员中心':'会员中心');
        const remaining=Date.parse(state.expires)-Date.now();
        timer=setTimeout(refresh,state.active&&remaining>0?Math.min(remaining+500,300000):300000);
      }catch{
        if(id!==version||!button.isConnected)return;
        button.classList.remove('vip-active');
        button.title='会员中心';
        button.setAttribute('aria-label','会员中心');
        timer=setTimeout(refresh,60000);
      }
    }
    window.addEventListener('focus',refresh);
    window.addEventListener('vip-updated',refresh);
    stopVipBadge=()=>{
      version++;
      clearTimeout(timer);
      window.removeEventListener('focus',refresh);
      window.removeEventListener('vip-updated',refresh);
    };
    refresh();
  }

  function addUserBadge() {
    const tools = document.querySelector("header .tools");
    if (!tools || $("#fin-user-badge")) return;
    const span = document.createElement("span");
    span.id = "fin-user-badge";
    span.style.cssText = "font-size:12px;align-self:center;color:#e8cf9b;letter-spacing:1px;cursor:pointer";
    span.title = "点击退出登录";
    span.textContent = me ? me.username : "";
    span.addEventListener("click", () => {
      if (confirm("确定退出登录？")) logout();
    });
    tools.prepend(span);
    const vipButton=document.createElement('button');
    vipButton.id='fin-vip-center';
    vipButton.textContent='会员中心';
    vipButton.style.cssText='width:auto;padding:0 10px;white-space:nowrap;font-size:13px';
    vipButton.onclick=()=>window.openVip(api,me,esc,money);
    tools.prepend(vipButton);
    trackVip(vipButton);
    const links=document.createElement('span');
    links.id='shop-links';
    links.style.cssText='display:flex;gap:12px;align-items:center;font-size:14px;white-space:nowrap';
    function openShop(path) {
      let section=$('#shop');
      if(!section){
        section=document.createElement('section');
        section.id='shop';
        section.className='subpage hidden';
        section.setAttribute('aria-label','商城');
        $('#projects').after(section);
      }
      shopApp?.unmount();
      const host=document.createElement('div');
      section.replaceChildren(host);
      shopApp=window.mountShop(host,api,isAdmin(),!!path);
      window.go('shop');
    }
    for(const [name,path] of [['商城首页',''],['商城管理','admin']]){
      if(path&&!isAdmin())continue;
      const button=document.createElement('button');
      button.type='button';
      button.textContent=name;
      button.onclick=()=>openShop(path);
      links.append(button);
    }
    tools.prepend(links);
  }

  /* ---------------- 流水导入 / 查询 ---------------- */
  const flowState = { rows: [], pending: [], mapping: {} };

  function parseCsv(text) {
    const lines = String(text).replace(/\r/g, "").split("\n").filter((l) => l.trim());
    if (!lines.length) return { headers: [], rows: [] };
    const delim = (lines[0].match(/\t/) ? "\t" : lines[0].match(/;/) ? ";" : ",");
    const split = (l) => l.split(delim).map((c) => c.trim().replace(/^"|"$/g, ""));
    const headers = split(lines[0]);
    const rows = lines.slice(1).map(split);
    return { headers, rows };
  }

  function flowPage() {
    const sec = $("#flow");
    if (!sec) return;
    sec.innerHTML = `
      <div class="fin-head">
        <div>
          <h1>流水</h1>
          <p>导入银行 / 支付账单（CSV），AI 自动分类，按类目汇总</p>
        </div>
        <div class="fin-actions">
          <button type="button" id="flow-export">导出流水 CSV</button>
        </div>
      </div>

      <div class="fin-stats" id="flow-stats"></div>

      <div class="fin-toolbar">
        <input type="file" id="flow-file" accept=".csv,.txt" style="max-width:280px;color:inherit">
        <button type="button" class="fin-chip" id="flow-classify">AI 分类</button>
        <button type="button" class="fin-chip" id="flow-import">确认导入</button>
        <span class="fin-count" id="flow-count"></span>
      </div>

      <div class="fin-tablewrap" style="margin-bottom:18px">
        <div class="fin-scroll" style="max-height:32vh">
          <table class="fin-table">
            <thead><tr><th>分类</th><th style="text-align:right">笔数</th><th style="text-align:right">金额</th></tr></thead>
            <tbody id="flow-summary"><tr><td colspan="3" class="fin-empty">加载中…</td></tr></tbody>
          </table>
        </div>
      </div>

      <div class="fin-tablewrap">
        <div class="fin-scroll">
          <table class="fin-table">
            <thead><tr><th>交易备注</th><th>AI 分类</th><th style="text-align:right">金额</th></tr></thead>
            <tbody id="flow-rows"><tr><td colspan="3" class="fin-empty">加载中…</td></tr></tbody>
          </table>
        </div>
      </div>`;

    $("#flow-file").addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      const text = await file.text();
      const { headers, rows } = parseCsv(text);
      if (!rows.length) { notify("文件是空的或格式不对"); return; }

      // 猜列：找含"备注/摘要/说明"和"金额"的列
      let noteIdx = headers.findIndex((h) => /备注|摘要|说明|用途|商户/.test(h));
      let amtIdx = headers.findIndex((h) => /金额|支出|收入|发生额/.test(h));
      if (noteIdx < 0) noteIdx = 0;
      if (amtIdx < 0) amtIdx = Math.min(1, headers.length - 1);

      flowState.pending = rows
        .map((r) => ({ "交易备注": r[noteIdx] || "", "金额": parseFloat(String(r[amtIdx] || "").replace(/[^\d.-]/g, "")) }))
        .filter((r) => r["交易备注"] && Number.isFinite(r["金额"]));
      flowState.mapping = {};
      notify(`已读取 ${flowState.pending.length} 条，点「AI 分类」或直接「确认导入」`);
    });

    $("#flow-classify").addEventListener("click", async (e) => {
      if (!flowState.pending.length) { notify("请先选择 CSV 文件"); return; }
      const btn = e.currentTarget;
      btn.disabled = true; btn.textContent = "分类中…";
      try {
        const remarks = [...new Set(flowState.pending.map((r) => r["交易备注"]))].slice(0, 80);
        const r = await api("/api/transactions/classify", { method: "POST", body: JSON.stringify({ remarks }) });
        flowState.mapping = r.mapping || {};
        notify(`AI 分类完成，共 ${Object.keys(flowState.mapping).length} 个备注`);
      } catch (ex) {
        notify("分类失败：" + ex.message);
      } finally {
        btn.disabled = false; btn.textContent = "AI 分类";
      }
    });

    $("#flow-import").addEventListener("click", async (e) => {
      if (!flowState.pending.length) { notify("请先选择 CSV 文件"); return; }
      const btn = e.currentTarget;
      btn.disabled = true; btn.textContent = "导入中…";
      try {
        const records = flowState.pending.map((r) => ({
          "交易备注": r["交易备注"],
          "金额": r["金额"],
          "AI分类": flowState.mapping[r["交易备注"]] || null,
        }));
        const r = await api("/api/transactions/import", { method: "POST", body: JSON.stringify({ records }) });
        notify(`已导入 ${r.inserted} 条流水`);
        flowState.pending = [];
        $("#flow-file").value = "";
        loadFlow();
      } catch (ex) {
        notify("导入失败：" + ex.message);
      } finally {
        btn.disabled = false; btn.textContent = "确认导入";
      }
    });

    $("#flow-export").addEventListener("click", () => {
      if (!flowState.rows.length) { notify("还没有流水数据"); return; }
      const head = "交易备注,AI分类,金额\n";
      const body = flowState.rows
        .map((r) => `"${(r["交易备注"] || "").replace(/"/g, '""')}",${r["AI分类"] || ""},${r["金额"]}`)
        .join("\n");
      downloadCsv(head + body, "流水导出.csv");
    });

    loadFlow();
  }

  function downloadCsv(content, filename) {
    const blob = new Blob(["\ufeff" + content], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    document.body.append(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 200);
  }

  async function loadFlow() {
    const statsBox = $("#flow-stats");
    const summaryBody = $("#flow-summary");
    const rowsBody = $("#flow-rows");
    const countEl = $("#flow-count");
    if (!rowsBody) return;

    let data;
    try {
      data = await api("/api/transactions?limit=500");
    } catch (e) {
      rowsBody.innerHTML = `<tr><td colspan="3" class="fin-empty">读取失败：${esc(e.message)}</td></tr>`;
      return;
    }
    flowState.rows = data.rows || [];
    const s = data.summary || { rows: [], total_count: 0, total_amount: 0 };

    if (statsBox) {
      statsBox.innerHTML = `
        <div class="fin-stat"><div class="k">流水总笔数</div><div class="v">${s.total_count}</div><div class="s">条</div></div>
        <div class="fin-stat"><div class="k">流水总金额</div><div class="v">${money(s.total_amount)}</div><div class="s">累计</div></div>
        <div class="fin-stat"><div class="k">分类数</div><div class="v">${(s.rows || []).length}</div><div class="s">个类目</div></div>
        <div class="fin-stat"><div class="k">待导入</div><div class="v">${flowState.pending.length}</div><div class="s">条（本次）</div></div>`;
    }

    if (summaryBody) {
      if (!(s.rows || []).length) {
        summaryBody.innerHTML = '<tr><td colspan="3" class="fin-empty">还没有流水</td></tr>';
      } else {
        summaryBody.innerHTML = s.rows
          .map((r) => `<tr><td>${esc(r.name)}</td><td class="num">${r.count}</td><td class="num">${money(r.amount)}</td></tr>`)
          .join("");
      }
    }

    if (countEl) countEl.textContent = `共 ${flowState.rows.length} 条`;
    if (!flowState.rows.length) {
      rowsBody.innerHTML = '<tr><td colspan="3" class="fin-empty">还没有流水数据，请先导入 CSV</td></tr>';
    } else {
      rowsBody.innerHTML = flowState.rows
        .slice(0, 300)
        .map(
          (r) => `<tr>
            <td>${esc(r["交易备注"])}</td>
            <td>${esc(r["AI分类"] || "未分类")}</td>
            <td class="num">${money(r["金额"])}</td>
          </tr>`
        )
        .join("");
    }
  }

  /* ---------------- 图表（销售方 + 按月） ---------------- */
  async function loadCharts() {
    const host = $("#home");
    if (!host) return;
    let sup = { rows: [] };
    let mon = { rows: [] };
    try {
      [sup, mon] = await Promise.all([api("/api/suppliers"), api("/api/charts/monthly")]);
    } catch (e) {
      return;
    }

    const old = $("#fin-charts");
    if (old) old.remove();

    const supRows = (sup.rows || []).slice(0, 8);
    const maxSup = Math.max(1, ...supRows.map((r) => r.amount));
    const supHtml = supRows.length
      ? supRows
          .map(
            (r) => `<div class="bar-row">
              <div class="bar-label" title="${esc(r.name)}">${esc(r.name)}</div>
              <div class="bar-track"><div class="bar-fill" style="width:${Math.round((r.amount / maxSup) * 100)}%"></div></div>
              <div class="bar-val">${money(r.amount)}</div>
            </div>`
          )
          .join("")
      : '<div class="fin-empty">暂无数据</div>';

    const monRows = (mon.rows || []).slice(-8);
    const maxMon = Math.max(1, ...monRows.map((r) => r.amount));
    const monHtml = monRows.length
      ? monRows
          .map(
            (r) => `<div class="bar-row">
              <div class="bar-label">${esc(r.month)}</div>
              <div class="bar-track"><div class="bar-fill" style="width:${Math.round((r.amount / maxMon) * 100)}%"></div></div>
              <div class="bar-val">${money(r.amount)}</div>
            </div>`
          )
          .join("")
      : '<div class="fin-empty">暂无数据</div>';

    const box = document.createElement("div");
    box.className = "fin-charts";
    box.id = "fin-charts";
    box.innerHTML = `
      <div class="fin-chart"><h3>销售方金额 Top 8</h3>${supHtml}</div>
      <div class="fin-chart"><h3>按月开票金额</h3>${monHtml}</div>`;

    const stats = $("#fin-stats");
    if (stats && stats.parentNode) stats.after(box);
    else host.prepend(box);
  }

  /* ---------------- 用户与权限 ---------------- */
  function isAdmin() {
    return me && me.role === "管理员";
  }

  async function usersPage() {
    const sec = $("#users");
    if (!sec || !isAdmin()) return;

    sec.innerHTML = `
      <div class="fin-head">
        <div>
          <h1>用户与权限</h1>
          <p>建号、改角色、重置密码、绑定飞书（仅管理员可见）</p>
        </div>
      </div>
      <form class="fin-userform" id="fin-newuser">
        <label>用户名<input id="nu-name" required maxlength="30" placeholder="例如 zhangsan"></label>
        <label>初始密码<input id="nu-pwd" type="password" required minlength="6" placeholder="至少 6 位"></label>
        <label>角色<select id="nu-role">
          <option value="查看者">查看者（只读看板）</option>
          <option value="财务专员">财务专员（业务全流程）</option>
          <option value="管理员">管理员（含用户管理）</option>
        </select></label>
        <button type="submit">创建账号</button>
        <button type="button" id="nu-refresh">刷新</button>
      </form>
      <div class="fin-tablewrap">
        <div class="fin-scroll" style="max-height:60vh">
          <table class="fin-table">
            <thead><tr><th>用户名</th><th>会员状态</th><th>到期时间（北京）</th><th>角色</th><th>绑定邮箱</th><th>飞书绑定</th><th>操作</th></tr></thead>
            <tbody id="fin-userrows"><tr><td colspan="7" class="fin-empty">加载中…</td></tr></tbody>
          </table>
        </div>
      </div>`;

    $("#nu-refresh").addEventListener("click", () => loadUsers());
    $("#fin-newuser").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const r = await api("/api/users", {
          method: "POST",
          body: JSON.stringify({
            username: $("#nu-name").value.trim(),
            password: $("#nu-pwd").value,
            role: $("#nu-role").value,
          }),
        });
        notify(r.msg || "已创建");
        $("#fin-newuser").reset();
        loadUsers();
      } catch (ex) {
        notify("创建失败：" + ex.message);
      }
    });

    loadUsers();
  }

  async function loadUsers() {
    const tbody = $("#fin-userrows");
    if (!tbody) return;
    let data;
    try {
      data = await api("/api/users");
    } catch (e) {
      tbody.innerHTML = `<tr><td colspan="7" class="fin-empty">读取失败：${esc(e.message)}</td></tr>`;
      return;
    }

    tbody.innerHTML = (data.rows || [])
      .map(
        (u) => `<tr>
          <td>${esc(u.username)}${u.username === (me && me.username) ? "（我）" : ""}</td>
          <td>${u.vip_active?'<strong style="background:#ffe6a8;color:#51330a;border-radius:6px;padding:3px 8px">VIP</strong>':u.vip_expires?'VIP 已到期':'非 VIP'}</td>
          <td>${u.vip_expires?new Date(u.vip_expires).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}):'—'}</td>
          <td>${esc(u.role)}</td>
          <td>${esc(u.email || '未绑定')}</td>
          <td class="${u.feishu ? "" : "miss"}">${u.feishu ? esc(u.feishu.slice(0, 14)) + "…" : "未绑定"}</td>
          <td><div class="fin-user-actions">
            <button type="button" data-act="role" data-user="${esc(u.username)}" data-role="${esc(u.role)}">改角色</button>
            <button type="button" data-act="pwd" data-user="${esc(u.username)}">重置密码</button>
            <button type="button" data-act="feishu" data-user="${esc(u.username)}">绑定飞书</button>
            <button type="button" class="danger" data-act="del" data-user="${esc(u.username)}">删除</button>
          </div></td>
        </tr>`
      )
      .join("");

    tbody.querySelectorAll("button[data-act]").forEach((btn) => {
      btn.addEventListener("click", () => handleUserAction(btn.dataset.act, btn.dataset.user, btn.dataset.role));
    });
  }

  async function handleUserAction(act, username, currentRole) {
    if (act === "role") {
      const roles = ["管理员", "财务专员", "查看者"];
      const next = prompt(`把「${username}」的角色改成：\n1) 管理员  2) 财务专员  3) 查看者\n当前：${currentRole}`, String(roles.indexOf(currentRole) + 1 || 3));
      if (!next) return;
      const idx = parseInt(next, 10) - 1;
      if (idx < 0 || idx > 2) { notify("请输入 1-3"); return; }
      try {
        await api("/api/users/" + encodeURIComponent(username), {
          method: "PATCH",
          body: JSON.stringify({ role: roles[idx] }),
        });
        notify(`已把 ${username} 改为 ${roles[idx]}`);
        loadUsers();
      } catch (ex) { notify("修改失败：" + ex.message); }
      return;
    }

    if (act === "pwd") {
      const pwd = prompt(`给「${username}」设置新密码（至少 6 位）：`);
      if (!pwd) return;
      try {
        await api("/api/users/" + encodeURIComponent(username), {
          method: "PATCH",
          body: JSON.stringify({ password: pwd }),
        });
        notify("密码已重置");
      } catch (ex) { notify("重置失败：" + ex.message); }
      return;
    }

    if (act === "feishu") {
      const oid = prompt("输入该用户的飞书 open_id（留空表示解绑）：");
      if (oid === null) return;
      try {
        await api("/api/users/" + encodeURIComponent(username), {
          method: "PATCH",
          body: JSON.stringify({ feishu_open_id: oid.trim() }),
        });
        notify(oid.trim() ? "已绑定飞书" : "已解绑");
        loadUsers();
      } catch (ex) { notify("操作失败：" + ex.message); }
      return;
    }

    if (act === "del") {
      if (!confirm(`确认删除用户「${username}」？此操作不可恢复`)) return;
      try {
        await api("/api/users/" + encodeURIComponent(username), { method: "DELETE" });
        notify("已删除");
        loadUsers();
      } catch (ex) { notify("删除失败：" + ex.message); }
    }
  }

  /* ---------------- 财报检索状态 ---------------- */
  async function loadRagPanel() {
    const host = $("#ideas");
    if (!host || $("#fin-rag")) return;
    let st;
    try {
      st = await api("/api/rag/status");
    } catch (e) {
      st = { available: false, reason: "无法获取状态" };
    }
    const div = document.createElement("div");
    div.className = "fin-rag " + (st.available ? "ok" : "off");
    div.id = "fin-rag";
    div.innerHTML = st.available
      ? `📚 财报知识库可用${st.chunks ? `（已入库 ${st.chunks} 段）` : "（尚未上传 PDF）"}`
      : `📚 财报检索：${esc(st.reason)}`;
    const head = host.querySelector(".fin-head");
    if (head) head.after(div);
    else host.prepend(div);
  }

  /* ---------------- 系统日志 ---------------- */
  const logState = { service: "api", lines: 120, keyword: "", timer: null };

  function logsPage() {
    const sec = $("#logs");
    if (!sec || !isAdmin()) return;

    sec.innerHTML = `
      <div class="fin-head">
        <div>
          <h1>系统日志</h1>
          <p>实时查看后端服务运行日志（仅管理员）</p>
        </div>
        <div class="fin-actions">
          <button type="button" id="fin-log-refresh">刷新</button>
        </div>
      </div>
      <div class="fin-logbar">
        <select id="fin-log-service">
          <option value="api">新前端 API（:8000）</option>
          <option value="web">Streamlit 网页（:8501）</option>
          <option value="bot">飞书机器人</option>
          <option value="backup">备份任务</option>
          <option value="healthcheck">健康检查</option>
        </select>
        <select id="fin-log-lines">
          <option value="60">60 行</option>
          <option value="120" selected>120 行</option>
          <option value="250">250 行</option>
          <option value="500">500 行</option>
        </select>
        <input id="fin-log-keyword" placeholder="关键词过滤（如 error）" style="min-width:200px">
        <label style="display:flex;gap:6px;align-items:center;font-size:13px">
          <input type="checkbox" id="fin-log-auto"> 自动刷新（5 秒）
        </label>
        <span class="fin-logcount" id="fin-log-count"></span>
      </div>
      <pre class="fin-logbox" id="fin-logbody">加载中…</pre>`;

    $("#tab-logs").textContent = "系统管理";
    const runtime=document.createElement('div');
    runtime.append(...sec.childNodes);
    sec.append(runtime);
    const toolbar=document.createElement('div');
    toolbar.className='fin-actions';
    toolbar.style.marginBottom='16px';
    toolbar.style.flexWrap='wrap';
    toolbar.innerHTML='<button>操作日志</button><button>回收站</button><button>系统日志</button><button>登录日志</button><button>服务器监控</button>';
    const panel=document.createElement('div');
    panel.className='parity-panel';
    sec.prepend(toolbar,panel);
    let mode=0,offset=0,requestId=0;
    const kinds={invoices:'发票',transactions:'流水',bank_receipts:'银行回单'};
    const actions={edit:'修改',delete:'移入回收站',restore:'恢复'};
    function eventRow(e){
      const r=e.result||e.prior;
      const title=r['发票号码']||r['回单编号']||r.source_fields?.['交易单号']||r['交易备注']||'';
      const fields=Object.keys(r).filter(k=>!['id','created_at'].includes(k) &&
        (e.action!=='edit'||JSON.stringify(e.prior[k])!==JSON.stringify(r[k])));
      const val=v=>esc(typeof v==='object'&&v!==null?JSON.stringify(v):v??'—');
      const details=fields.map(k=>`<p style="overflow-wrap:anywhere">${esc(k)}：${e.action==='edit'?'<del>'+val(e.prior[k])+'</del> → ':''}${val(r[k])}</p>`).join('');
      const ts=new Date(e.happened).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
      return `<article style="border-top:1px solid currentColor;padding:14px 0;overflow-wrap:anywhere">
        <div class="fin-head"><strong>${kinds[e.kind]} #${e.item}　${esc(title)}</strong>
        <span>${money(r['价税合计']??r['金额']??0)}</span></div>
        <p>${esc(ts)}　${esc(e.actor)} · ${actions[e.action]}${e.restored?'（已恢复）':''}</p>
        <details><summary style="cursor:pointer">${e.action==='edit'?'查看修改前后':'查看记录详情'}</summary>${details}</details>
        ${mode===1?`<div class="fin-actions"><button data-restore="${e.id}">恢复${kinds[e.kind]} #${e.item}</button></div>`:''}</article>`;
    }
    const localTime=t=>new Date(t).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
    const loginResults={200:'成功',400:'格式错误',401:'账号或密码错误',429:'尝试过于频繁',500:'服务异常'};
    function loginTable(data){
      const rows=data.rows.map(r=>`<tr><td>${localTime(r.happened)}</td><td>${esc(r.account||'未填写')}</td>
        <td>${esc(r.ip)}</td><td>${r.status===200?'成功':'失败 · '+(loginResults[r.status]||'请求被拒绝')}</td></tr>`).join('');
      return `<div class="fin-head"><h2>登录日志</h2><div class="fin-actions"><button data-refresh>刷新</button></div></div>
        <div class="fin-tablewrap"><div class="fin-scroll"><table class="fin-table">
        <thead><tr><th>登录时间（北京）</th><th>账号</th><th>来源 IP</th><th>登录结果</th></tr></thead>
        <tbody>${rows||'<tr><td colspan="4">暂无登录记录。下次登录后可在此查看。</td></tr>'}</tbody></table></div></div>
        <div class="fin-actions"><button data-prev ${offset?'':'disabled'}>上一页</button>第 ${offset/30+1} 页<button data-next ${data.more?'':'disabled'}>下一页</button></div>`;
    }
    let sampleTimer;
    function drawMetrics(data){
      const size=n=>(n/1073741824).toFixed(2)+' GiB';
      const usage=v=>size(v.used)+' / '+size(v.total);
      const bars=[['CPU',data.cpu,'全机平均'],['内存',data.memory.percent,usage(data.memory)],['应用所在磁盘',data.disk.percent,usage(data.disk)]];
      panel.innerHTML=`<div class="fin-head"><h2>服务器监控</h2><div class="fin-actions"><button data-refresh>立即刷新</button></div></div>
        <p>北京时间 ${localTime(data.at)} · 每 10 秒更新</p>
        ${bars.map(([label,pct,detail])=>`<div style="margin:24px 0"><div class="fin-head"><strong>${label}　${pct.toFixed(1)}%</strong><span>${detail}</span></div>
        <progress aria-label="${label}使用率" style="width:100%;height:16px;accent-color:${pct>=90?'#c45338':'#22877c'}" max="100" value="${pct}"></progress></div>`).join('')}`;
    }
    async function showHistory(auto=false){
      clearTimeout(sampleTimer);
      const seq=++requestId;
      runtime.hidden=mode!==2;panel.hidden=mode===2;
      [...toolbar.children].forEach((b,i)=>{b.setAttribute('aria-pressed',String(i===mode));b.style.textDecoration=i===mode?'underline':'none';});
      if(mode===2){loadLogs();return;}
      if(!auto)panel.textContent='正在读取…';
      try{
        if(mode===4){
          if(document.hidden)return;
          const sample=await api('/api/admin/host-metrics');
          if(seq===requestId)drawMetrics(sample);
          return;
        }
        if(mode===3){
          const log=await api('/api/admin/login-history?offset='+offset);
          if(seq===requestId)panel.innerHTML=loginTable(log);
          return;
        }
        const data=await api('/api/admin/ledger-history?trash='+(mode===1)+'&offset='+offset);
        if(seq!==requestId)return;
        if(!data.rows.length&&offset){offset-=30;return showHistory();}
        panel.innerHTML=`<div class="fin-head"><h2>${mode?'回收站':'操作日志'}</h2><div class="fin-actions"><button data-refresh>刷新</button></div></div>
          <p>${mode?'恢复发票或回单后请重新对账。相同编号不会被覆盖。':'记录发票修改，以及发票、流水和回单的删除与恢复。时间为北京时间。'}</p>
          ${data.rows.map(eventRow).join('')||(mode?'回收站为空':'暂无操作记录')}
          <div class="fin-actions"><button data-prev ${offset?'':'disabled'}>上一页</button>第 ${offset/30+1} 页<button data-next ${data.more?'':'disabled'}>下一页</button></div>`;
      }catch(err){if(seq===requestId)panel.textContent=err.message+'，请重新点击上方标签重试。';}
      finally{
        if(seq===requestId&&mode===4&&panel.isConnected&&!document.hidden&&tab.getAttribute('aria-selected')==='true')
          sampleTimer=setTimeout(()=>showHistory(true),10000);
      }
    }
    [...toolbar.children].forEach((b,i)=>b.onclick=()=>{mode=i;offset=0;showHistory();});
    // Keep the built-in tab click handler; refresh on keyboard navigation too.
    const tab=$('#tab-logs');
    const observer=new MutationObserver(()=>{
      if(tab.getAttribute('aria-selected')==='true')showHistory();
      else {clearTimeout(sampleTimer);requestId++;}
    });
    observer.observe(tab,{attributes:true,attributeFilter:['aria-selected']});
    document.addEventListener('visibilitychange',()=>{
      if(panel.isConnected&&mode===4&&tab.getAttribute('aria-selected')==='true')showHistory(true);
    });
    panel.onclick=async ev=>{
      const b=ev.target.closest('button');if(!b)return;
      if(b.hasAttribute('data-prev'))offset-=30;
      if(b.hasAttribute('data-next'))offset+=30;
      if(b.dataset.restore){
        if(!confirm('确认'+b.textContent+'？'))return;
        b.disabled=true;
        try{
          await api('/api/admin/ledger-history/'+b.dataset.restore+'/restore',{method:'POST'});
          notify('已恢复，发票与回单请重新对账');
          renderLedger();loadOverview();loadCharts();window.refreshLedgerLists?.();
        }catch(err){notify(err.message);b.disabled=false;return;}
      }
      showHistory();
    };
    runtime.hidden=true;
    $("#fin-log-service").addEventListener("change", (e) => {
      logState.service = e.target.value;
      loadLogs();
    });
    $("#fin-log-lines").addEventListener("change", (e) => {
      logState.lines = Number(e.target.value);
      loadLogs();
    });
    let kwTimer = null;
    $("#fin-log-keyword").addEventListener("input", (e) => {
      clearTimeout(kwTimer);
      kwTimer = setTimeout(() => {
        logState.keyword = e.target.value.trim();
        loadLogs();
      }, 400);
    });
    $("#fin-log-refresh").addEventListener("click", loadLogs);
    $("#fin-log-auto").addEventListener("change", (e) => {
      if (logState.timer) { clearInterval(logState.timer); logState.timer = null; }
      if (e.target.checked) {
        logState.timer = setInterval(() => {
          const page = $("#logs");
          if (page && !page.classList.contains("hidden")) loadLogs(true);
        }, 5000);
      }
    });

  }

  async function loadLogs(silent) {
    const body = $("#fin-logbody");
    const countEl = $("#fin-log-count");
    if (!body) return;
    const q =
      "/api/logs?service=" + encodeURIComponent(logState.service) +
      "&lines=" + logState.lines +
      "&keyword=" + encodeURIComponent(logState.keyword);
    try {
      const data = await api(q);
      const rows = data.lines || [];
      if (!rows.length) {
        body.textContent = "（没有日志）";
      } else {
        body.innerHTML = rows
          .map((line) => {
            const l = line.toLowerCase();
            const cls = l.includes("error") || l.includes("traceback") || l.includes("500")
              ? "log-err"
              : l.includes("warning") || l.includes("warn")
                ? "log-warn"
                : "log-info";
            return `<span class="${cls}">${esc(line)}</span>`;
          })
          .join("\n");
      }
      if (countEl) countEl.textContent = `${data.unit || data.service} · ${rows.length} 行`;
      body.scrollTop = body.scrollHeight;
    } catch (ex) {
      if (!silent) body.textContent = "读取失败：" + ex.message;
    }
  }

  /* ---------------- 主题切换 ---------------- */
  const THEMES = [
    { id: "dusk", icon: "🌇", name: "暮光（原版）", tip: "暗紫星空" },
    { id: "moon", icon: "🌙", name: "月夜（原版）", tip: "深蓝冷色" },
    { id: "plain", icon: "⬜", name: "简约", tip: "浅灰白 + 蓝色，无壁纸" },
  ];

  function applyTheme(id) {
    document.body.dataset.theme = id;
    try { localStorage.setItem("star-theme", id); } catch (e) {}
    $$(".fin-theme-switch button").forEach((b) => {
      b.setAttribute("aria-pressed", String(b.dataset.theme === id));
    });
  }

  function setupThemeSwitch() {
    const tools = document.querySelector("header .tools");
    if (!tools || $("#fin-theme-switch")) return;

    const wrap = document.createElement("div");
    wrap.className = "fin-theme-switch";
    wrap.id = "fin-theme-switch";
    wrap.innerHTML = THEMES.map(
      (t) => `<button type="button" data-theme="${t.id}" title="${t.name} · ${t.tip}" aria-pressed="false">${t.icon}</button>`
    ).join("");
    tools.prepend(wrap);

    // 隐藏原版 ☾ 按钮，避免两个入口
    const oldBtn = $("#theme");
    if (oldBtn) oldBtn.style.display = "none";

    wrap.addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-theme]");
      if (!btn) return;
      applyTheme(btn.dataset.theme);
      const t = THEMES.find((x) => x.id === btn.dataset.theme);
      if (t) notify(`已切换：${t.name}`);
    });

    const current = document.body.dataset.theme || "dusk";
    applyTheme(THEMES.some((t) => t.id === current) ? current : "dusk");
  }

  /* ---------------- 启动 ---------------- */
  async function boot() {
    if (!(await ensureLogin())) return;
    addUserBadge();
    setupThemeSwitch();
    ledgerPage();
    if ((me.pages || []).includes('AI Agent 智能对话')) assistantPage();
    bindShortcuts();
    bindTodoForm();

    // 管理员才显示「用户管理」「系统日志」
    ["#tab-users", "#tab-logs"].forEach((sel) => {
      const tab = $(sel);
      if (!tab) return;
      if (isAdmin()) {
        tab.classList.remove("hidden");
        tab.style.display = "";
      } else {
        tab.style.display = "none";
      }
    });
    if (isAdmin()) {
      usersPage();
      logsPage();
    }

    await window.finishFinanceMigration({api, esc, money, notify,
      getMe: () => me, getToken: () => token, loadChatHistory, renderLedger,
      loadOverview, loadCharts, downloadCsv});
    await window.initEmailApprovals?.({api, esc, me});
    await Promise.all([loadOverview(), loadTodos(), loadCharts(), renderLedger()]);
    // 侧边返回总览时刷新数据
    $$('[data-page="home"]').forEach((b) => b.addEventListener("click", () => {
      loadOverview();
      loadTodos();
      loadCharts();
    }));
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
