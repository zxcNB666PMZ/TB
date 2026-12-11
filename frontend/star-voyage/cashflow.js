(() => {
  'use strict';
  window.initCashflowAnalysis=async c=>{
    document.querySelector('#cashflow-analysis')?.remove();
    const host=document.createElement('section');host.id='cashflow-analysis';host.className='parity-panel';
    host.innerHTML=`<div class="fin-head"><div><h2>收支分析与预算</h2><p>分类占比按所选月支出金额计算，趋势最多显示截至所选月的 24 个月。</p></div><label>分析月份<input type="month" id="cashflow-month" value="${new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit'}).format(new Date())}"></label><button id="cashflow-refresh">刷新分析</button></div><p id="cashflow-state" role="status" aria-live="polite"></p><div id="cashflow-results"></div><h3>编制月预算</h3><p>预算由有流水权限的用户共同维护。分类额度合计不能超过总预算；预算不会改动流水。</p><form id="cashflow-budget"><div style="display:flex;flex-wrap:wrap;gap:12px"><label>预期收入<input name="income" type="number" min="0" step="0.01" required></label><label>支出总预算<input name="total" type="number" min="0" step="0.01" required></label></div><label>分类预算（每行“分类=金额”，例如 餐饮=800）<textarea name="categories" rows="5" style="width:100%" placeholder="餐饮=800&#10;交通=300"></textarea></label><button type="submit">保存该月预算</button></form><p id="cashflow-budget-state" role="status"></p>`;
    document.querySelector('#statement-summary').before(host);
    const $=s=>host.querySelector(s),form=$('#cashflow-budget');let sequence=0;
    const table=(heads,rows)=>`<div class="fin-scroll"><table class="fin-table"><thead><tr>${heads.map(h=>`<th>${c.esc(h)}</th>`).join('')}</tr></thead><tbody>${rows||`<tr><td colspan="${heads.length}">暂无数据</td></tr>`}</tbody></table></div>`;
    async function refresh(){
      const id=++sequence;$('#cashflow-state').textContent='读取分析中…';
      try{
        const d=await c.api('/api/transactions/analysis?month='+encodeURIComponent($('#cashflow-month').value));if(id!==sequence)return;
        const current=d.current,max=Math.max(...d.trend.flatMap(r=>[Number(r.income),Number(r.expense)]),1);
        const colors=['#d5b56e','#a89cde','#75b6ab','#de9fa8','#85afe0','#c8b49b'];let stop=0;
        const gradient=d.categories.map((r,i)=>{const from=stop;stop+=Number(r.percent);return `${colors[i%colors.length]} ${from}% ${stop}%`;}).join(',');
        const donut=d.categories.length?`<div role="img" aria-label="支出分类占比，详细数值见下表" style="width:150px;height:150px;border-radius:50%;background:conic-gradient(${gradient});margin:16px auto;display:grid;place-items:center"><div style="width:88px;height:88px;border-radius:50%;background:#30233e;display:grid;place-items:center;color:#fff">支出占比</div></div>`:'<p>本月暂无可统计支出</p>';
        const trend=d.trend.map(r=>`<tr><td>${c.esc(r.month)}</td><td><div title="${c.esc(c.money(r.income))}" style="height:10px;background:#75b6ab;width:${Number(r.income)/max*100}%"></div>${c.money(r.income)}</td><td><div title="${c.esc(c.money(r.expense))}" style="height:10px;background:#de9fa8;width:${Number(r.expense)/max*100}%"></div>${c.money(r.expense)}</td><td>${c.money(r.net)}</td></tr>`).join('');
        $('#cashflow-results').innerHTML=`<div class="fin-stats"><div class="fin-stat">收入<strong>${c.money(current.income)}</strong></div><div class="fin-stat">支出<strong>${c.money(current.expense)}</strong></div><div class="fin-stat">结余<strong>${c.money(current.net)}</strong></div></div><div class="fin-charts"><div><h3>支出分类占比</h3>${donut}${table(['分类','金额','占比'],d.categories.map(r=>`<tr><td>${c.esc(r.name)}</td><td>${c.money(r.amount)}</td><td>${r.percent}%</td></tr>`).join(''))}</div><div><h3>月度收支趋势</h3>${table(['月份','收入','支出','结余'],trend)}</div></div><h3>预算执行</h3>${d.budget?`<p>总预算 ${c.money(d.budget.total)}，已支出 ${c.money(current.expense)}，剩余 ${c.money(d.budget_remaining)}。预期收入 ${c.money(d.budget.income)}。</p>${table(['分类','预算','实际支出','剩余'],(d.category_budget||[]).map(r=>`<tr><td>${c.esc(r.name)}</td><td>${c.money(r.budget)}</td><td>${c.money(r.actual)}</td><td>${c.money(Number(r.budget)-Number(r.actual))}</td></tr>`).join(''))}`:'<p>该月尚未设置预算。</p>'}<h3>收支与理财建议</h3><ul>${d.suggestions.map(s=>`<li>${c.esc(s)}</li>`).join('')}</ul><p>${c.esc(d.scope)}</p><p>未纳入记录：${c.esc(Object.entries(d.excluded).map(([k,v])=>k+' '+v+' 条').join('；')||'无')}。建议根据已导入现金流生成，未考虑资产、负债或其他账户。</p>`;
        form.elements.income.value=d.budget?.income??'';form.elements.total.value=d.budget?.total??'';
        form.elements.categories.value=Object.entries(d.budget?.categories||{}).map(([k,v])=>k+'='+v).join('\n');
        $('#cashflow-state').textContent=`当前分析 ${d.month}，本月有效收支 ${current.count} 条；全库读取 ${d.source_count} 条。`;
      }catch(ex){if(id===sequence)$('#cashflow-state').textContent=ex.message;}
    }
    $('#cashflow-refresh').onclick=refresh;$('#cashflow-month').onchange=refresh;
    form.onsubmit=async e=>{
      e.preventDefault();const categories={};
      for(const line of form.elements.categories.value.split('\n').filter(x=>x.trim())){
        const split=line.lastIndexOf('=');const key=line.slice(0,split).trim(),raw=line.slice(split+1).trim();
        if(split<1||!raw||!Number.isFinite(Number(raw))||Number(raw)<0||Object.hasOwn(categories,key)){ $('#cashflow-budget-state').textContent='请按“分类=非负金额”填写，每个分类只填一次。';return; }categories[key]=raw;
      }
      const button=form.querySelector('[type=submit]');button.disabled=true;
      try{await c.api('/api/transactions/budget',{method:'PUT',body:JSON.stringify({month:$('#cashflow-month').value,income:form.elements.income.value,total:form.elements.total.value,categories})});$('#cashflow-budget-state').textContent='预算已保存';await refresh();}
      catch(ex){$('#cashflow-budget-state').textContent=ex.message;}finally{button.disabled=false;}
    };
    window.refreshCashflowAnalysis=refresh;await refresh();
  };
})();
