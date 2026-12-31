window.openVip=async function(api,me,esc,money){
  const dialog=document.createElement('dialog');
  dialog.style.cssText='width:min(94vw,580px);max-height:86vh;overflow:auto;padding:24px;border:0;border-radius:20px;color:#183257;background:#f7faff;box-shadow:0 12px 62px #132d5555';
  dialog.innerHTML=`<style>
    dialog.vip-center::backdrop{background:#14274999}
    .vip-center :is(button,input,textarea){font:inherit;border:1px solid #b2c4dc;padding:9px;border-radius:9px;color:#183257;background:white;max-width:100%}
    .vip-center button{cursor:pointer;background:#204b8a;color:white}
    .vip-center p,.vip-center h2{margin:12px 0;color:inherit}
    .vip-center details{margin:16px 0}
    .vip-center summary{cursor:pointer}
    .vip-center pre{white-space:pre-wrap;font:inherit;line-height:1.7;overflow-wrap:anywhere}
    .vip-center #benefit table{width:100%;font-size:14px;font-variant-numeric:tabular-nums;border-collapse:collapse}
    .vip-center #benefit :is(th,td){padding:8px 4px;text-align:right;white-space:nowrap;border-bottom:1px solid #d8e4f2}
    .vip-center #benefit tr>:first-child{text-align:left}
    .vip-center #benefit tbody tr:last-child{background:#e4effb;font-weight:600}
    </style><button style="float:right" aria-label="关闭会员中心">关闭</button><h2>VIP 会员中心</h2>
    <p>${esc(me.username)} · ${esc(me.role)}</p><p id="level">正在查询…</p>
    <p>月卡 30 天，季卡 90 天，年卡 365 天。续费从当前有效期末累加，已到期则从现在起算。</p>
    <form><label>兑换到当前账号<textarea style="width:100%;box-sizing:border-box;resize:vertical" required maxlength="160" rows="3" autocomplete="off" placeholder="粘贴完整的 VIP1- 兑换码"></textarea></label>
    <button>确认兑换</button></form><p role="status"></p><div id="benefit"></div><details><summary>最近兑换记录</summary><div id="records"></div></details>`;
  dialog.className='vip-center';
  document.body.append(dialog);
  const find=q=>dialog.querySelector(q);
  find('button').onclick=()=>dialog.close();
  dialog.onclose=()=>dialog.remove();
  dialog.showModal();
  const time=t=>new Date(t).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
  const msg=find('[role=status]');
  async function refresh(){
    const state=await api('/api/vip');
    find('#level').textContent=(state.active?'VIP 会员':'免费会员')+(state.expires?' · '+time(state.expires)+(state.active?' 到期':' 已到期')+'（北京时间）':'');
    find('#records').textContent=state.history.map(h=>time(h.redeemed)+'　+'+h.days+' 天').join(' / ')||'暂无兑换记录';
    const box=find('#benefit');
    box.textContent='VIP 权益：月度收支对比、分类支出变动、半年收支表及报告下载（需已有流水权限）。';
    if(!state.active||!me.pages.includes('流水智能分类'))return;
    const m=new Date(Date.now()+28800000).toISOString().slice(0,7);
    box.innerHTML=`<h3>VIP 月度收支报告</h3><input aria-label="报告月份" type="month" value="${m}"> <button>生成报告</button><pre aria-live="polite"></pre><div class="history" style="overflow:auto"></div><a hidden>下载报告 TXT</a>`;
    box.querySelector('button').onclick=async()=>{
      const pre=box.querySelector('pre'),a=box.querySelector('a');
      const history=box.querySelector('.history'),btn=box.querySelector('button'),input=box.querySelector('input');
      btn.disabled=input.disabled=true;
      history.replaceChildren();a.hidden=true;pre.textContent='正在生成…';
      try{
        const r=await api('/api/vip/monthly?month='+encodeURIComponent(box.querySelector('input').value));
        const x=r.current;
        const lines=[r.month+' 月度收支报告',x.count?x.count+' 笔 · 收入 '+money(x.income)+' · 支出 '+money(x.expense)+' · 结余 '+money(x.net):'本月暂无有效流水，请检查导入范围。'];
        const signed=n=>n===0?'持平':(n>0?'增加 ':'减少 ')+money(Math.abs(n));
        if(r.comparison){
          const {delta,changes}=r.comparison;
          lines.push('','与上月相比','收入'+signed(delta.income)+'，支出'+signed(delta.expense)+'，结余'+signed(delta.net));
          for(const [label,sign] of [['支出增加最多的分类',1],['支出减少最多的分类',-1]]){
            const top=changes.filter(c=>sign*c.delta>0).slice(0,3);
            if(top.length)lines.push('',label,...top.map(c=>c.name+'　'+signed(c.delta)));
          }
        }else lines.push('本月或上月缺少有效流水，无法比较。');
        if(r.categories.length)lines.push('','本月支出占比',...r.categories.map(k=>k.name+'　'+money(k.amount)+'　'+k.percent+'%'));
        lines.push('',r.scope);
        pre.textContent=lines.join('\n');
        const rows=r.half_year.map(t=>t.count?[t.month,money(t.income),money(t.expense),money(t.net)]:[t.month,'无流水','—','—']);
        history.innerHTML='<table><caption>近半年收支</caption><thead><tr><th>月份</th><th>收入</th><th>支出</th><th>结余</th></tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(v=>'<td>'+esc(v)+'</td>').join('')+'</tr>').join('')+'</tbody></table>';
        lines.push('','近半年收支','月份　收入　支出　结余',...rows.map(row=>row.join('　')),'','历史月度结余',...r.trend.map(t=>t.month+'　'+(t.count?money(t.net):'无流水')));
        a.href='data:text/plain;charset=utf-8,'+encodeURIComponent(lines.join('\n'));a.download=r.month+'-收支报告.txt';a.hidden=false;a.style.color='#204b8a';
      }catch(e){pre.textContent=e.message}finally{btn.disabled=input.disabled=false}
    };
  }
  find('form').onsubmit=async e=>{
    e.preventDefault();
    const btn=find('form button');if(btn.disabled)return;
    btn.disabled=true;
    try{
      const r=await api('/api/vip/redeem',{method:'POST',body:JSON.stringify({code:find('textarea').value.trim()})});
      window.dispatchEvent(new Event('vip-updated'));
      find('textarea').value='';msg.textContent='已增加 '+r.days+' 天，有效期至 '+time(r.expires);
      await refresh();
    }catch(e){msg.textContent=e.message}finally{btn.disabled=false}
  };
  try{await refresh()}catch(e){find('#level').textContent=e.message}
}
