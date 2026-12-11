"""API-owned booking dates; historical unknown dates remain unknown."""
from datetime import date, datetime
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from psycopg2.extras import execute_values
import db
import invoice_parser

def today():
    return datetime.now(ZoneInfo('Asia/Shanghai')).date()

def ensure_schema():
    with db.get_conn() as conn, conn.cursor() as cur:
        cur.execute('ALTER TABLE invoices ADD COLUMN IF NOT EXISTS "入账日期" date')
        cur.execute('ALTER TABLE invoices ADD COLUMN IF NOT EXISTS "购买方纳税人识别号" text, ADD COLUMN IF NOT EXISTS "销售方纳税人识别号" text')
        cur.execute('CREATE INDEX IF NOT EXISTS idx_invoices_booking ON invoices ("入账日期" DESC NULLS LAST, id DESC)')

def upsert(records, allow_update=True):
    seen={}
    for r in records:
        if not isinstance(r,dict) or not str(r.get('发票号码') or '').strip():continue
        value=r.get('入账日期')
        explicit=value not in (None,'')
        try:
            booking=date.fromisoformat(str(value)) if explicit else None
        except (ValueError,TypeError):
            raise HTTPException(400,'入账日期格式应为 YYYY-MM-DD')
        row=invoice_parser.clean_invoice_record(r)
        row['购买方纳税人识别号']=tax_id(r.get('购买方纳税人识别号'))
        row['销售方纳税人识别号']=tax_id(r.get('销售方纳税人识别号'))
        seen[row['发票号码']]=(row,r.get('原件路径'),booking)
    if not seen:return 0
    values=[(r['发票号码'],db._date(r.get('开票日期')),r.get('购买方名称'),r.get('销售方名称'),
             db._num(r.get('价税合计')),r.get('发票类型'),r.get('文件名'),archive,booking,r['购买方纳税人识别号'],r['销售方纳税人识别号'])
            for r,archive,booking in seen.values()]
    with db.get_conn() as conn,conn.cursor() as cur:
        if not allow_update:
            # ON CONFLICT is atomic, including when two requests insert the same number.
            fresh=[v[:8]+(v[8] or today(),)+v[9:] for v in values]
            inserted=execute_values(cur,'''INSERT INTO invoices
              ("发票号码","开票日期","购买方名称","销售方名称","价税合计","发票类型","文件名","原件路径","入账日期","购买方纳税人识别号","销售方纳税人识别号")
              VALUES %s ON CONFLICT("发票号码") DO NOTHING RETURNING id''',fresh,fetch=True)
            return len(inserted)
        execute_values(cur,'''INSERT INTO invoices
          ("发票号码","开票日期","购买方名称","销售方名称","价税合计","发票类型","文件名","原件路径","入账日期","购买方纳税人识别号","销售方纳税人识别号")
          VALUES %s ON CONFLICT("发票号码") DO UPDATE SET
          "开票日期"=EXCLUDED."开票日期","购买方名称"=EXCLUDED."购买方名称",
          "销售方名称"=EXCLUDED."销售方名称","价税合计"=EXCLUDED."价税合计",
          "发票类型"=EXCLUDED."发票类型","文件名"=EXCLUDED."文件名",
          "原件路径"=COALESCE(EXCLUDED."原件路径",invoices."原件路径"),
          "入账日期"=COALESCE(EXCLUDED."入账日期",invoices."入账日期"),
          "购买方纳税人识别号"=COALESCE(EXCLUDED."购买方纳税人识别号",invoices."购买方纳税人识别号"),
          "销售方纳税人识别号"=COALESCE(EXCLUDED."销售方纳税人识别号",invoices."销售方纳税人识别号")''',values)
        # Only brand-new API records need a default. Existing dates never change on re-import.
        cur.execute('UPDATE invoices SET "入账日期"=%s WHERE "发票号码"=ANY(%s) AND "入账日期" IS NULL',
                    (today(),list(seen)))
    return len(seen)

