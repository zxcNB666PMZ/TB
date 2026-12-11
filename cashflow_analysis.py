from collections import defaultdict
from datetime import datetime
from decimal import Decimal,InvalidOperation
from zoneinfo import ZoneInfo
import re
from fastapi import Depends,HTTPException
from psycopg2.extras import RealDictCursor,Json
import db,statement_templates

def ensure_schema():
    with db.get_conn() as conn,conn.cursor() as cur:
        cur.execute('''CREATE TABLE IF NOT EXISTS api_monthly_budgets(
          month text PRIMARY KEY,income numeric NOT NULL,total numeric NOT NULL,
          categories jsonb NOT NULL,updated_by text NOT NULL,updated_at timestamptz DEFAULT now())''')

def month_value(value):
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])',value):raise HTTPException(400,'月份格式应为 YYYY-MM')
    return value

def analyze(rows,selected):
    categories=defaultdict(Decimal);monthly={};excluded=defaultdict(int);selected_count=0
    for row in rows:
        direction=row.get('收/支');raw=str(row.get('交易时间') or '')
        try:
            value=Decimal(str(row.get('金额') or 0))
            if not value.is_finite() or value<0:raise ValueError()
        except (ValueError,InvalidOperation):excluded['异常金额']+=1;continue
        try:parsed=datetime.fromisoformat(raw.replace('/','-'));month=parsed.strftime('%Y-%m')
        except ValueError:excluded['缺少或无效交易时间']+=1;continue
        if direction not in ('收入','支出'):excluded['中性交易或未标注收支']+=1;continue
        bucket=monthly.setdefault(month,{'month':month,'income':Decimal(0),'expense':Decimal(0),'count':0})
        bucket['income' if direction=='收入' else 'expense']+=value;bucket['count']+=1
        if month==selected:
            selected_count+=1
            if direction=='支出':categories[str(row.get('AI分类') or '未分类')]+=value
    current=monthly.get(selected,{'month':selected,'income':Decimal(0),'expense':Decimal(0),'count':0})
    # Fill gaps between observed months; show at most 24 months ending at the selected month.
    end=int(selected[:4])*12+int(selected[5:])-1
    start=max(min([int(m[:4])*12+int(m[5:])-1 for m in monthly]+[end]),end-23)
    trend=[]
    for idx in range(start,end+1):
        key=f'{idx//12:04d}-{idx%12+1:02d}';b=monthly.get(key,{'month':key,'income':Decimal(0),'expense':Decimal(0),'count':0})
        trend.append({**b,'net':b['income']-b['expense']})
    total=current['expense']
    return {'month':selected,'current':{**current,'net':current['income']-total},'categories':[
        {'name':k,'amount':v,'percent':round(v/total*100,2) if total else 0} for k,v in sorted(categories.items(),key=lambda x:x[1],reverse=True)],
        'trend':trend,'excluded':dict(excluded),'source_count':len(rows),
        'scope':'按交易时间和明确收支方向统计；退款按原账单方向保留，不自动冲减其他交易；未覆盖完整月份时仅表示已导入数据。'}

def register(app,current_user,require_page):
    def guard(user):require_page(user,'📈 流水智能分类')
    @app.get('/api/transactions/analysis')
    def analysis(month:str='',user=Depends(current_user)):
        guard(user);selected=month_value(month or datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y-%m'))
        result=analyze(statement_templates.list_rows(),selected)
        with db.get_conn() as conn,conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('SELECT * FROM api_monthly_budgets WHERE month=%s',(selected,));row=cur.fetchone()
        budget=dict(row) if row else None;result['budget']=budget
        current=result['current'];tips=[]
        if current['count']==0:tips.append('该月没有可统计的收支记录，先导入带交易时间和收支方向的流水。')
        elif current['expense']>current['income']:tips.append('该月已导入支出高于收入，先核对收入是否完整，再检查可延后或压缩的支出。')
        else:tips.append('该月已导入收支结余为正，可先预留近期必要开支，再决定结余用途。')
        if result['categories']:
            top=result['categories'][0];tips.append(f"支出最高分类为“{top['name']}”，占 {top['percent']}%；建议先检查该类是否有重复或非必要支出。")
        if budget:
            remaining=budget['total']-current['expense'];result['budget_remaining']=remaining
            tips.append('本月已超总预算，请调整后续支出或重新核定预算。' if remaining<0 else '本月预算尚有余额，可结合剩余天数安排支出。')
            result['category_budget']=[{'name':k,'budget':Decimal(str(v)),'actual':next((r['amount'] for r in result['categories'] if r['name']==k),Decimal(0))} for k,v in budget['categories'].items()]
        else:tips.append('尚未编制该月预算，可根据必要支出与预期收入设置总额和分类额度。')
        if result['excluded']:tips.append('部分记录缺少日期、收支方向或属于中性交易，未纳入以上图表，请核对数据完整性。')
        result['suggestions']=tips
        return result

    @app.put('/api/transactions/budget')
    def save_budget(payload:dict,user=Depends(current_user)):
        guard(user);month=month_value(str(payload.get('month') or ''))
        def money(v):
            try:
                n=Decimal(str(v))
                if not n.is_finite() or n<0 or n>Decimal('1000000000000'):raise ValueError()
                return n.quantize(Decimal('.01'))
            except (InvalidOperation,ValueError):raise HTTPException(400,'预算金额应为非负数字，且不超过一万亿元')
        income=money(payload.get('income',0));total=money(payload.get('total',0));categories=payload.get('categories',{})
        if not isinstance(categories,dict) or len(categories)>100:raise HTTPException(400,'分类预算格式不正确')
        clean={}
        for k,v in categories.items():
            key=str(k).strip()
            if not key or len(key)>80 or key in clean:raise HTTPException(400,'分类名称不能为空、重复或超过 80 字')
            clean[key]=money(v)
        if sum(clean.values(),Decimal(0))>total:raise HTTPException(400,'分类预算合计不能超过总预算')
        with db.get_conn() as conn,conn.cursor() as cur:
            cur.execute('''INSERT INTO api_monthly_budgets(month,income,total,categories,updated_by) VALUES(%s,%s,%s,%s,%s)
              ON CONFLICT(month) DO UPDATE SET income=excluded.income,total=excluded.total,categories=excluded.categories,
              updated_by=excluded.updated_by,updated_at=now()''',(month,income,total,Json({k:str(v) for k,v in clean.items()}),user['username']))
        return {'ok':True}
