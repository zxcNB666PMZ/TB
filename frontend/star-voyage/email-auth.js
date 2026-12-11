/* Email enrollment and administrator approval, for the internal company workspace. */
(() => {
  'use strict';
  async function request(path, data) {
    const r = await fetch(path, data ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)} : {});
    const d = await r.json();
    if (!r.ok) throw Error(typeof d.detail === 'string' ? d.detail : '请求失败，请检查填写内容');
    return d;
  }
  window.attachEmailAccountUI = mask => {
    const main = mask.querySelector('#fin-login-form');
    const actions = document.createElement('div');actions.className='email-account-actions';
    actions.innerHTML='<button type="button" data-email-mode="register">邮箱注册</button><button type="button" data-email-mode="reset">忘记密码</button>';
    main.append(actions);
    actions.onclick = async e => {
      const mode = e.target.dataset.emailMode;
      if (!mode) return;
      const isRegister = mode === 'register';
      const form = document.createElement('form');form.className='fin-login-card email-account-card';
      form.innerHTML=`<h1>${isRegister?'申请加入工作台':'找回密码'}</h1>
        <p>${isRegister?'使用本人邮箱验证，管理员审批后加入公司工作台。':'仅支持已通过邮箱验证并获批的账号；旧用户名账号请联系管理员。'}</p>
        <label>邮箱<input name="email" type="email" autocomplete="email" maxlength="254" required></label>
        <label>${isRegister?'设置密码':'新密码'}<input name="password" type="password" autocomplete="new-password" minlength="12" required></label>
        <small>至少 12 个字符，同时包含字母和数字。</small>
        <label>邮箱验证码<div class="email-code-row"><input name="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}" maxlength="6" required><button type="button" data-send-code>获取验证码</button></div></label>
        <p class="email-account-state" role="status" aria-live="polite"></p>
        <button type="submit">${isRegister?'验证邮箱并提交申请':'重置密码'}</button>
        <button type="button" data-email-back>返回登录</button>`;
      main.style.display='none';mask.append(form);
      const input = name => form.elements.namedItem(name);
      const state=form.querySelector('[role=status]'),send=form.querySelector('[data-send-code]'),submit=form.querySelector('[type=submit]');
      let timer, sentEmail='', sentPassword='', countdown=0, enabled=false;
      const message = (text,error=false) => {state.textContent=text;state.classList.toggle('error',error);};
      const back=()=>{clearInterval(timer);form.remove();main.style.display='';mask.querySelector('#fin-user').focus();};
      form.querySelector('[data-email-back]').onclick=back;
      send.disabled=true;
      try {
        const config=await request('/api/auth/config');enabled=config.email_enabled;send.disabled=!enabled;
        if(!enabled)message('邮箱服务尚未启用，请联系管理员。现有账号可返回登录。');
      }catch(ex){message(ex.message,true);}
      send.onclick=async()=>{
        if(!input('email').reportValidity())return;
        if(isRegister && (!input('password').reportValidity() || !/[A-Za-z]/.test(input('password').value) || !/[0-9]/.test(input('password').value)))return message('密码至少 12 个字符，需包含字母和数字。',true);
        send.disabled=true;submit.disabled=true;message('正在发送验证码…');
        try{
          const d=await request(`/api/auth/${mode}/code`,{email:input('email').value,password:isRegister?input('password').value:undefined});
          sentEmail=input('email').value.trim().toLowerCase();sentPassword=input('password').value;message(d.message);
          countdown=60;send.textContent='60 秒后重发';
          timer=setInterval(()=>{countdown--;send.textContent=countdown>0?`${countdown} 秒后重发`:'重新获取';if(countdown<=0){clearInterval(timer);send.disabled=!enabled;}},1000);
          input('code').focus();
        }catch(ex){message(ex.message,true);send.disabled=!enabled;}
        finally{submit.disabled=false;}
      };
      form.onsubmit=async e=>{
        e.preventDefault();
        if(input('email').value.trim().toLowerCase()!==sentEmail || (isRegister && input('password').value!==sentPassword))return message('邮箱或注册密码已变更，请重新获取验证码。',true);
        submit.disabled=true;send.disabled=true;
        try{
          const d=await request(`/api/auth/${mode}/verify`,{email:input('email').value,code:input('code').value,password:isRegister?undefined:input('password').value});
          clearInterval(timer);message(d.message);submit.hidden=true;send.disabled=true;
          form.querySelectorAll('input').forEach(i=>{i.value='';i.disabled=true;});
          mask.querySelector('#fin-user').value=sentEmail;
        }catch(ex){message(ex.message,true);submit.disabled=false;send.disabled=!enabled||countdown>0;}
      };
      input('email').focus();
    };
  };
  window.initEmailApprovals=async ({api,esc,me})=>{
    document.querySelector('#email-approvals')?.remove();
    if(me.role!=='管理员')return;
    const host=document.createElement('div');host.id='email-approvals';host.className='parity-panel';
    host.innerHTML='<div class="fin-head"><div><h2>邮箱注册审批</h2><p>批准后可访问本公司的财务数据，请核对申请人身份。</p></div><button type="button" data-refresh-approvals>刷新申请</button></div><p role="status" aria-live="polite"></p><div data-approval-rows></div>';
    document.querySelector('#users').prepend(host);
    const state=host.querySelector('[role=status]'),rows=host.querySelector('[data-approval-rows]');
    async function refresh(){
      try{
        const d=await api('/api/auth/registrations');
        const pending=d.rows.filter(r=>r.status==='pending');state.textContent=`待审批 ${pending.length} 人（最多显示最近 500 条申请）`;
        rows.innerHTML=pending.length?'<div class="fin-scroll"><table class="fin-table"><thead><tr><th>已验证邮箱</th><th>申请时间</th><th>授予角色</th><th>操作</th></tr></thead><tbody>'+pending.map((r,i)=>`<tr><td>${esc(r.email)}</td><td>${esc(new Date(r.requested_at).toLocaleString())}</td><td><select aria-label="${esc(r.email)} 的角色"><option>查看者</option><option>财务专员</option></select></td><td><button data-review="approve" data-index="${i}">批准</button> <button data-review="reject" data-index="${i}">拒绝</button></td></tr>`).join('')+'</tbody></table></div>':'<p>暂无待审批申请。新用户完成邮箱验证后会出现在这里。</p>';
        rows.onclick=async e=>{
          const b=e.target.closest('[data-review]');if(!b)return;
          const email=pending[Number(b.dataset.index)].email,role=b.closest('tr').querySelector('select').value;
          if(!confirm(`${b.dataset.review==='approve'?`批准 ${email} 以${role}身份加入公司工作台`:`拒绝 ${email} 的申请`}？`))return;
          rows.querySelectorAll('button').forEach(x=>x.disabled=true);
          try{const r=await api('/api/auth/registrations/review',{method:'POST',body:JSON.stringify({email,role,action:b.dataset.review})});await refresh();state.textContent=r.message+' '+state.textContent;}
          catch(ex){state.textContent=ex.message;rows.querySelectorAll('button').forEach(x=>x.disabled=false);}
        };
      }catch(ex){state.textContent=ex.message;}
    }
    host.querySelector('[data-refresh-approvals]').onclick=refresh;await refresh();
  };
})();
