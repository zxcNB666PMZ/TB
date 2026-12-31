window.mountShop=function(host,api,manager,admin){
  const shadow=host.attachShadow({mode:'open'});
  shadow.innerHTML='<link rel="stylesheet" href="./shop.css?v=orders1"><div></div>';
  const app=Vue.createApp({
 template:`<header><nav><b class="logo">✦ 星屿数字商店</b><span></span>
<template v-if="!admin"><button @click="help='订单查询';open();myOrders()">订单查询</button><button @click="help='购买帮助';open()">购买帮助</button></template>
<button v-if="manager" @click="switchView(!admin)">{{admin?'预览商店':'商城管理'}}</button></nav></header>
<main v-if="!admin">
<section v-if="featured" class="hero"><div><small>本期精选　/　{{featured.category}}</small><h1>{{featured.name}}</h1><p>{{featured.description}}</p><button class="primary" @click="detail(featured)">查看详情　↗</button></div>
<div class="orbit"><div class="pass" :data-d="featured.design"><b>✦　星屿</b><strong>{{mark(featured)}}</strong><span>{{featured.category}}　 /　{{featured.design}}</span></div></div></section>
<div class="row"><h2>全部商品</h2><input type="search" v-model="q" placeholder="搜索商品" aria-label="搜索商品"></div>
<div class="tabs"><button v-for="c in categories" :aria-pressed="c===cat" @click="cat=c">{{c}}</button></div>
<div class="grid"><button class="card" v-for="g in shown" :key="g.id" @click="detail(g)">
<div class="art" :data-d="g.design"><span>✦　{{g.category}}</span><strong>{{mark(g)}}</strong><em>{{g.design}}</em></div>
<div class="line"><b>{{g.name}}</b><span>↗</span></div><div class="line"><strong>{{money(g.cents)}}</strong><small>{{g.available?'前往爱发电购买':'暂未开售'}}</small></div></button></div>
<p v-if="!shown.length">{{error||'没有符合条件的商品'}} <button @click="q='';cat='全部';load()">重新查看全部</button></p>
<footer>星屿数字商店　 /　 VIP 付款由爱发电处理</footer>
<dialog ref="dialog" @click.self="$refs.dialog.close()"><section><button class="close" aria-label="关闭" @click="$refs.dialog.close()">×</button>
<template v-if="selected"><h2>{{selected.name}}</h2><p>{{selected.description}}</p><p v-if="selected.category==='会员卡'">仅限已有财务工作台账号使用。VIP 月报需流水权限，不含账号审批或管理权限。</p><h2>{{money(selected.cents)}}</h2>
<button v-if="selected.available&&!checkout" :disabled="busy" @click="startPayment">生成付款绑定码</button>
<div v-else-if="checkout">
<p>本次开通 {{checkout.days}} 天，实付 {{money(checkout.cents)}}。复制下方绑定码，粘贴到爱发电的订单留言中。仅选对应方案的 1 份，不要加价、使用兑换码或重复付款。</p>
<input readonly :value="checkout.memo" aria-label="付款绑定码" @focus="$event.target.select()">
<a class="primary" :href="checkout.url" target="_blank" rel="noopener noreferrer">前往爱发电付款 ↗</a>
<p v-if="checkout.trial">仅限一次真实付款。支付后请返回「订单查询」，输入爱发电订单号核验。未到账不要重复支付。</p>
<p v-else>付款后务必返回商城，点击「订单查询」，输入爱发电订单号核验。漏填留言请联系管理员，勿重复付款。</p>
<button v-if="!checkout.trial" @click="help='订单查询';selected=null;notice='';myOrders()">已付款，去核验</button></div>
<button v-else disabled>暂未开售</button></template>
<template v-else><h2>{{help}}</h2><template v-if="help==='订单查询'"><form @submit.prevent="confirmPayment">
<label>爱发电订单号<input required v-model.trim="refNo" inputmode="numeric"></label>
<button :disabled="busy">核验付款并开通 VIP</button></form>
<p role="status">{{notice}}</p><h3>我的订单 · 最近 30 笔</h3><p>{{personalMsg}}</p>
<div v-for="s in personal" :key="s.ref" style="border-top:1px solid #d8e4f2;padding:12px 0;overflow-wrap:anywhere">
<b>{{s.name}}　{{money(s.cents)}} · {{paymentState(s)}}</b><br>{{s.ref}}<br>
<small>核验时间 {{beijing(s.booked)}}（北京）</small></div></template>
<p v-else>先生成付款绑定码，在爱发电下单时原样填写到留言。付款后返回商城「订单查询」，输入爱发电订单号，核验成功后开通会员。请勿向他人透露绑定码。</p>
</template><p v-if="selected" role="status">{{notice}}</p></section></dialog>
</main>
<main v-if="admin"><h1>商店管理</h1><p role="alert">{{error}}</p><p>{{paymentEnabled==='trial'?'仅 admin 可核验一笔 5 元月卡，未公开发售':paymentEnabled?'爱发电已启用，需核对方案和售价':'爱发电未启用'}}</p>
<template v-if="logged"><div class="tabs"><button v-for="t in tabs" :aria-pressed="tab===t" @click="tab=t;error='';edit=null;load()">{{t}}</button></div>
<template v-if="tab==='兑换码台账'">
<h2>兑换码台账</h2>
<div class="row" style="flex-wrap:wrap">
<select aria-label="发码批次" style="max-width:100%" v-model="bid" @change="readLedger">
<option v-for="b in batches" :value="b.id">{{b.title}} · {{beijing(b.created+'Z')}} · {{b.id.slice(0,8)}}</option></select>
<select aria-label="兑换状态" v-model="filter"><option>全部</option><option>已兑换</option><option>未兑换</option></select>
<button @click="load">刷新</button></div>
<p v-if="!batches.length">暂无发码批次</p>
<template v-else>
<p>共 {{ledger.length}} 枚　已兑换 {{used}} 枚　未兑换 {{ledger.length-used}} 枚</p>
<p>行号对应本批次导出的 TXT 文件，时间均为北京时间。</p>
<div style="overflow:auto;max-height:54vh"><table class="codes">
<thead><tr><th>导出行号</th><th>状态</th><th>兑换账号</th><th>兑换时间</th><th>本次兑换后到期时间</th></tr></thead>
<tbody><tr v-for="r in filtered" :key="r.line"><td>{{r.line}}</td>
<td><strong :style="{color:r.redeemed?'#12684e':'#775217'}">{{r.redeemed?'已兑换':'未兑换'}}</strong></td>
<td>{{r.redeemed?(r.username||'账号已删除'):'—'}}</td><td>{{beijing(r.redeemed)}}</td><td>{{beijing(r.expires)}}</td></tr></tbody></table></div>
<p v-if="!filtered.length&&!error">没有符合条件的兑换码</p>
</template></template>
<template v-else-if="tab==='兑换码'"><form class="box" @submit.prevent="issue">
<label>选择会员商品<select required v-model="batch.product"><option v-for="g in goods.filter(g=>g.category==='会员卡')" :value="g.id">{{g.name}} · {{days[g.design]}} 天</option></select></label>
<label>数量（1 至 500）<input required type="number" min="1" max="500" v-model="batch.quantity"></label><button class="primary" :disabled="busy">生成兑换码</button></form>
<p>每行一枚兑换码。请勿将同一批次重复导入爱发电。</p>
<div class="item" v-for="b in batches"><b>{{b.title}} · {{b.days}} 天 × {{b.quantity}}</b><span>{{b.actor}} · {{b.created}} UTC · {{b.id.slice(0,8)}}</span><button @click="download(b)">{{b.downloads?'再次导出':'导出 TXT'}}</button></div></template>
<template v-else-if="tab==='商品管理'">
<form v-if="edit" class="box" @submit.prevent="save"><h2>{{edit.id?'编辑商品':'新增商品'}}</h2>
<label>名称<input v-model.trim="edit.name" required maxlength="60"></label><label>分类<input v-model.trim="edit.category" required maxlength="20"></label>
<label>售价（元）<input type="number" min=".01" step=".01" v-model="edit.price" required></label><label>可售库存（手动核对）<input type="number" min="0" v-model="edit.stock" required></label>
<label>商品封面<select v-model="edit.design"><option v-for="d in ['月卡','季卡','年卡','表格','工具']">{{d}}</option></select></label>
<label>爱发电创作者或方案链接<input type="url" v-model.trim="edit.url" placeholder="https://afdian.com/a/..."></label>
<label>爱发电方案 ID（plan_id）<input v-model.trim="edit.plan_id" placeholder="仅支持固定金额会员方案"></label>
<label>商品介绍<textarea v-model.trim="edit.description" required maxlength="800"></textarea></label>
<label><input type="checkbox" v-model="edit.visible"> 在商城展示</label><div><button class="primary">保存商品</button> <button type="button" @click="edit=null">取消</button></div></form>
<template v-else><button class="primary" @click="edit={category:'办公模板',stock:0,visible:false,url:'',design:'表格'}">新增商品</button>
<div class="item" v-for="g in goods"><b>{{g.name}}</b><span>{{money(g.cents)}}　库存 {{g.stock}}</span><span>{{!g.visible?'已下架':paymentEnabled&&g.stock&&g.url&&g.plan_id&&g.category==='会员卡'&&days[g.design]?'可购买':'仅展示'}}</span><button @click="edit={...g,visible:!!g.visible,price:g.cents/100}">编辑</button></div></template></template>
<section v-else class="orders">
<div class="balance">
<div><span>扣除退款后 · 未扣平台费用</span><strong>{{money(gross-returns)}}</strong></div>
<dl><dt>实付合计 · {{matches.length}} 笔</dt><dd>{{money(gross)}}</dd>
<dt>已退款 · {{refunds.length}} 笔</dt><dd>− {{money(returns)}}</dd></dl>
</div>
<p>按筛选范围汇总，时间为北京时间。实际结算及提现请查看 <a href="https://afdian.com/dashboard/stats" target="_blank" rel="noopener noreferrer">爱发电管理面板 ↗</a></p>
<div class="filters">
<input type="search" aria-label="搜索订单" placeholder="订单号、账号或商品" v-model.trim="query">
<input type="month" aria-label="登记月份" title="登记月份" v-model="month">
<select aria-label="订单来源" v-model="source"><option value="">全部来源</option><option>爱发电核验</option><option>手工登记</option></select>
<select aria-label="退款状态" v-model="state"><option value="">全部状态</option><option>已收款</option><option>已退款</option></select>
<button @click="resetOrders">清空筛选</button><button @click="load">刷新</button>
<button class="primary" :disabled="!matches.length" @click="exportOrders">导出 CSV</button>
</div>
<div class="sheet" v-if="matches.length"><table class="codes">
<thead><tr><th>商品 / 订单号</th><th>绑定账号 / 来源</th><th>登记时间</th><th>实付</th><th>状态</th><th>操作</th></tr></thead>
<tbody><template v-for="s in matches.slice((pageNo-1)*15,pageNo*15)" :key="s.ref">
<tr><td><b>{{s.name}}</b><small>{{s.ref}}</small></td>
<td>{{account(s)}}<small>{{channel(s)}}</small></td><td>{{beijing(s.booked)}}</td><td>{{money(s.cents)}}</td>
<td :class="s.refunded?'returned':'received'">{{paymentState(s)}}</td>
<td><button @click="expanded=expanded===s.ref?'':s.ref" :aria-expanded="expanded===s.ref">{{expanded===s.ref?'收起':'详情'}}</button></td></tr>
<tr v-if="expanded===s.ref"><td colspan="6"><div class="order-detail">
<span v-if="s.verified">开通 {{s.days}} 天，本次开通后到期时间：{{beijing(s.expires)}}</span><span v-else>手工登记仅记账，不开通会员。</span>
<button @click="copyRef(s.ref)">复制订单号</button>
<button v-if="!s.refunded" class="returned" @click="refund(s)">标记已退款</button>
<span v-else>已记录全额退款，不自动撤销会员。</span></div></td></tr>
</template></tbody></table></div>
<p v-else>{{sales.length?'没有符合筛选条件的订单。请清空筛选或更换月份。':'暂无已登记订单。生成绑定码不会计入收入。'}}</p>
<div class="filters"><span role="status">{{orderNotice}}</span><span style="margin-left:auto">共 {{matches.length}} 笔 · {{pageNo}} / {{pages}} 页</span>
<button :disabled="pageNo<=1" @click="pageNo--">上一页</button><button :disabled="pageNo>=pages" @click="pageNo++">下一页</button></div>
<details><summary>手工登记已收款订单</summary><p>仅用于已核对的线下记录，会扣减库存，不开通会员。待核验的爱发电订单请让买家在「订单查询」核验，避免重复登记。</p>
<form class="box" @submit.prevent="addSale"><label>外部订单号<input required v-model.trim="order.ref" pattern="[-a-zA-Z0-9_]{3,80}"></label><label>商品<select required v-model="order.product"><option v-for="g in goods" :value="g.id">{{g.name}}</option></select></label><label>实付金额（元）<input required type="number" step=".01" min=".01" v-model="order.price"></label><button class="primary">登记已付款订单</button></form>
</details></section></template></main>`,
 data:()=>({admin,manager,checkout:null,refNo:'',notice:'',paymentEnabled:false,days:{月卡:30,季卡:90,年卡:365},batch:{quantity:1},batches:[],ledger:[],bid:'',filter:'全部',ledgerVersion:0,busy:false,logged:manager,tab:'商品管理',q:'',cat:'全部',goods:[],sales:[],personal:[],personalMsg:'',query:'',month:'',source:'',state:'',pageNo:1,expanded:'',orderNotice:'',order:{},error:'',edit:null,selected:null,help:''}),
 computed:{
 tabs(){return ['商品管理','订单与收入','兑换码','兑换码台账']},
 used(){return this.ledger.filter(r=>r.redeemed).length},
 filtered(){return this.ledger.filter(r=>this.filter==='全部'||!!r.redeemed===(this.filter==='已兑换'))},
 featured(){return this.goods.find(g=>g.design==='年卡')||this.goods[0]},
 categories(){return ['全部',...new Set(this.goods.map(g=>g.category))]},
 shown(){return this.goods.filter(g=>(this.cat==='全部'||this.cat===g.category)&&g.name.toLowerCase().includes(this.q.trim().toLowerCase()))},
 matches(){
   const q=this.query.toLowerCase();
   return this.sales.filter(s=>(!q||[s.ref,s.username,s.name].some(v=>String(v||'').toLowerCase().includes(q)))&&
     (!this.source||this.source===this.channel(s))&&(!this.state||this.state===this.paymentState(s))&&
     (!this.month||new Date(Date.parse(s.booked)+28800000).toISOString().slice(0,7)===this.month));
 },
 pages(){return Math.max(1,Math.ceil(this.matches.length/15))},
 gross(){return this.matches.reduce((n,s)=>n+s.cents,0)},
 refunds(){return this.matches.filter(s=>s.refunded)},
 returns(){return this.refunds.reduce((n,s)=>n+s.cents,0)}
 },
 watch:{matches(){this.pageNo=1;this.expanded='';this.orderNotice=''}},
 methods:{
 account(s){return s.verified?s.username||'账号已删除':'未绑定'},
 channel(s){return s.verified?'爱发电核验':'手工登记'},
 paymentState(s){return s.refunded?'已退款':'已收款'},
 resetOrders(){this.query=this.month=this.source=this.state=''},
 async copyRef(ref){
   try{await navigator.clipboard.writeText(ref);this.orderNotice='订单号已复制'}
   catch{this.orderNotice='请选中订单号手动复制'}
 },
 exportOrders(){
   const rows=[['订单号','商品','绑定账号','来源','登记时间（北京）','实付（元）','退款（元）','状态','开通天数','本次到期时间（北京）']];
   for(const s of this.matches)rows.push(["'"+s.ref,s.name,this.account(s),this.channel(s),this.beijing(s.booked),
     (s.cents/100).toFixed(2),(s.refunded?s.cents/100:0).toFixed(2),this.paymentState(s),s.days||'',this.beijing(s.expires)]);
   const quote=v=>'"'+String(v).replace(/^[\s]*[=+@-]/,m=>"'"+m).replaceAll('"','""')+'"';
   const blob=new Blob(['\ufeff'+rows.map(row=>row.map(quote).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'});
   const a=document.createElement('a');
   a.href=URL.createObjectURL(blob);a.download='商城订单-'+(this.month||'全部月份')+'.csv';a.click();
   setTimeout(()=>URL.revokeObjectURL(a.href),30000);
 },
 async myOrders(){
   this.personalMsg='正在查询…';
   try{this.personal=await this.api('/orders');this.personalMsg=this.personal.length?'':'暂无已核验订单'}
   catch(e){this.personalMsg=e.message}
 },
 beijing(v){return v?new Date(v).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}):'—'},
 async readLedger(){
   const version=++this.ledgerVersion;
   this.ledger=[];this.error='';
   if(!this.bid)return;
   try{
     const rows=await this.api('/batches/'+encodeURIComponent(this.bid)+'/ledger');
     if(version===this.ledgerVersion)this.ledger=rows;
   }catch(e){if(version===this.ledgerVersion)this.error=e.message}
 },
 money:n=>'¥'+(n/100).toFixed(2),mark:g=>({'表格':'XLSX','工具':'TOOL'}[g.design]||'VIP'),
 async startPayment(){
    this.busy=true;
    const selected=this.selected;
    try{
      const result=await this.api('/checkout/'+selected.id,{});
      if(this.selected===selected)this.checkout=result;
    }catch(e){this.notice=e.message}finally{this.busy=false}
 },
 async confirmPayment(){
    this.busy=true;
    try{
      const result=await this.api('/confirm',{ref:this.refNo});
      window.dispatchEvent(new Event('vip-updated'));this.myOrders();
      this.notice='已核验，会员有效期至 '+new Date(result.expires).toLocaleString();
    }catch(e){this.notice=e.message}finally{this.busy=false}
 },
 open(){this.notice='';this.checkout=null;this.selected=null;this.$refs.dialog.showModal()},detail(g){this.open();this.selected=g},
 api(url,data){return api('/api/shop'+url,data?{method:'POST',body:JSON.stringify(data)}:{})},
 switchView(next){
    if(next&&!this.manager)return;
    this.admin=next;
    this.tab='商品管理';
    this.edit=null;
    this.goods=[];
    this.load();
 },
 async load(){
    const request=this.request=(this.request||0)+1;
    this.error='';
    try{
      if(!this.admin){
        const products=await this.api('/products');
        if(this.request===request)this.goods=products;
      }else{
        const d=await this.api('/manage');
        if(this.request!==request)return;
        this.paymentEnabled=d.trial?'trial':d.payment_enabled;this.goods=d.goods;
        this.sales=d.sales;
        if(this.tab.startsWith('兑换码')){
          const batches=await this.api('/batches');
          if(this.request!==request)return;
          this.batches=batches;
          if(this.tab==='兑换码台账'){
            if(!batches.some(b=>b.id===this.bid))this.bid=batches[0]?.id||'';
            await this.readLedger();
          }
        }
      }
    }catch(e){this.error=e.message}
 },
 async issue(){if(this.busy||!confirm('确认生成 '+this.batch.quantity+' 枚可用兑换码？'))return;this.busy=true;try{await this.api('/batches',this.batch);await this.load()}catch(e){this.error=e.message}finally{this.busy=false}},
 async download(b){
    try{
      const result=await this.api('/batches/'+b.id+'/export',{});
      const a=document.createElement('a');
      a.href=URL.createObjectURL(new Blob([result.codes],{type:'text/plain'}));
      a.download='VIP-'+b.days+'d-'+b.id+'.txt';
      a.click();
      setTimeout(()=>URL.revokeObjectURL(a.href),30000);
      await this.load();
    }catch(e){this.error=e.message}
 },
 async commit(url,data){try{await this.api('/manage/'+url,data);this.edit=null;this.order={};await this.load()}catch(e){this.error=e.message;window.scrollTo(0,0)}},
 save(){this.commit('products',{...this.edit,cents:Math.round(this.edit.price*100)})},
 addSale(){this.commit('sales',{...this.order,cents:Math.round(this.order.price*100)})},
 refund(s){if(confirm('订单 '+s.ref+'，金额 '+this.money(s.cents)+'。仅记录已完成的全额退款，不转账、不撤销会员。确认已退款？'))this.commit('refund/'+s.ref,{})}
 },mounted(){this.load()}
  });
  app.mount(shadow.querySelector('div'));
  return app;
};
