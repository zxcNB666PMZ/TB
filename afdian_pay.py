"""Afdian regular plans: authenticated checkout, verified webhook and manual retry."""
import hashlib
import json
import os
import re
import secrets
import time
from urllib.parse import urlsplit

import httpx
from fastapi import Depends, HTTPException, Request
from psycopg2.extras import RealDictCursor
import db
import email_accounts

DAYS={'月卡':30,'季卡':90,'年卡':365}


def enabled():
    return bool(os.getenv('AFDIAN_USER_ID') and os.getenv('AFDIAN_TOKEN')
                and os.getenv('AFDIAN_ENABLED')=='1')


def valid_url(url):
    try:
        u=urlsplit(url)
        return (u.scheme=='https' and u.netloc=='afdian.com'
                and u.path.startswith(('/a/','/item/','/order/create'))
                and not re.search(r'[\s\\]',url))
    except ValueError:
        return False


def trial():
    return os.getenv('AFDIAN_ENABLED')=='trial' and bool(os.getenv('AFDIAN_TOKEN') and os.getenv('AFDIAN_USER_ID'))


def trial_access(user):
    return trial() and user['username']=='admin' and user['role']=='管理员'


def available(g,user=None):
    if trial():
        return bool(user and trial_access(user) and g['id']==1 and g['visible']
                    and g['cents']==500 and os.getenv('AFDIAN_TRIAL_PLAN_CENTS','500')=='500'
                    and g['design']=='月卡' and g['category']=='会员卡'
                    and g['plan_id'] and g['plan_id']==os.getenv('AFDIAN_TRIAL_PLAN')
                    and valid_url(g['url']))
    return bool(enabled() and g['visible'] and g['stock']>0 and valid_url(g['url'])
                and g['plan_id'] and g['category']=='会员卡' and g['design'] in DAYS)


def ensure_schema():
    with db.get_conn() as conn,conn.cursor() as c:
        c.execute("""
        ALTER TABLE shop_goods ADD COLUMN IF NOT EXISTS plan_id text NOT NULL DEFAULT '';
        CREATE TABLE IF NOT EXISTS shop_checkouts(
          memo text PRIMARY KEY, username text REFERENCES users(username) ON DELETE SET NULL,
          product integer REFERENCES shop_goods(id), title text NOT NULL, cents integer NOT NULL,
          plan_id text NOT NULL, days integer NOT NULL, created timestamptz DEFAULT now(),
          ref text UNIQUE REFERENCES shop_sales(ref), expires timestamptz);
        ALTER TABLE shop_checkouts ADD COLUMN IF NOT EXISTS trial_slot boolean;
        CREATE UNIQUE INDEX IF NOT EXISTS shop_one_trial ON shop_checkouts(trial_slot) WHERE trial_slot;
        """)


def query(ref):
    uid=os.environ['AFDIAN_USER_ID']
    params=json.dumps({'page':1,'out_trade_no':ref},separators=(',',':'))
    ts=int(time.time())
    raw=os.environ['AFDIAN_TOKEN']+'params'+params+'ts'+str(ts)+'user_id'+uid
    body=dict(user_id=uid,params=params,ts=ts,sign=hashlib.md5(raw.encode()).hexdigest())
    try:
        response=httpx.post('https://afdian.com/api/open/query-order',json=body,timeout=8)
        response.raise_for_status()
        result=response.json()
        if result['ec']==200:
            for order in result['data']['list']:
                if order['out_trade_no']==ref:
                    return order
            raise HTTPException(409,'暂未查到订单，请核对订单号或稍后再试')
    except (httpx.HTTPError,ValueError,KeyError,TypeError):
        pass
    raise HTTPException(502,'爱发电查单失败，请稍后再试或联系管理员')


