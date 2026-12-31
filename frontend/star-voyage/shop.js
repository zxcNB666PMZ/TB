window.mountShop=function(host,api,manager,admin){
  const shadow=host.attachShadow({mode:'open'});
  shadow.innerHTML='<link rel="stylesheet" href="./shop.css?v=3"><div></div>';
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
<div class="line"><b>{{g.name}}</b><span>↗</span></div><div class="line"><strong>{{money(g.cents)}}</strong><small>{{g.available?'前往云猫购买':'暂未开售'}}</small></div></button></div>
<p v-if="!shown.length">{{error||'没有符合条件的商品'}} <button @click="q='';cat='全部';load()">重新查看全部</button></p>
<footer>星屿数字商店　 /　 数字商品由云猫寄售交付</footer>
<dialog ref="dialog" @click.self="$refs.dialog.close()"><section><button class="close" aria-label="关闭" @click="$refs.dialog.close()">×</button>
<template v-if="selected"><h2>{{selected.name}}</h2><p>{{selected.description}}</p><p v-if="selected.category==='会员卡'">仅限已有财务工作台账号使用。VIP 月报需流水权限，不含账号审批或管理权限。</p><h2>{{money(selected.cents)}}</h2><p>在云猫寄售核对商品与实付金额，付款后请保存订单号和发货内容。</p>
<a v-if="selected.available" class="primary" :href="selected.url" target="_blank" rel="noopener noreferrer">前往云猫购买 ↗</a><button v-else disabled>暂未开售</button></template>
<template v-else><h2>{{help}}</h2><p v-if="help==='订单查询'">打开云猫寄售，选择顶部的「订单查询/投诉」，按下单时留存的信息查询。售后请提供订单号，不要公开卡密。</p>
<template v-else><h3>购买与发货</h3><p>登录商城后在商品详情点击「前往云猫购买」，在云猫完成支付并领取发货内容。未收到商品可在云猫订单页申请售后。</p><h3>会员兑换</h3><p>登录已获批准的财务工作台账号，打开「会员中心」，粘贴完整兑换码。月度收支报告需已有流水权限。</p></template>
<a class="primary" href="https://catfk.com/" target="_blank" rel="noopener noreferrer">打开云猫寄售 ↗</a></template></section></dialog>
</main>
<main v-if="admin"><h1>商店管理</h1><p role="alert">{{error}}</p>
<template v-if="logged"><div class="tabs"><button v-for="t in tabs" :aria-pressed="tab===t" @click="tab=t;error='';edit=null;load()">{{t}}</button></div>
<template v-if="tab==='兑换码'"><form class="box" @submit.prevent="issue">
<label>选择会员商品<select required v-model="batch.product"><option v-for="g in goods.filter(g=>g.category==='会员卡')" :value="g.id">{{g.name}} · {{days[g.design]}} 天</option></select></label>
<label>数量（1 至 500）<input required type="number" min="1" max="500" v-model="batch.quantity"></label><button class="primary" :disabled="busy">生成兑换码</button></form>
<p>每行一枚兑换码。请勿将同一批次重复导入云猫。</p>
<div class="item" v-for="b in batches"><b>{{b.title}} · {{b.days}} 天 × {{b.quantity}}</b><span>{{b.actor}} · {{b.created}} UTC · {{b.id.slice(0,8)}}</span><button @click="download(b)">{{b.downloads?'再次导出':'导出 TXT'}}</button></div></template>
<template v-else-if="tab==='商品管理'">
<form v-if="edit" class="box" @submit.prevent="save"><h2>{{edit.id?'编辑商品':'新增商品'}}</h2>
<label>名称<input v-model.trim="edit.name" required maxlength="60"></label><label>分类<input v-model.trim="edit.category" required maxlength="20"></label>
<label>售价（元）<input type="number" min=".01" step=".01" v-model="edit.price" required></label><label>可售库存（手动核对）<input type="number" min="0" v-model="edit.stock" required></label>
<label>商品封面<select v-model="edit.design"><option v-for="d in ['月卡','季卡','年卡','表格','工具']">{{d}}</option></select></label>
<label>云猫买家商品链接<input type="url" v-model.trim="edit.url" placeholder="留空仅展示"></label>
<label>商品介绍<textarea v-model.trim="edit.description" required maxlength="800"></textarea></label>
<label><input type="checkbox" v-model="edit.visible"> 在商城展示</label><div><button class="primary">保存商品</button> <button type="button" @click="edit=null">取消</button></div></form>
<template v-else><button class="primary" @click="edit={category:'办公模板',stock:0,visible:false,url:'',design:'表格'}">新增商品</button>
<div class="item" v-for="g in goods"><b>{{g.name}}</b><span>{{money(g.cents)}}　库存 {{g.stock}}</span><span>{{!g.visible?'已下架':g.stock&&g.url?'可购买':'仅展示'}}</span><button @click="edit={...g,visible:!!g.visible,price:g.cents/100}">编辑</button></div></template></template>
<template v-else><h2>已核实收入 {{money(total)}}</h2><p>按已登记实付金额合计，扣除已标记全额退款的订单，未扣平台费用。请先在云猫核实，每单登记一件。</p>
<form class="box" @submit.prevent="addSale"><label>云猫订单号<input required v-model.trim="order.ref" pattern="[a-zA-Z0-9_\-]{3,80}"></label><label>商品<select required v-model="order.product"><option v-for="g in goods" :value="g.id">{{g.name}}</option></select></label><label>实付金额（元）<input required type="number" step=".01" min=".01" v-model="order.price"></label><button class="primary">登记已付款订单</button></form>
<div class="item" v-for="s in sales"><b>{{s.name}}</b><span>{{s.ref}} · {{s.created}} UTC</span><span>{{money(s.cents)}}</span><button v-if="!s.refunded" @click="refund(s)">标记已退款</button><span v-else>已退款</span></div></template></template></main>`,
 data:()=>({admin,manager,days:{月卡:30,季卡:90,年卡:365},batch:{quantity:1},batches:[],busy:false,logged:manager,tab:'商品管理',q:'',cat:'全部',goods:[],sales:[],order:{},error:'',edit:null,selected:null,help:''}),
 computed:{
 tabs(){return ['商品管理','订单与收入','兑换码']},
 featured(){return this.goods.find(g=>g.design==='年卡')||this.goods[0]},
 categories(){return ['全部',...new Set(this.goods.map(g=>g.category))]},
 shown(){return this.goods.filter(g=>(this.cat==='全部'||this.cat===g.category)&&g.name.toLowerCase().includes(this.q.trim().toLowerCase()))},
 total(){return this.sales.reduce((n,s)=>n+(s.refunded?0:s.cents),0)}
 },
 methods:{
 money:n=>'¥'+(n/100).toFixed(2),mark:g=>({'表格':'XLSX','工具':'TOOL'}[g.design]||'VIP'),
 open(){this.selected=null;this.$refs.dialog.showModal()},detail(g){this.open();this.selected=g},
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
        this.goods=d.goods;
        this.sales=d.sales;
        if(this.tab==='兑换码')this.batches=await this.api('/batches');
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
