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
    .vip-center pre{white-space:pre-wrap;font:14px/1.8 inherit}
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
    box.textContent='VIP 权益：月度收支报告及下载（需已有流水权限）。';
    if(!state.active||!me.pages.includes('流水智能分类'))return;
    const m=new Date(Date.now()+28800000).toISOString().slice(0,7);
    box.innerHTML=`<h3>VIP 月度收支报告</h3><input aria-label="报告月份" type="month" value="${m}"> <button>生成报告</button><pre></pre><a hidden>下载报告 TXT</a>`;
    box.querySelector('button').onclick=async()=>{
      const pre=box.querySelector('pre'),a=box.querySelector('a');
      a.hidden=true;pre.textContent='正在生成…';
      try{
        const r=await api('/api/vip/monthly?month='+encodeURIComponent(box.querySelector('input').value));
        const x=r.current;
        pre.textContent=[r.month+' 月度收支报告',x.count+' 笔 · 收入 '+money(x.income)+' · 支出 '+money(x.expense),'结余 '+money(x.net),'支出分类',...r.categories.map(k=>k.name+'　'+money(k.amount)+'　'+k.percent+'%'),'近月结余',...r.trend.map(t=>t.month+'　'+money(t.net)),r.scope].join('\n');
        a.href='data:text/plain;charset=utf-8,'+encodeURIComponent(pre.textContent);a.download=r.month+'-收支报告.txt';a.hidden=false;a.style.color='#204b8a';
      }catch(e){pre.textContent=e.message}
    };
  }
  find('form').onsubmit=async e=>{
    e.preventDefault();
    const btn=find('form button');if(btn.disabled)return;
    btn.disabled=true;
    try{
      const r=await api('/api/vip/redeem',{method:'POST',body:JSON.stringify({code:find('textarea').value.trim()})});
      find('textarea').value='';msg.textContent='已增加 '+r.days+' 天，有效期至 '+time(r.expires);
      await refresh();
    }catch(e){msg.textContent=e.message}finally{btn.disabled=false}
  };
  try{await refresh()}catch(e){find('#level').textContent=e.message}
}