def settle(ref,memo=None,name=None):
    if not enabled() and not (trial() and name=='admin'):
        raise HTTPException(503,'爱发电收款尚未启用')
    if not isinstance(ref,str) or not re.fullmatch('[0-9]{10,64}',ref):
        raise HTTPException(400,'请填写爱发电订单号')
    order=query(ref)
    note=order.get('remark')
    if not isinstance(note,str) or (memo is not None and memo!=note):
        raise HTTPException(409,'订单留言不匹配')
    with db.get_conn() as conn,conn.cursor(cursor_factory=RealDictCursor) as c:
        c.execute('SELECT * FROM shop_checkouts WHERE memo=%s FOR UPDATE',(note,))
        p=c.fetchone()
        if not p or not p['username'] or (name is not None and name!=p['username']):
            raise HTTPException(409,'订单未绑定当前账号，请联系管理员')
        if trial() and not p['trial_slot']:
            raise HTTPException(409,'非测试订单')
        if p['ref']==ref:
            return {'expires':p['expires']}
        amount=f"{p['cents']//100}.{p['cents']%100:02d}"
        if (p['ref'] or order.get('status')!=2 or order.get('product_type')!=0
                or order.get('month')!=1 or order.get('plan_id')!=p['plan_id']
                or order.get('total_amount')!=amount):
            raise HTTPException(409,'付款状态、金额、方案或留言不符，请联系管理员核对')
        c.execute('SELECT username FROM users WHERE username=%s FOR UPDATE',(p['username'],))
        if not c.fetchone():
            raise HTTPException(409,'账号已失效')
        c.execute("""INSERT INTO shop_sales(ref,product,name,cents) VALUES(%s,%s,%s,%s)
                     ON CONFLICT DO NOTHING""",(ref,p['product'],p['title'],p['cents']))
        if not c.rowcount:
            raise HTTPException(409,'订单已登记，请联系管理员核对')
        c.execute("""INSERT INTO api_vip_history(serial,username,days,expires)
            SELECT %s,%s,%s,greatest(now(),max(expires))+%s*interval '24 hours'
            FROM api_vip_history WHERE username=%s RETURNING expires""",
            (('afdian-order:'+ref).encode(),p['username'],p['days'],p['days'],p['username']))
        expires=c.fetchone()['expires']
        c.execute('UPDATE shop_checkouts SET ref=%s,expires=%s WHERE memo=%s',(ref,expires,note))
        c.execute('UPDATE shop_goods SET stock=greatest(0,stock-1) WHERE id=%s',(p['product'],))
        return {'expires':expires}


def register(router,current_user):
    def secure(request:Request):
        if trial() and not (request.client and request.client.host in ('127.0.0.1','::1')
                            and request.url.hostname in ('localhost','127.0.0.1')):
            raise HTTPException(403,'测试仅限本机安全入口')
        if request.url.scheme!='https' and not (request.client and request.client.host in ('127.0.0.1','::1')
                and request.url.hostname in ('localhost','127.0.0.1')):
            raise HTTPException(403,'请从本机安全入口或 HTTPS 发起支付')

    @router.post('/checkout/{item}',dependencies=[Depends(secure)])
    def checkout(item:int,user=Depends(current_user)):
        if trial() and not trial_access(user):
            raise HTTPException(403,'仅限测试管理员')
        name=user['username']
        email_accounts.rate_limit('afdian-start:'+name,20,900)
        with db.get_conn() as conn,conn.cursor(cursor_factory=RealDictCursor) as c:
            c.execute('SELECT * FROM shop_goods WHERE id=%s FOR UPDATE',(item,))
            g=c.fetchone()
            if not g or not available(g,user):
                raise HTTPException(409,'该方案暂未开放支付')
            if trial():
                c.execute('SELECT * FROM shop_checkouts WHERE trial_slot')
                old=c.fetchone()
                if old:
                    if old['ref'] or old['username']!=name or old['plan_id']!=g['plan_id'] or old['cents']!=g['cents']:
                        raise HTTPException(409,'本次测试已结束，请勿重复付款')
                    return dict(memo=old['memo'],url=g['url'],cents=old['cents'],days=30,trial=True)
            memo='VIP'+secrets.token_hex(12)
            c.execute("""INSERT INTO shop_checkouts(memo,username,product,title,cents,plan_id,days,trial_slot)
                         VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                      (memo,name,item,g['name'],g['cents'],g['plan_id'],DAYS[g['design']],True if trial() else None))
            return dict(memo=memo,url=g['url'],cents=g['cents'],days=DAYS[g['design']],trial=trial())

    @router.post('/confirm',dependencies=[Depends(secure)])
    def confirm(payload:dict,user=Depends(current_user)):
        if trial() and not trial_access(user):
            raise HTTPException(403,'仅限测试管理员')
        email_accounts.rate_limit('afdian-confirm:'+user['username'],15,900)
        return settle(payload.get('ref'),name=user['username'])

    @router.post('/afdian/webhook')
    def webhook(payload:dict):
        data=payload.get('data')
        order=data.get('order') if isinstance(data,dict) else None
        memo=order.get('remark') if isinstance(order,dict) else None
        if enabled() and isinstance(memo,str) and re.fullmatch('VIP[0-9a-f]{24}',memo):
            with db.get_conn() as conn,conn.cursor() as c:
                c.execute('SELECT 1 FROM shop_checkouts WHERE memo=%s AND ref IS NULL',(memo,))
                pending=c.fetchone()
            if pending:
                email_accounts.rate_limit('afdian-hook:'+memo,10,600)
                settle(order.get('out_trade_no'),memo=memo)
        return {'ec':200,'em':''}

