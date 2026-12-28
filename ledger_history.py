"""8000 ledger history. Snapshots stay in PostgreSQL to preserve numeric precision."""
from contextlib import contextmanager
from fastapi import Depends, HTTPException, Query
from psycopg2.errors import UniqueViolation
from psycopg2.extras import RealDictCursor
import db


TABLES = ('invoices', 'transactions', 'bank_receipts')


def ensure_schema():
    with db.get_conn() as conn, conn.cursor() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS api_ledger_history (
          id bigserial PRIMARY KEY, happened timestamptz NOT NULL DEFAULT clock_timestamp(),
          actor text NOT NULL, kind text NOT NULL, item bigint NOT NULL, action text NOT NULL,
          prior jsonb, result jsonb, restored_from bigint UNIQUE REFERENCES api_ledger_history(id)
        )""")


@contextmanager
def invoice_changes(conn, actor, numbers=None, item=None):
    with conn.cursor() as c:
        if numbers is not None:
            # Serialize concurrent upserts so a just-inserted duplicate has a before image.
            c.execute('LOCK TABLE invoices IN SHARE ROW EXCLUSIVE MODE')
            clause, arg = '"发票号码"=ANY(%s)', numbers
        else:
            clause, arg = 'id=%s', item
        c.execute('CREATE TEMP TABLE audit_before ON COMMIT DROP AS SELECT id,to_jsonb(i) AS old FROM invoices i WHERE '+clause, (arg,))
        yield
        c.execute("""INSERT INTO api_ledger_history(actor,kind,item,action,prior,result)
            SELECT %s,'invoices',i.id,'edit',b.old,to_jsonb(i)
            FROM invoices i JOIN audit_before b ON b.id=i.id WHERE b.old<>to_jsonb(i)""",(actor,))


def remove(kind, ids, user):
    if kind not in TABLES or not isinstance(ids,list) or not ids or any(type(i)!=int or i<=0 for i in ids):
        raise HTTPException(400,'请选择有效的记录')
    with db.get_conn() as conn, conn.cursor() as c:
        c.execute(f"""WITH gone AS (DELETE FROM {kind} t WHERE id=ANY(%s) RETURNING t.*)
            INSERT INTO api_ledger_history(actor,kind,item,action,prior)
            SELECT %s,%s,id,'delete',to_jsonb(gone) FROM gone RETURNING prior->>'发票号码'""",
            (ids,user['username'],kind))
        rows=c.fetchall()
        if len(rows)!=len(set(ids)):
            raise HTTPException(404,'记录已变动，请刷新后重试')
        if kind=='invoices':
            c.execute('UPDATE bank_receipts SET "对账状态"=%s,"发票号码"=NULL WHERE "发票号码"=ANY(%s)',
                      ('未匹配',[r[0] for r in rows]))
        return {'ok':True,'deleted':len(rows)}


def register(app,current_user,require_admin):
    @app.delete('/api/transactions/{item}')
    def delete_transaction(item:int,payload:dict,user=Depends(current_user)):
        require_admin(user)
        if payload.get('confirm')!='DELETE':
            raise HTTPException(400,'请确认删除')
        return remove('transactions',[item],user)

    @app.get('/api/admin/ledger-history')
    def history(trash:bool=False, offset:int=Query(0,ge=0), user=Depends(current_user)):
        require_admin(user)
        with db.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as c:
            c.execute("""SELECT h.id,h.happened,h.actor,h.kind,h.item,h.action,h.prior,h.result,
                        r.id IS NOT NULL AS restored
                        FROM api_ledger_history h LEFT JOIN api_ledger_history r ON r.restored_from=h.id
                        WHERE NOT %s OR (h.action='delete' AND r.id IS NULL)
                        ORDER BY h.id DESC LIMIT 31 OFFSET %s""",(trash,offset))
            rows=c.fetchall()
            return {'rows':rows[:30],'more':len(rows)>30}

    @app.post('/api/admin/ledger-history/{event}/restore')
    def restore(event:int,user=Depends(current_user)):
        require_admin(user)
        try:
            with db.get_conn() as conn, conn.cursor() as c:
                c.execute("SELECT kind FROM api_ledger_history WHERE id=%s AND action='delete' FOR UPDATE",(event,))
                row=c.fetchone()
                if not row or row[0] not in TABLES:
                    raise HTTPException(404,'找不到删除记录')
                kind=row[0]
                c.execute('SELECT 1 FROM api_ledger_history WHERE restored_from=%s',(event,))
                if c.fetchone():
                    raise HTTPException(409,'记录已恢复，请刷新')
                snapshot='prior'
                if kind=='bank_receipts':
                    snapshot="""prior || jsonb_build_object('对账状态','未匹配','发票号码',NULL)"""
                c.execute(f"""WITH saved AS (
                    INSERT INTO {kind} SELECT (jsonb_populate_record(NULL::{kind},{snapshot})).*
                    FROM api_ledger_history WHERE id=%s RETURNING *)
                    INSERT INTO api_ledger_history(actor,kind,item,action,result,restored_from)
                    SELECT %s,%s,id,'restore',to_jsonb(saved),%s FROM saved""",
                    (event,user['username'],kind,event))
        except UniqueViolation:
            raise HTTPException(409,'台账已有相同编号或记录，未覆盖。请先核对台账。')
        return {'ok':True}
