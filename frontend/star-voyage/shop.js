window.mountShop=function(host,api,manager,admin){
  const shadow=host.attachShadow({mode:'open'});
  shadow.innerHTML='<link rel="stylesheet" href="./shop.css?v=ledger4"><div></div>';
  const app=Vue.createApp({
 template:`<header><nav><b class="logo">✦ 星屿数字商店</b><span></span>
<template v-if="!admin"><button @click="help='订单查询';open()">订单查询</button><button @click="help='购买帮助';open()">购买帮助</button></template>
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
<button v-if="!checkout.trial" @click="help='订单查询';selected=null;notice=''">已付款，去核验</button></div>
<button v-else disabled>暂未开售</button></template>
<template v-else><h2>{{help}}</h2><form v-if="help==='订单查询'" @submit.prevent="confirmPayment">
<label>爱发电订单号<input required v-model.trim="refNo" inputmode="numeric"></label>
<button :disabled="busy">核验付款并开通 VIP</button></form>
<p v-else>先生成付款绑定码，在爱发电下单时原样填写到留言。付款后返回商城「订单查询」，输入爱发电订单号，核验成功后开通会员。请勿向他人透露绑定码。</p>
</template><p role="status">{{notice}}</p></section></dialog>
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
<template v-else><h2>已核实收入 {{money(total)}}</h2><p>按已登记实付金额合计，扣除已标记全额退款的订单，未扣平台费用。请先在爱发电核实，每单登记一件。</p>
<form class="box" @submit.prevent="addSale"><label>爱发电订单号<input required v-model.trim="order.ref" pattern="[a-zA-Z0-9_\-]{3,80}"></label><label>商品<select required v-model="order.product"><option v-for="g in goods" :value="g.id">{{g.name}}</option></select></label><label>实付金额（元）<input required type="number" step=".01" min=".01" v-model="order.price"></label><button class="primary">登记已付款订单</button></form>
<div class="item" v-for="s in sales"><b>{{s.name}}</b><span>{{s.ref}} · {{s.created}} UTC</span><span>{{money(s.cents)}}</span><button v-if="!s.refunded" @click="refund(s)">标记已退款</button><span v-else>已退款</span></div></template></template></main>`,
 data:()=>({admin,manager,checkout:null,refNo:'',notice:'',paymentEnabled:false,days:{月卡:30,季卡:90,年卡:365},batch:{quantity:1},batches:[],ledger:[],bid:'',filter:'全部',ledgerVersion:0,busy:false,logged:manager,tab:'商品管理',q:'',cat:'全部',goods:[],sales:[],order:{},error:'',edit:null,selected:null,help:''}),
 computed:{
 tabs(){return ['商品管理','订单与收入','兑换码','兑换码台账']},
 used(){return this.ledger.filter(r=>r.redeemed).length},
 filtered(){return this.ledger.filter(r=>this.filter==='全部'||!!r.redeemed===(this.filter==='已兑换'))},
 featured(){return this.goods.find(g=>g.design==='年卡')||this.goods[0]},
 categories(){return ['全部',...new Set(this.goods.map(g=>g.category))]},
 shown(){return this.goods.filter(g=>(this.cat==='全部'||this.cat===g.category)&&g.name.toLowerCase().includes(this.q.trim().toLowerCase()))},
 total(){return this.sales.reduce((n,s)=>n+(s.refunded?0:s.cents),0)}
 },
 methods:{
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
      window.dispatchEvent(new Event('vip-updated'));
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
 refund(s){if(confirm('仅登记已完成的全额退款，不会向买家转账。确认？'))this.commit('refund/'+s.ref,{})}
 },mounted(){this.load()}
  });
  app.mount(shadow.querySelector('div'));
  return app;
};