def tax_id(value):
    if value in (None,''):return None
    import re
    text=re.sub(r'\s+','',str(value)).upper()
    if not re.fullmatch('[A-Z0-9]{15,20}',text):
        raise HTTPException(400,'纳税人识别号应为 15 至 20 位字母或数字，请核对')
    return text

def list_rows(q='',limit=1000,missing=False):
    from psycopg2.extras import RealDictCursor
    where=' WHERE 1=1';params=[]
    if q:
        where+=' AND ("发票号码" ILIKE %s OR "销售方名称" ILIKE %s OR "购买方名称" ILIKE %s)'
        params+=['%'+db._like_escape(q)+'%']*3
    if missing:where+=' AND ("销售方名称" IS NULL OR trim("销售方名称")=\'\')'
    with db.get_conn() as conn,conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute('SELECT * FROM invoices'+where+' ORDER BY "入账日期" DESC NULLS LAST,id DESC LIMIT %s',params+[limit])
        return [dict(r) for r in cur.fetchall()]

def register_admin_routes(app,current_user,require_admin):
    from fastapi import Depends
    from psycopg2.extras import RealDictCursor
    from psycopg2.errors import UniqueViolation
    fields=['发票号码','入账日期','开票日期','购买方名称','购买方纳税人识别号',
            '销售方名称','销售方纳税人识别号','价税合计','发票类型']

    @app.patch('/api/invoices/{invoice_id}')
    def edit_invoice(invoice_id:int,payload:dict,user=Depends(current_user)):
        require_admin(user)
        if not payload or any(k not in fields for k in payload):raise HTTPException(400,'包含不支持修改的字段')
        try:
            with db.get_conn() as conn,conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute('SELECT * FROM invoices WHERE id=%s FOR UPDATE',(invoice_id,))
                row=cur.fetchone()
                if not row:raise HTTPException(404,'发票不存在，请刷新台账')
                changed={**dict(row),**payload}
                if not str(changed.get('发票号码') or '').strip():raise HTTPException(400,'发票号码不能为空')
                clean=invoice_parser.clean_invoice_record(changed)
                for key in ['入账日期','开票日期']:
                    value=changed.get(key)
                    try:clean[key]=date.fromisoformat(str(value)) if value else None
                    except ValueError:raise HTTPException(400,key+'格式不正确')
                for key in ['购买方纳税人识别号','销售方纳税人识别号']:clean[key]=tax_id(changed.get(key))
                if changed.get('价税合计') not in (None,'') and db._num(changed['价税合计']) is None:raise HTTPException(400,'金额格式不正确')
                sets=','.join('"'+k+'"=%s' for k in fields)
                cur.execute('UPDATE invoices SET '+sets+' WHERE id=%s',[clean.get(k) for k in fields]+[invoice_id])
                if any(changed.get(k)!=row.get(k) for k in ['发票号码','开票日期','价税合计']):
                    cur.execute('UPDATE bank_receipts SET "对账状态"=%s,"发票号码"=NULL WHERE "发票号码"=%s',('未匹配',row['发票号码']))
        except UniqueViolation:raise HTTPException(409,'发票号码已存在，请核对')
        return {'ok':True}

    @app.delete('/api/invoices/{invoice_id}')
    def delete_invoice(invoice_id:int,payload:dict,user=Depends(current_user)):
        require_admin(user)
        if payload.get('confirm')!='DELETE':raise HTTPException(400,'请确认删除')
        with db.get_conn() as conn,conn.cursor() as cur:
            cur.execute('DELETE FROM invoices WHERE id=%s RETURNING "发票号码"',(invoice_id,))
            row=cur.fetchone()
            if not row:raise HTTPException(404,'发票不存在，请刷新台账')
            cur.execute('UPDATE bank_receipts SET "对账状态"=%s,"发票号码"=NULL WHERE "发票号码"=%s',('未匹配',row[0]))
        # Keep the archived original file; deleting a ledger row must not erase the source PDF.
        return {'ok':True}
