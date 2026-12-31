"""8000 商城：沿用工作台身份、连接池和 VIP 验签规则。"""
import base64
import os
import secrets
from pathlib import Path
from typing import Literal
import afdian_pay
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import APIRouter, Depends, HTTPException, Response
from psycopg2.extras import RealDictCursor
from pydantic import BaseModel, Field
import db
import vip


def ensure_schema():
    with db.get_conn() as conn, conn.cursor() as c:
        c.execute("""
        CREATE TABLE IF NOT EXISTS shop_goods(
          id serial PRIMARY KEY, name text NOT NULL, category text NOT NULL,
          cents integer NOT NULL, description text, design text, url text,
          visible boolean NOT NULL, stock integer NOT NULL CHECK(stock>=0));
        CREATE TABLE IF NOT EXISTS shop_sales(
          ref text PRIMARY KEY, product integer REFERENCES shop_goods(id), name text,
          cents integer, refunded boolean DEFAULT false, created timestamp DEFAULT timezone('UTC',now()));
        CREATE TABLE IF NOT EXISTS shop_batches(
          id text PRIMARY KEY, product integer REFERENCES shop_goods(id), title text, days integer,
          quantity integer CHECK(quantity BETWEEN 1 AND 500), actor text, created timestamp DEFAULT timezone('UTC',now()));
        CREATE TABLE IF NOT EXISTS shop_exports(
          batch text REFERENCES shop_batches(id), actor text, created timestamp DEFAULT timezone('UTC',now()));
        """)


    afdian_pay.ensure_schema()


def issuer():
    key=Ed25519PrivateKey.from_private_bytes((Path(os.getenv('SHOP_DATA','/opt/finance-shop'))/'issuer.key').read_bytes())
    if key.public_key().public_bytes_raw()!=vip.ISSUER.public_bytes_raw():
        raise RuntimeError('商城签发密钥与工作台不匹配')
    return key


class Product(BaseModel):
    id:int=0
    name:str=Field(min_length=1,max_length=60)
    category:str=Field(min_length=1,max_length=20)
    cents:int=Field(gt=0,le=100000000)
    description:str=Field(min_length=1,max_length=800)
    design:Literal['月卡','季卡','年卡','表格','工具']
    plan_id:str=Field(default='',pattern=r'^(?:[A-Za-z0-9_-]{1,80})?$')
    url:str=Field(max_length=1024)
    visible:bool
    stock:int=Field(ge=0,le=1000000)

class Sale(BaseModel):
    ref:str=Field(pattern=r'^[a-zA-Z0-9_-]{3,80}$')
    product:int
    cents:int=Field(gt=0,le=100000000)

class Batch(BaseModel):
    product:int
    quantity:int=Field(ge=1,le=500)


