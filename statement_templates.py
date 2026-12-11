"""Full WeChat statement support owned by the 8000 API."""
import csv,io,json,re
from decimal import Decimal,InvalidOperation
from fastapi import HTTPException,Depends
from psycopg2.extras import RealDictCursor,Json
import db

FIELDS=['交易时间','交易类型','交易对方','商品','收/支','金额(元)','支付方式','当前状态','交易单号','商户单号','备注']
EXPORT_FIELDS=FIELDS+['交易备注','AI分类','金额','账单来源']

def ensure_schema():
    with db.get_conn() as conn,conn.cursor() as cur:
        cur.execute("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS source_fields jsonb NOT NULL DEFAULT '{}'::jsonb")
        cur.execute('''CREATE UNIQUE INDEX IF NOT EXISTS idx_transactions_wechat_number ON transactions
          ((source_fields->>'交易单号')) WHERE source_fields->>'账单来源'='微信支付' AND coalesce(source_fields->>'交易单号','')<>'' ''')

def amount(value):
    text=re.sub(r'[,，￥¥元\s]','',str(value))
    try:
        n=Decimal(text)
        if not n.is_finite():raise ValueError()
        return n
    except (ValueError,InvalidOperation):raise HTTPException(400,'存在无效金额，请核对流水')

def preview(name,raw,generic):
    if len(raw)>15*1024*1024:raise HTTPException(413,'流水文件不能超过 15MB')
    suffix=name.lower().rsplit('.',1)[-1]
    try:
        if suffix in ('xlsx','xls'):
            import pandas as pd
            frame=pd.read_excel(io.BytesIO(raw),header=None,dtype=str,keep_default_na=False)
            values=frame.fillna('').astype(str).values.tolist()
        elif suffix in ('csv','txt'):
            try:text=raw.decode('utf-8-sig')
            except UnicodeDecodeError:text=raw.decode('gb18030')
            values=list(csv.reader(io.StringIO(text)))
        else:return generic(name,raw)
    except Exception:return generic(name,raw)
    def norm(v):return str(v).strip().replace('（','(').replace('）',')')
    for index,row in enumerate(values[:60]):
        heads=[norm(v) for v in row]
        if not all(k in heads for k in FIELDS):continue
        mapped=[heads.index(k) for k in FIELDS]
        records=[];rows=[];totals={'收入':Decimal(0),'支出':Decimal(0),'中性交易':Decimal(0)}
        for offset,r in enumerate(values[index+1:],index+2):
            if not any(str(v).strip() for v in r):continue
            fields={k:str(r[i]).strip() if i<len(r) else '' for k,i in zip(FIELDS,mapped)}
            try:n=amount(fields['金额(元)'])
            except HTTPException:raise HTTPException(400,f'第 {offset} 行金额无效，请检查原文件')
            direction=fields['收/支'];group=direction if direction in ('收入','支出') else '中性交易'
            totals[group]+=n
            note=' / '.join(fields[k] for k in ['交易对方','商品','备注'] if fields[k] not in ('','/','-')) or fields['交易类型'] or '微信交易'
            fields['账单来源']='微信支付';fields['交易备注']=note;fields['金额']=float(n)
            records.append(fields);rows.append([fields[k] for k in FIELDS])
        if len(records)>10000:raise HTTPException(400,'单次最多导入 10000 行')
        if not records:raise HTTPException(400,'未找到交易明细')
        return {'template':'wechat','template_name':'微信支付账单','header_row':index+1,'headers':FIELDS,
                'rows':rows,'records':records,'count':len(records),'totals':{k:float(v) for k,v in totals.items()}}
    return generic(name,raw)

def insert(records):
    if len(records)>10000:raise HTTPException(400,'单次最多导入 10000 行')
    prepared=[]
    for r in records:
        if not isinstance(r,dict):raise HTTPException(400,'流水记录格式不正确')
        note=str(r.get('交易备注') or '').strip()
        if not note:continue
        n=amount(r.get('金额',0));fields={k:str(r.get(k) or '').strip() for k in FIELDS}
        source=r.get('账单来源')
        if source=='微信支付':
            if amount(fields['金额(元)'])!=n:raise HTTPException(400,'微信原始金额与导入金额不一致')
            fields['账单来源']='微信支付'
            if fields['收/支'] not in ('收入','支出','/','中性交易','不计收支'):raise HTTPException(400,'收支方向不正确')
        else:fields={}
        prepared.append((note[:200],n,r.get('AI分类') or None,Json(fields)))
    if not prepared:raise HTTPException(400,'没有可导入的有效记录')
    inserted=0
    with db.get_conn() as conn,conn.cursor() as cur:
        for row in prepared:
            cur.execute('INSERT INTO transactions("交易备注","金额","AI分类",source_fields) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id',row)
            if cur.fetchone():inserted+=1
    return inserted,len(prepared)-inserted

def list_rows(limit=None):
    with db.get_conn() as conn,conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute('SELECT * FROM transactions ORDER BY id DESC'+(' LIMIT %s' if limit else ''),[limit] if limit else [])
        return [{**dict(r),**(r['source_fields'] or {})} for r in cur.fetchall()]

def direction_summary():
    with db.get_conn() as conn,conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute('''SELECT coalesce(source_fields->>'收/支','未标注') AS direction,count(*) AS count,
          coalesce(sum("金额"),0) AS amount FROM transactions GROUP BY 1''')
        return [dict(r) for r in cur.fetchall()]

def register(app,current_user,require_page,csv_response):
    @app.get('/api/transactions/template')
    def download_template(user=Depends(current_user)):
        require_page(user,'📈 流水智能分类')
        return csv_response([],FIELDS,'wechat-statement-template')
