"""Account-bound VIP, scoped to the existing user's finance permissions."""
import base64
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import Depends, HTTPException
from psycopg2.extras import RealDictCursor

import cashflow_analysis
import db
import email_accounts
import statement_templates

ISSUER=Ed25519PublicKey.from_public_bytes(bytes.fromhex('35cd3480809a0dacb6bd38707acf40584bc806c46d53b2a8c1c781802a49a31a'))

def ensure_schema():
    with db.get_conn() as conn,conn.cursor() as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS api_vip_history(
            serial bytea PRIMARY KEY, username text REFERENCES users(username) ON DELETE SET NULL,
            days integer NOT NULL, redeemed timestamptz NOT NULL DEFAULT now(), expires timestamptz NOT NULL);
            CREATE INDEX IF NOT EXISTS vip_user_expiry ON api_vip_history(username,expires DESC)""")

def decode(code):
    try:
        if not isinstance(code,str) or not re.fullmatch(r'VIP1-[a-zA-Z0-9_-]{112}',code.strip()):
            raise ValueError()
        blob=base64.urlsafe_b64decode(code.strip()[5:])
        raw=blob[:20]
        ISSUER.verify(blob[20:],b'pmz-vip1:'+raw)
        days=int.from_bytes(raw[:2],'big')
        if days not in (30,90,365):raise ValueError()
        return raw,days
    except (InvalidSignature,ValueError):
        raise HTTPException(400,'兑换码无效，请完整复制卡密')

def status(name):
    with db.get_conn() as conn,conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT days,redeemed,expires,expires>now() AS active FROM api_vip_history
          WHERE username=%s ORDER BY expires DESC LIMIT 20""",(name,))
        rows=cur.fetchall()
        return {'active':bool(rows and rows[0]['active']),'expires':rows[0]['expires'] if rows else None,'history':rows}

def monthly_report(rows,selected):
    report=cashflow_analysis.analyze(rows,selected)
    end=int(selected[:4])*12+int(selected[5:])-1
    months=[f'{i//12:04d}-{i%12+1:02d}' for i in range(end-5,end+1)]
    trend={row['month']:row for row in report['trend']}
    report['half_year']=[trend.get(m,{'month':m,'count':0}) for m in months]
    report['comparison']=None
    if report['current']['count'] and trend.get(months[-2],{}).get('count'):
        last=cashflow_analysis.analyze(rows,months[-2])
        before={r['name']:r['amount'] for r in last['categories']}
        after={r['name']:r['amount'] for r in report['categories']}
        changes=[dict(name=k,delta=after.get(k,0)-before.get(k,0))
                 for k in sorted(before.keys()|after.keys()) if after.get(k,0)!=before.get(k,0)]
        report['comparison']={
            'delta':{k:report['current'][k]-last['current'][k] for k in ('income','expense','net')},
            'changes':sorted(changes,key=lambda r:abs(r['delta']),reverse=True)}
    return report


def register(app,current_user,require_page):
    @app.get('/api/vip')
    def info(user=Depends(current_user)):
        return status(user['username'])

    @app.post('/api/vip/redeem')
    def redeem(payload:dict,user=Depends(current_user)):
        name=user['username']
        email_accounts.rate_limit('vip:'+name,20,900)
        raw,days=decode(payload.get('code'))
        with db.get_conn() as conn,conn.cursor() as cur:
            cur.execute('SELECT username FROM users WHERE username=%s FOR UPDATE',(name,))
            if not cur.fetchone():raise HTTPException(401,'账号已失效')
            cur.execute("""INSERT INTO api_vip_history(serial,username,days,expires)
                SELECT %s,%s,%s,greatest(now(),max(expires))+%s*interval '24 hours'
                FROM api_vip_history WHERE username=%s ON CONFLICT(serial) DO NOTHING RETURNING expires""",
                (raw,name,days,days,name))
            result=cur.fetchone()
            if not result:raise HTTPException(409,'该兑换码已使用')
        return {'days':days,'expires':result[0]}

    @app.get('/api/vip/monthly')
    def monthly(month:str,user=Depends(current_user)):
        require_page(user,'📈 流水智能分类')
        if not status(user['username'])['active']:raise HTTPException(403,'请先开通或续费 VIP')
        selected=cashflow_analysis.month_value(month)
        return monthly_report(statement_templates.list_rows(),selected)

