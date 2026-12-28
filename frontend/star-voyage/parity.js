/* Feature parity with the original finance application; served only on :8000. */
(() => {
  'use strict';
  const $ = s => document.querySelector(s);
  let c;
  const pageMap = {home:null, projects:null, ideas:'AI Agent 智能对话', flow:'流水智能分类',
    receipts:'银行回单识别', recon:'发票回单对账', users:'用户与权限', integrations:'用户与权限', logs:'用户与权限'};
  const fields = {
    invoice:['文件名','发票号码','入账日期','开票日期','购买方名称','购买方纳税人识别号','销售方名称','销售方纳税人识别号','价税合计','发票类型'],
    receipt:['文件名','回单编号','交易日期','付款方名称','付款方账号','收款方名称','收款方账号','金额','用途','摘要']
  };
  const allowed = page => !pageMap[page] || (c.getMe()?.pages || []).includes(pageMap[page]);
  const editable = () => (c.getMe()?.pages || []).includes('批量发票识别台账');
  const table = (heads, rows) => `<div class="fin-tablewrap"><div class="fin-scroll"><table class="fin-table"><thead><tr>${heads.map(h=>`<th>${c.esc(h)}</th>`).join('')}</tr></thead><tbody>${rows || `<tr><td colspan="${heads.length}" class="fin-empty">暂无数据</td></tr>`}</tbody></table></div></div>`;
  function message(host, text, error=false) {
    host.textContent = text;
    host.classList.toggle('error', error);
    host.setAttribute('role', error ? 'alert' : 'status');
  }
  async function upload(path, data) {
    const res = await fetch(path, {method:'POST', headers:{Authorization:'Bearer '+c.getToken()}, body:data});
    const result = await res.json();
    if (!res.ok) {
      if (res.status === 401) { await c.api('/api/me'); }
      throw Error(typeof result.detail === 'string' ? result.detail : JSON.stringify(result.detail));
    }
    return result;
  }
  async function download(path, name) {
    const res = await fetch(path, {headers:{Authorization:'Bearer '+c.getToken()}});
    if (!res.ok) {
      const d = await res.json();
      if (res.status === 401) await c.api('/api/me');
      throw Error(d.detail || '下载失败');
    }
    const a = document.createElement('a');
    a.href = URL.createObjectURL(await res.blob()); a.download = name;
    document.body.append(a); a.click();
    setTimeout(()=>{URL.revokeObjectURL(a.href); a.remove();}, 1000);
  }
  function csv(rows, columns, filename) {
    const quote = v => {
      let s = String(v ?? '');
      if (/^[\s]*[=+@-]/.test(s)) s = "'" + s;
      return '"' + s.replace(/"/g,'""') + '"';
    };
    c.downloadCsv([columns.map(quote).join(','), ...rows.map(r=>columns.map(k=>quote(r[k])).join(','))].join('\r\n'), filename);
  }
  function bindDownload(button, path, filename) {
    button.onclick = async () => {
      button.disabled = true;
      try { await download(typeof path === 'function' ? path() : path, filename); }
      catch(e) { c.notify(e.message); }
      finally { button.disabled = false; }
    };
  }
  function cloneButton(id) {
    const old = $('#'+id); if (!old) return null;
    const b = old.cloneNode(true); old.replaceWith(b); return b;
  }
  function navigate(page) { if (allowed(page)) window.go(page); }

  function navigation() {
    window.finCanPage = allowed;
    document.querySelectorAll('header nav [data-page]').forEach(b=>{
      const can = allowed(b.dataset.page);
      b.hidden = !can; b.classList.toggle('hidden', !can); b.style.display = can ? '' : 'none';
    });
    if (!allowed(document.querySelector('header nav [aria-selected="true"]')?.dataset.page || 'home')) navigate('home');
    ['fin-upload-pdf','fin-add-invoice','fin-bitable-sync','fin-report-push','fin-sync-quick'].forEach(id=>{
      const el = $('#'+id); if(el) el.hidden = !editable();
    });
    document.querySelectorAll('[data-fin-go]').forEach(b=>{ b.hidden = !allowed(b.dataset.finGo); });
    const extra = document.querySelector('.shortcuts');
    if (extra && allowed('receipts')) {
      const b = document.createElement('button'); b.className = 'shortcut';
      b.innerHTML = '<span class="symbol">▣</span>银行回单'; b.onclick = ()=>navigate('receipts');
      extra.append(b);
    }
    // Skip hidden tabs for keyboard navigation, including the newly migrated pages.
    $('header nav').onkeydown = e => {
      const tabs = [...document.querySelectorAll('header nav [data-page]')].filter(b=>!b.hidden && b.style.display!=='none');
      let i = tabs.indexOf(document.activeElement); if (i<0) return;
      if(e.key==='ArrowRight') i=(i+1)%tabs.length;
      else if(e.key==='ArrowLeft') i=(i+tabs.length-1)%tabs.length;
      else if(e.key==='Home') i=0;
      else if(e.key==='End') i=tabs.length-1;
      else return;
      e.preventDefault(); tabs[i].focus(); navigate(tabs[i].dataset.page);
    };
    const badge = $('#fin-user-badge');
    if (badge) badge.textContent = c.getMe().username + ' · ' + c.getMe().role;
    const invoiceExport = cloneButton('fin-export-invoice');
    if(invoiceExport) bindDownload(invoiceExport, ()=>'/api/invoices/export?'+window.invoiceLedgerParams(), '发票台账.csv');
    const more = $('#home .collection');
    if(more) {
      more.innerHTML = `<div class="section-title"><h2>财务业务入口</h2></div><div class="projects">${[
        ['projects','发票台账','识别、核对、入库与导出'], ['receipts','银行回单','付款方、收款方、金额与用途'],
        ['flow','流水分类','Excel / CSV 导入、分类与汇总'], ['ideas','AI 助手','查账、报销核算和飞书共享对话']
      ].filter(([p])=>allowed(p)).map(([p,title,desc])=>`<button class="project glass" data-open="${p}"><h3>${title}</h3><p>${desc}</p></button>`).join('')}</div>`;
      more.querySelectorAll('[data-open]').forEach(b=>{b.onclick=()=>navigate(b.dataset.open);});
    }
  }

  async function review(data, kind) {
    $('#parity-review')?.remove();
    const isInvoice = kind === 'invoice', cols = fields[kind];
    const records = data.results || [];
    if(isInvoice) records.forEach(r=>{if(r.record&&!r.record['入账日期'])r.record['入账日期']=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai'}).format(new Date());});
    const dlg = document.createElement('dialog'); dlg.id='parity-review'; dlg.className='review-dialog';
    dlg.innerHTML = `<h2>${isInvoice?'发票':'银行回单'}识别结果</h2><p>共 ${records.length} 个文件。核对并修改字段后确认入库；重复编号会更新原记录。</p>
      <p class="status-line" id="review-status" aria-live="polite"></p>
      ${table(['选择',...cols,'问题'], records.map((r,i)=>{
        if(r.error) return `<tr><td></td><td>${c.esc(r.file)}</td><td colspan="${cols.length}" class="miss">${c.esc(r.error)}</td></tr>`;
        return `<tr data-review-row="${i}"><td><input type="checkbox" data-pick="${i}" ${r.record ? 'checked':''} aria-label="选择 ${c.esc(r.file)}"></td>`+cols.map(k=>`<td><input ${k==='入账日期'?'type="date"':''} data-field="${k}" value="${c.esc(r.record?.[k] ?? '')}" aria-label="${k} ${c.esc(r.file)}"></td>`).join('')+`<td class="miss">${c.esc((r.problems||[]).join('；') || '正常')}</td></tr>`;
      }).join(''))}
      <div class="dialogactions"><button id="review-csv">下载本次识别 CSV</button><button id="review-close">取消</button><button class="primary" id="review-save">确认入库</button></div>`;
    document.body.append(dlg); dlg.showModal();
    dlg.querySelectorAll('[data-review-row]').forEach(row=>{
      const record=records[Number(row.dataset.reviewRow)].record;
      if(record?.['原件路径']){
        const b=document.createElement('button');b.type='button';b.textContent='下载原 PDF';
        row.querySelectorAll('td')[1].append(b);
        bindDownload(b,'/api/files?path='+encodeURIComponent(record['原件路径']),record['文件名'] || '原件.pdf');
      }
    });
    const readRows = selected => [...dlg.querySelectorAll('[data-review-row]')].filter(row=>!selected || row.querySelector('[data-pick]').checked).map(row=>{
      const rec = {...(records[Number(row.dataset.reviewRow)].record || {})}; row.querySelectorAll('[data-field]').forEach(input=>{rec[input.dataset.field]=input.value.trim() || null;});
      return rec;
    });
    $('#review-close').onclick=()=>dlg.close();
    $('#review-csv').onclick=()=>csv(readRows(false),cols, isInvoice?'本次发票识别.csv':'本次回单识别.csv');
    $('#review-save').disabled=!records.some(r=>r.record);
    $('#review-save').onclick=async e=>{
      const picked = readRows(true), key=isInvoice?'发票号码':'回单编号';
      if(!picked.length) return message($('#review-status'),'请先勾选记录',true);
      if(picked.some(r=>!r[key])) return message($('#review-status'),`请补全${key}后入库`,true);
      const btn=e.currentTarget; btn.disabled=true;
      try {
        const r=await c.api(`/api/${isInvoice?'invoices':'receipts'}/batch`,{method:'POST',body:JSON.stringify({records:picked})});
        message($('#review-status'),`已入库 ${r.upserted} 条。${r.warnings?.length ? r.warnings.join('；') : ''}`);
        btn.textContent='已入库'; $('#review-close').textContent='关闭';
        if(isInvoice) { c.renderLedger(); await c.loadOverview(); await c.loadCharts(); await historySummary(); }
        else await loadReceipts();
      } catch(ex) { message($('#review-status'),ex.message,true); btn.disabled=false; }
    };
    dlg.addEventListener('close', ()=>dlg.remove(),{once:true});
  }

  function receiptsPage() {
    const host=$('#receipts');
    host.innerHTML=`<div class="fin-head"><div><h1>银行回单</h1><p>电子回单 PDF 批量识别、核对入库、查询和导出。照片和扫描件暂不支持。</p></div><div class="fin-actions"><button id="receipt-export">导出回单 CSV</button><button id="receipt-refresh">刷新</button></div></div>
      <div id="receipt-stats" class="fin-stats"></div><div class="upload-panel"><label>上传银行回单 PDF（最多 20 个，每个不超过 15MB）<input id="receipt-files" type="file" accept=".pdf" multiple></label><button id="receipt-extract" class="primary">开始识别</button><p id="receipt-status" class="status-line" aria-live="polite"></p></div>
      <div class="fin-toolbar"><input type="search" id="receipt-q" placeholder="搜索回单编号 / 付款方 / 收款方 / 用途" aria-label="搜索回单"><span id="receipt-count"></span></div><div id="receipt-table"></div>`;
    $('#receipt-refresh').onclick=loadReceipts;
    bindDownload($('#receipt-export'),()=>'/api/receipts/export?q='+encodeURIComponent($('#receipt-q').value),'银行回单清单.csv');
    let timer;
    $('#receipt-q').oninput=()=>{clearTimeout(timer); timer=setTimeout(loadReceipts,300);};
    $('#receipt-extract').onclick=async e=>{
      const files=[...$('#receipt-files').files];
      if(!files.length) return message($('#receipt-status'),'请先选择 PDF 回单',true);
      if(files.length>20 || files.some(f=>f.size>15*1024*1024)) return message($('#receipt-status'),'一次最多 20 个文件，每个不超过 15MB',true);
      const fd=new FormData(); files.forEach(f=>fd.append('files',f));
      const btn=e.currentTarget; btn.disabled=true; message($('#receipt-status'),'正在识别，请稍候…');
      try { const data=await upload('/api/receipts/extract',fd); message($('#receipt-status'),`已处理 ${data.total} 个文件，识别 ${data.ok_count} 个。请在结果窗口核对。`); review(data,'receipt'); }
      catch(ex) { message($('#receipt-status'),ex.message,true); }
      finally { btn.disabled=false; }
    };
    return loadReceipts();
  }
  async function loadReceipts() {
    if(!$('#receipt-q'))return;
    try {
      const data=await c.api('/api/receipts?q='+encodeURIComponent($('#receipt-q').value)+'&limit=1000');
      const s=data.stats;
      $('#receipt-stats').innerHTML=[['回单笔数',s.count],['合计金额',c.money(s.amount)],['已对账',s.matched]].map(([k,v])=>`<div class="fin-stat"><div class="k">${k}</div><div class="v">${c.esc(v)}</div></div>`).join('');
      $('#receipt-count').textContent=`当前显示 ${data.rows.length} 条（最多 1000 条），CSV 导出全部匹配结果`;
      const cols=['交易日期','回单编号','付款方名称','收款方名称','金额','用途','摘要','对账状态'];
      const admin=c.getMe().role==='管理员',host=$('#receipt-table');
      host.innerHTML=table(admin?['管理',...cols]:cols,data.rows.map(r=>'<tr>'+(admin?`<td><button data-trash="${Number(r.id)}">移入回收站</button></td>`:'')+cols.map(k=>`<td>${c.esc(k==='金额'?c.money(r[k]):r[k])}</td>`).join('')+'</tr>').join(''));
      host.onclick=async e=>{
        const b=e.target.closest('[data-trash]');
        if(!admin||!b||!confirm('将银行回单 #'+b.dataset.trash+' 移入回收站？恢复后须重新对账。'))return;
        b.disabled=true;
        try{
          await c.api('/api/receipts',{method:'DELETE',body:JSON.stringify({ids:[Number(b.dataset.trash)]})});
          await loadReceipts();c.notify('回单已移入回收站');
        }catch(err){b.disabled=false;c.notify(err.message);}
      };
    }catch(e){message($('#receipt-status'),e.message,true);}
  }

  async function reconPage(){
    $('#recon').innerHTML=`<div class="fin-head"><div><h1>发票回单对账</h1><p>沿用原版规则：金额一致且日期接近时匹配回单和发票；流水显示汇总，尚不参与自动匹配。</p></div></div><div id="recon-stats" class="fin-stats"></div>
      <div class="fin-toolbar"><label>日期容差（天）<input id="recon-days" type="number" min="0" max="10" value="3"></label><button id="recon-run">执行自动对账</button><button id="recon-refresh">刷新</button></div><p id="recon-state" class="status-line" aria-live="polite">匹配结果需要财务核对，金额相同不代表一定是同一笔业务。</p><div id="recon-results"></div>`;
    async function refresh(){
      const d=await c.api('/api/recon/details'), s=d.summary;
      $('#recon-stats').innerHTML=[['发票',`${s.invoices.count} 张 · ${c.money(s.invoices.amount)}`],['银行回单',`${s.receipts.count} 张 · 已匹配 ${s.receipts.matched}`],['流水',`${s.transactions.count} 条 · ${c.money(s.transactions.amount)}`]].map(([k,v])=>`<div class="fin-stat"><div class="k">${k}</div><div class="v" style="font-size:19px">${c.esc(v)}</div></div>`).join('');
      const receiptCols=['交易日期','回单编号','付款方名称','收款方名称','金额','发票号码'];
      const invoiceCols=['开票日期','发票号码','销售方名称','价税合计'];
      $('#recon-results').innerHTML=[['已匹配回单',d.matched,receiptCols],['未匹配回单',d.unmatched_receipts,receiptCols],['未匹配发票（排除 FAKE / WEB / NAV 测试数据）',d.unmatched_invoices,invoiceCols]].map(([title,rows,cols])=>`<section class="parity-panel"><h2>${title}（${rows.length}）</h2>${table(cols,rows.map(r=>'<tr>'+cols.map(k=>`<td>${c.esc(r[k]??'')}</td>`).join('')+'</tr>').join(''))}</section>`).join('');
    }
    $('#recon-refresh').onclick=()=>refresh().catch(e=>message($('#recon-state'),e.message,true));
    $('#recon-run').onclick=async e=>{
      if(!confirm('按金额与日期规则执行自动对账？将更新回单的对账状态与对应发票号码。'))return;
      e.currentTarget.disabled=true;
      try{const d=await c.api('/api/recon/run',{method:'POST',body:JSON.stringify({day_window:Number($('#recon-days').value)})});message($('#recon-state'),`本次新匹配 ${d.matched_count} 条，请核对下方明细。`);await refresh();await loadReceipts();}
      catch(ex){message($('#recon-state'),ex.message,true);}finally{e.target.disabled=false;}
    };
    await refresh().catch(e=>message($('#recon-state'),e.message,true));
  }

  const flow={raw:[],headers:[],pending:[],mapping:{},template:''};
  function flowPage() {
    $('#flow').innerHTML=`<div class="fin-head"><div><h1>流水智能分类</h1><p>支持微信支付账单完整字段；其他 Excel / CSV 可手动选择备注与金额列。</p></div><div class="fin-actions"><button id="statement-template">下载微信流水模板 CSV</button><button id="statement-export">导出全部流水 CSV</button><button id="statement-refresh">刷新</button></div></div>
      <div class="upload-panel"><label>选择流水文件<input id="statement-file" type="file" accept=".xlsx,.xls,.csv,.txt"></label>
      <div class="fin-toolbar"><label>交易备注列<select id="statement-note" disabled></select></label><label>金额列<select id="statement-amount" disabled></select></label><button id="statement-classify" disabled>AI 分类</button><button id="statement-import" disabled>确认导入</button></div>
      <p id="statement-status" class="status-line" aria-live="polite">支持 XLSX、XLS、UTF-8 / GBK CSV；金额中的千分位和货币符号会自动清理。</p><div id="statement-preview"></div></div>
      <h2>已入库流水</h2><div class="fin-toolbar"><input id="statement-q" type="search" placeholder="搜索已加载的备注 / 分类" aria-label="搜索流水"><span id="statement-count"></span></div><div id="statement-summary"></div><div id="statement-rows"></div>`;
    flow.raw=[]; flow.headers=[]; flow.pending=[]; flow.mapping={};flow.template='';
    $('#statement-file').onchange=async e=>{
      const f=e.target.files[0]; if(!f)return;
      flow.raw=[]; flow.pending=[]; flow.mapping={};flow.template='';
      ['statement-note','statement-amount','statement-classify','statement-import'].forEach(id=>{$('#'+id).disabled=true;});
      $('#statement-preview').innerHTML='';
      message($('#statement-status'),'读取文件中…');
      try {
        const fd=new FormData(); fd.append('file',f); const d=await upload('/api/transactions/preview',fd);
        flow.raw=d.rows; flow.headers=d.headers;flow.template=d.template||'';
        if(d.template==='wechat'){
          flow.pending=d.records;
          for(const id of ['statement-note','statement-amount']){$('#'+id).innerHTML='<option>微信模板自动映射</option>';$('#'+id).disabled=true;}
          $('#statement-classify').disabled=false;$('#statement-import').disabled=false;renderPending();
          message($('#statement-status'),`已识别微信支付账单，表头第 ${d.header_row} 行，共 ${d.count} 条。收入 ¥${d.totals['收入'].toFixed(2)}，支出 ¥${d.totals['支出'].toFixed(2)}，中性交易 ¥${d.totals['中性交易'].toFixed(2)}。保留全部 11 个原始字段，预览前 20 行。`);
          return;
        }
        ['statement-note','statement-amount'].forEach(id=>{const select=$('#'+id); select.innerHTML=d.headers.map((h,i)=>`<option value="${i}">${c.esc(h)}</option>`).join('');select.disabled=false; select.onchange=mapStatement;});
        const ni=d.headers.findIndex(h=>/备注|摘要|说明|用途|商户/.test(h));
        const ai=d.headers.findIndex(h=>/金额|支出|收入|发生额/.test(h));
        $('#statement-note').value=String(Math.max(ni,0)); $('#statement-amount').value=String(ai>=0?ai:Math.min(1,d.headers.length-1));
        mapStatement();
      }catch(ex){message($('#statement-status'),ex.message,true);}
    };
    $('#statement-classify').onclick=async e=>{
      const btn=e.currentTarget; btn.disabled=true; $('#statement-import').disabled=true;
      message($('#statement-status'),'AI 正在分类…');
      try {
        const remarks=[...new Set(flow.pending.map(r=>r['交易备注']))]; flow.mapping={};
        for(let i=0;i<remarks.length;i+=80){const r=await c.api('/api/transactions/classify',{method:'POST',body:JSON.stringify({remarks:remarks.slice(i,i+80)})});Object.assign(flow.mapping,r.mapping);}
        renderPending(); message($('#statement-status'),`已分类 ${remarks.length} 种备注，请核对预览后确认导入。`);
      }catch(ex){message($('#statement-status'),'分类未完成，本次未自动入库：'+ex.message,true);}
      finally{btn.disabled=false; $('#statement-import').disabled=!flow.pending.length;}
    };
    $('#statement-import').onclick=async e=>{
      const btn=e.currentTarget;
      if(!flow.pending.length)return;
      if(!confirm(`确认导入 ${flow.pending.length} 条流水？微信账单按交易单号去重；无单号或通用流水重复导入会新增记录。`))return;
      btn.disabled=true; $('#statement-classify').disabled=true;
      try{
        const records=flow.pending.map(r=>({...r,'AI分类':flow.mapping[r['交易备注']] || '其他'}));
        const r=await c.api('/api/transactions/import',{method:'POST',body:JSON.stringify({records})});
        flow.pending=[]; $('#statement-file').value=''; $('#statement-preview').innerHTML='';
        message($('#statement-status'),`已写入 ${r.inserted} 条流水，跳过重复交易 ${r.skipped||0} 条。`); await loadStatement();
      }catch(ex){message($('#statement-status'),ex.message,true);btn.disabled=false;$('#statement-classify').disabled=false;}
    };
    bindDownload($('#statement-export'),'/api/transactions/export','流水清单.csv');
    bindDownload($('#statement-template'),'/api/transactions/template','微信流水导入模板.csv');
    $('#statement-refresh').onclick=loadStatement; $('#statement-q').oninput=renderStatement;
    return loadStatement();
  }
  function parseAmount(raw){
    const value=String(raw??'').trim(); if(!value)return null;
    const negative=/^\(.*\)$/.test(value);
    const clean=value.replace(/[,，￥¥元\s()]/g,'');
    if(!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(clean))return null;
    const number=Number(clean); return Number.isFinite(number)?(negative?-number:number):null;
  }
  function mapStatement(){
    const ni=Number($('#statement-note').value), ai=Number($('#statement-amount').value); flow.mapping={};
    if(ni===ai){flow.pending=[]; $('#statement-import').disabled=true;$('#statement-classify').disabled=true;return message($('#statement-status'),'备注和金额不能选择同一列',true);}
    flow.pending=flow.raw.map(r=>({'交易备注':String(r[ni]??'').trim(),'金额':parseAmount(r[ai])})).filter(r=>r['交易备注'] && r['金额']!==null);
    renderPending();
    message($('#statement-status'),`共 ${flow.raw.length} 行，可导入 ${flow.pending.length} 行；空备注或无效金额 ${flow.raw.length-flow.pending.length} 行已排除。预览前 20 行。`);
    $('#statement-classify').disabled=!flow.pending.length;$('#statement-import').disabled=!flow.pending.length;
  }
  function renderPending(){
    if(flow.template==='wechat'){
      const heads=['交易时间','交易类型','交易对方','商品','收/支','金额(元)','支付方式','当前状态','交易单号','商户单号','备注'];
      $('#statement-preview').innerHTML=table([...heads,'AI 分类'],flow.pending.slice(0,20).map(r=>'<tr>'+heads.map(k=>`<td>${c.esc(r[k])}</td>`).join('')+`<td>${c.esc(flow.mapping[r['交易备注']]||'未分类')}</td></tr>`).join(''));return;
    }
    $('#statement-preview').innerHTML=table(['交易备注','金额','AI 分类'],flow.pending.slice(0,20).map(r=>`<tr><td>${c.esc(r['交易备注'])}</td><td>${c.money(r['金额'])}</td><td>${c.esc(flow.mapping[r['交易备注']]||'未分类')}</td></tr>`).join(''));
  }
  let statementRows=[];
  async function loadStatement(){
    try{
      const d=await c.api('/api/transactions?limit=2000'); statementRows=d.rows;
      $('#statement-summary').innerHTML=`<p>共 ${d.summary.total_count} 条，交易金额合计 ${c.money(d.summary.total_amount)}（非净收支）；下表最多显示最近 2000 条，导出包含全部记录。</p>`+
        table(['分类','笔数','金额'],d.summary.rows.map(r=>`<tr><td>${c.esc(r.name)}</td><td>${r.count}</td><td>${c.money(r.amount)}</td></tr>`).join(''));
      const directions=d.directions||[];
      $('#statement-summary').insertAdjacentHTML('afterbegin',table(['收支方向','笔数','金额'],directions.map(r=>`<tr><td>${c.esc(r.direction==='/'?'中性交易':r.direction)}</td><td>${r.count}</td><td>${c.money(r.amount)}</td></tr>`).join('')));
      renderStatement();
      if(!$('#cashflow-analysis'))await window.initCashflowAnalysis(c);else await window.refreshCashflowAnalysis?.();
    }catch(e){message($('#statement-status'),e.message,true);}
  }
  function renderStatement(){
    const q=$('#statement-q').value.trim().toLowerCase();
    const rows=statementRows.filter(r=>[r['交易备注'],r['AI分类'],r['交易对方'],r['交易单号'],r['商户单号']].some(v=>String(v||'').toLowerCase().includes(q)));
    $('#statement-count').textContent=`当前显示 ${rows.length} 条`;
    const cols=['交易时间','交易类型','交易对方','商品','收/支','金额','支付方式','当前状态','交易单号','商户单号','备注','交易备注','AI分类'];
    const admin=c.getMe().role==='管理员',host=$('#statement-rows');
    host.innerHTML=table(admin?['管理',...cols]:cols,rows.map(r=>'<tr>'+(admin?`<td><button data-trash="${Number(r.id)}">移入回收站</button></td>`:'')+cols.map(k=>`<td>${k==='金额'?c.money(r[k]):c.esc(r[k]??'—')}</td>`).join('')+'</tr>').join(''));
    host.onclick=async e=>{
      const b=e.target.closest('[data-trash]');
      if(!admin||!b||!confirm('将流水 #'+b.dataset.trash+' 移入回收站？收支统计将同步调整。'))return;
      b.disabled=true;
      try{
        await c.api('/api/transactions/'+b.dataset.trash,{method:'DELETE',body:JSON.stringify({confirm:'DELETE'})});
        await loadStatement();
        message($('#statement-status'),'已移入系统管理 → 回收站');
      }catch(err){b.disabled=false;message($('#statement-status'),err.message,true);}
    };
  }

  window.refreshLedgerLists=()=>{if($('#statement-rows'))loadStatement();loadReceipts();};
  async function historySummary(){
    try{
      const d=await c.api('/api/history/summary'), q=d.quality;
      $('#history-quality')?.remove();
      const host=document.createElement('section'); host.id='history-quality';host.className='parity-panel';
      const warnings=[];
      if(q.no_seller)warnings.push(`${q.no_seller} 张缺销售方，涉及 ${c.money(q.no_seller_amount)}`);
      if(q.bad_amount)warnings.push(`${q.bad_amount} 张金额缺失或异常`);
      host.innerHTML=`<h2>历史发票与数据质量</h2><p>覆盖 ${d.days} 个开票日。${c.esc(warnings.join('；') || '当前未发现缺销售方或异常金额。')}</p>
        <div class="fin-charts"><div><h3>按购买方汇总</h3>${table(['购买方','张数','金额'],d.buyers.map(r=>`<tr><td>${c.esc(r.name)}</td><td>${r.count}</td><td>${c.money(r.amount)}</td></tr>`).join(''))}</div>
        <div><h3>按开票日汇总</h3>${table(['日期','张数','金额'],d.daily.map(r=>`<tr><td>${c.esc(r.day)}</td><td>${r.count}</td><td>${c.money(r.amount)}</td></tr>`).join(''))}</div></div>`;
      $('#fin-charts')?.after(host) || $('#home').append(host);
    }catch(e){c.notify('历史汇总读取失败：'+e.message);}
  }
  async function chatExtras(){
    const host=$('#ideas');
    if(!host || !allowed('ideas'))return;
    const bar=document.createElement('div');bar.className='fin-toolbar';
    bar.innerHTML='<span id="binding-status">读取飞书绑定状态…</span><button id="chat-refresh">刷新对话</button><button id="chat-clear" class="danger">清空我的对话</button>';
    host.querySelector('.fin-head').after(bar);
    $('#chat-refresh').onclick=c.loadChatHistory;
    $('#chat-clear').onclick=async()=>{
      if(!confirm('清空当前账号的全部对话？网页与已绑定飞书共享的对话也会清空。'))return;
      try{const d=await c.api('/api/chat/history',{method:'DELETE',body:JSON.stringify({confirm:'CLEAR'})});c.notify(`已清空 ${d.deleted} 条消息`);await c.loadChatHistory();}catch(e){c.notify(e.message);}
    };
    try{
      const status=await c.api('/api/workspace/status');
      $('#binding-status').textContent=(status.feishu_bound?'已绑定飞书，共享同一段对话':'未绑定飞书，请管理员在用户管理中绑定')+' · 模型：'+status.model;
    }catch(e){$('#binding-status').textContent=e.message;}
    const panel=document.createElement('div');panel.id='fin-rag';panel.className='parity-panel';
    panel.innerHTML='<h3>财报知识库</h3><p id="rag-state">读取状态…</p><label>上传财报 PDF<input id="rag-file" type="file" accept=".pdf"></label><button id="rag-upload">解析财报</button>';
    bar.after(panel);
    async function refresh(){
      const d=await c.api('/api/rag/status');
      $('#rag-state').textContent=d.available?`${d.filename || '尚未上传财报'}，共 ${d.chunks} 段。${d.storage}`:d.reason;
      $('#rag-file').disabled=!d.available;$('#rag-upload').disabled=!d.available;
    }
    $('#rag-upload').onclick=async e=>{
      const file=$('#rag-file').files[0];if(!file)return c.notify('请先选择财报 PDF');
      e.currentTarget.disabled=true;
      try{const fd=new FormData();fd.append('file',file);await upload('/api/rag/upload',fd);await refresh();}
      catch(ex){$('#rag-state').textContent=ex.message;}
      finally{await refresh().catch(()=>{});}
    };
    await refresh().catch(e=>{$('#rag-state').textContent=e.message;});
  }
  async function integrations(){
    if(!allowed('integrations'))return;
    const host=$('#integrations');
    host.innerHTML=`<div class="fin-head"><div><h1>飞书与系统状态</h1><p>检查表格连接、查看字段与账号角色权限。</p></div></div><div class="parity-panel"><h2>飞书多维表格</h2><p id="bitable-config">读取配置…</p><div class="fin-actions"><button id="bitable-check">连通性自检</button><button id="bitable-fields">查看表格字段</button><button id="bitable-sync">推送发票到多维表格</button></div><p class="status-line" id="bitable-result" aria-live="polite"></p><div id="bitable-details"></div><p>反向拉取回写在原版仍属开发中，此处不执行回写。</p></div><div class="parity-panel"><h2>系统与角色</h2><div id="system-info"></div><div id="role-matrix"></div></div>`;
    try{
      const [b,s]=await Promise.all([c.api('/api/bitable/status'),c.api('/api/workspace/status')]);
      $('#bitable-config').textContent=b.configured?`${b.table}；${b.error || '已有 '+b.records+' 条记录'}`:'尚未配置多维表格。请管理员配置表格并授予应用编辑权限。';
      $('#bitable-fields').disabled=!b.configured;$('#bitable-sync').disabled=!b.configured;
      $('#system-info').textContent=`模型：${s.model}；账号 ${s.users?.total??0} 个；对话会话 ${s.chat?.conversations??0} 个，消息 ${s.chat?.messages??0} 条。`;
      $('#role-matrix').innerHTML=table(['角色','可访问页面'],s.roles.map(r=>`<tr><td>${c.esc(r.role)}</td><td class="wrap-cell">${c.esc(r.pages.join('、'))}</td></tr>`).join(''));
    }catch(e){message($('#bitable-result'),e.message,true);}
    const actions={
      'bitable-check':async()=>{const d=await c.api('/api/bitable/check');$('#bitable-details').innerHTML=table(['检查项','结果','说明'],d.checks.map(r=>`<tr><td>${c.esc(r.name)}</td><td>${r.ok?'通过':'失败'}</td><td class="wrap-cell">${c.esc(r.detail)}</td></tr>`).join(''));return '自检完成';},
      'bitable-fields':async()=>{const d=await c.api('/api/bitable/fields');$('#bitable-details').innerHTML=table(['字段名','类型'],d.rows.map(r=>`<tr><td>${c.esc(r.name)}</td><td>${c.esc(r.type)}</td></tr>`).join(''));return `读取 ${d.rows.length} 个字段`;},
      'bitable-sync':async()=>{const d=await c.api('/api/bitable/sync',{method:'POST'});return `新增 ${d.created} 条，跳过 ${d.skipped} 条。${(d.errors||[]).join('；')}`;}
    };
    for(const [id,action] of Object.entries(actions))$('#'+id).onclick=async e=>{e.currentTarget.disabled=true;message($('#bitable-result'),'处理中…');try{message($('#bitable-result'),await action());}catch(ex){message($('#bitable-result'),ex.message,true);}finally{e.target.disabled=false;}};
  }
  window.finishFinanceMigration=async ctx=>{
    c=ctx; window.financeParity={review, downloadOriginal:path=>download('/api/files?path='+encodeURIComponent(path),'原始凭证.pdf').catch(e=>c.notify(e.message))}; navigation();
    const tasks=[historySummary()];
    if(allowed('receipts'))tasks.push(receiptsPage());
    if(allowed('recon'))tasks.push(reconPage());
    if(allowed('flow'))tasks.push(flowPage());
    if(allowed('ideas'))tasks.push(chatExtras());
    if(allowed('integrations'))tasks.push(integrations());
    await Promise.allSettled(tasks);
  };
})();