def register(app, current_user, require_admin):
    def admin(user=Depends(current_user)):
        require_admin(user)
        return user

    def no_cache(response:Response):
        response.headers['Cache-Control']='no-store'

    router=APIRouter(prefix='/api/shop',dependencies=[Depends(no_cache)])

    @router.get('/products')
    def products(user=Depends(current_user)):
        with db.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as c:
            closed=False
            if afdian_pay.trial_access(user):
                c.execute('SELECT 1 FROM shop_checkouts WHERE trial_slot AND ref IS NOT NULL')
                closed=bool(c.fetchone())
            c.execute("SELECT * FROM shop_goods WHERE visible ORDER BY id")
            return [dict(id=g['id'],name=g['name'],category=g['category'],cents=g['cents'],
                         description=g['description'],design=g['design'],available=not closed and afdian_pay.available(g,user))
                    for g in c.fetchall()]

    @router.get('/orders')
    def my_orders(user=Depends(current_user)):
        with db.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as c:
            c.execute("""SELECT s.ref,s.name,s.cents,s.refunded,s.created AT TIME ZONE 'UTC' AS booked,
                                t.days,t.expires
                         FROM shop_checkouts t JOIN shop_sales s ON s.ref=t.ref
                         WHERE t.username=%s ORDER BY s.created DESC,s.ref LIMIT 30""",(user['username'],))
            return c.fetchall()

    @router.get('/manage')
    def manage(user=Depends(admin)):
        with db.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as c:
            c.execute('SELECT * FROM shop_goods ORDER BY id')
            goods=c.fetchall()
            c.execute("""SELECT s.*,s.created AT TIME ZONE 'UTC' AS booked,
                                t.ref IS NOT NULL AS verified,t.username,t.days,t.expires
                         FROM shop_sales s LEFT JOIN shop_checkouts t ON s.ref=t.ref
                         ORDER BY s.created DESC,s.ref""")
            return {'goods':goods,'sales':c.fetchall(),'payment_enabled':afdian_pay.enabled(),'trial':afdian_pay.trial()}

    @router.post('/manage/products',dependencies=[Depends(admin)])
    def save(p:Product):
        if p.url and not afdian_pay.valid_url(p.url):
            raise HTTPException(400,'请填写 https://afdian.com/a/ 开头的创作者链接或爱发电方案链接')
        with db.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as c:
            vals=(p.name,p.category,p.cents,p.description,p.design,p.url,p.visible,p.stock,p.plan_id)
            if p.id:
                c.execute('UPDATE shop_goods SET name=%s,category=%s,cents=%s,description=%s,design=%s,url=%s,visible=%s,stock=%s,plan_id=%s WHERE id=%s',(*vals,p.id))
                if not c.rowcount:
                    raise HTTPException(404,'商品不存在')
            else:
                c.execute('INSERT INTO shop_goods(name,category,cents,description,design,url,visible,stock,plan_id) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)',vals)
        return {'ok':True}

    @router.post('/manage/sales')
    def sale(s:Sale,user=Depends(admin)):
        with db.get_conn() as conn, conn.cursor() as c:
            c.execute('SELECT name FROM shop_goods WHERE id=%s FOR UPDATE',(s.product,))
            item=c.fetchone()
            if not item:
                raise HTTPException(404,'商品不存在')
            c.execute("""INSERT INTO shop_sales(ref,product,name,cents) VALUES(%s,%s,%s,%s)
                         ON CONFLICT(ref) DO NOTHING""",(s.ref,s.product,item[0],s.cents))
            if not c.rowcount:
                raise HTTPException(409,'订单已登记')
            c.execute('UPDATE shop_goods SET stock=greatest(0,stock-1) WHERE id=%s',(s.product,))
        return {'ok':True}

    @router.post('/manage/refund/{ref}')
    def refund(ref:str,user=Depends(admin)):
        with db.get_conn() as conn, conn.cursor() as c:
            c.execute('UPDATE shop_sales SET refunded=true WHERE ref=%s AND NOT refunded',(ref,))
            if not c.rowcount:
                raise HTTPException(409,'订单不存在或已标记退款')
        return {'ok':True}

    @router.get('/batches')
    def batches(user=Depends(admin)):
        with db.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as c:
            c.execute("""SELECT b.*,count(e.batch) downloads FROM shop_batches b
              LEFT JOIN shop_exports e ON b.id=e.batch GROUP BY b.id ORDER BY b.created DESC,b.id""")
            return c.fetchall()

    @router.get('/batches/{bid}/ledger')
    def ledger(bid:str,user=Depends(admin)):
        with db.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as c:
            c.execute("""SELECT n+1 AS line,h.username,h.redeemed,h.expires
                         FROM shop_batches b
                         CROSS JOIN LATERAL generate_series(0,b.quantity-1) AS seq(n)
                         LEFT JOIN api_vip_history h ON h.serial =
                           (int2send(b.days::smallint) || decode(b.id,'hex') || int2send(n::smallint))
                         WHERE b.id=%s ORDER BY n""",(bid,))
            rows=c.fetchall()
            if not rows:
                raise HTTPException(404,'批次不存在')
            return rows

    @router.post('/batches')
    def issue(p:Batch,user=Depends(admin)):
        with db.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as c:
            c.execute('SELECT * FROM shop_goods WHERE id=%s',(p.product,))
            item=c.fetchone()
            days={'月卡':30,'季卡':90,'年卡':365}.get(item['design']) if item else None
            if not days or item['category']!='会员卡':raise HTTPException(400,'请选择会员卡')
            issuer()
            bid=secrets.token_hex(16)
            c.execute('INSERT INTO shop_batches(id,product,title,days,quantity,actor) VALUES(%s,%s,%s,%s,%s,%s)',
                      (bid,p.product,item['name'],days,p.quantity,user['username']))
            return {'id':bid}

    @router.post('/batches/{bid}/export')
    def export(bid:str,user=Depends(admin)):
        with db.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as c:
            c.execute('SELECT * FROM shop_batches WHERE id=%s',(bid,))
            b=c.fetchone()
            if not b:raise HTTPException(404,'批次不存在')
            key=issuer()
            codes=[]
            for i in range(b['quantity']):
                raw=b['days'].to_bytes(2,'big')+bytes.fromhex(bid)+i.to_bytes(2,'big')
                codes.append('VIP1-'+base64.urlsafe_b64encode(raw+key.sign(b'pmz-vip1:'+raw)).decode())
            c.execute('INSERT INTO shop_exports(batch,actor) VALUES(%s,%s)',(bid,user['username']))
        return {'codes':'\r\n'.join(codes)}
    afdian_pay.register(router,current_user)
    app.include_router(router)

