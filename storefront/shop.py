import os, sqlite3
from pathlib import Path
from contextlib import closing
from typing import Literal
from urllib.parse import urlsplit
from fastapi import FastAPI, HTTPException, Depends
from fastapi.responses import FileResponse, RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field

root = Path(__file__).resolve().parent
data = Path(os.getenv("SHOP_DATA", "/opt/finance-shop"))
if not all((data/n).is_file() for n in ('shop.sqlite','issuer.key')):
    raise RuntimeError("Restore the private shop directory before enabling the store")

def connect():
    c = sqlite3.connect(data / "shop.sqlite")
    c.row_factory = sqlite3.Row
    return c

with closing(connect()) as c, c:
    c.executescript("""
    CREATE TABLE IF NOT EXISTS goods(id INTEGER PRIMARY KEY, name TEXT, category TEXT,
      cents INTEGER, description TEXT, design TEXT, url TEXT, visible INTEGER, stock INTEGER);
    CREATE TABLE IF NOT EXISTS sales(ref TEXT PRIMARY KEY, product INTEGER, name TEXT,
      cents INTEGER, refunded INTEGER DEFAULT 0, created TEXT DEFAULT CURRENT_TIMESTAMP);
    """)
    if not c.execute("SELECT 1 FROM goods").fetchone():
        c.executemany("INSERT INTO goods VALUES(NULL,?,?,?,?,?,'',1,0)",[
          ('财务工作台 VIP 月卡','会员卡',990,'30 天会员使用权。兑换功能开放后，凭一枚激活码在财务工作台兑换。','月卡'),
          ('财务工作台 VIP 季卡','会员卡',2590,'90 天会员使用权。适合按季度安排财务工作的用户。','季卡'),
          ('财务工作台 VIP 年卡','会员卡',8800,'365 天会员使用权。适合长期使用财务工作台的用户。','年卡'),
          ('月度收支预算表','办公模板',690,'Excel 模板，规划每月预算，记录实际开销并核对差额。','表格'),
          ('发票归档清单','办公模板',590,'Excel 模板，按入账日期、发票号码和归档位置整理票据。','表格'),
          ('批量文件命名工具','效率工具',1990,'按日期与编号整理办公文件，适用于 Windows。','工具')])

app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=['localhost','127.0.0.1','8.140.220.172','pmzfinance.online','www.pmzfinance.online'])

from . import accounts, batches
member,admin=accounts.setup(app,connect)
batches.setup(app,connect,admin,data)

@app.get('/')
@app.get('/admin')
def page():
    return FileResponse(root/'index.html',headers={'Cache-Control':'no-store'})

@app.get('/vue.js')
def vue():
    return FileResponse(root/'vue.global.prod.js',media_type='text/javascript')

@app.get('/shop.css')
def style():
    return FileResponse(root/'shop.css')

@app.get('/products')
def products(user=Depends(member)):
    with closing(connect()) as c:
        return [dict(r) for r in c.execute("""SELECT id,name,category,cents,description,design,
          (stock>0 AND url!='') available FROM goods WHERE visible=1 ORDER BY id""")]

@app.get('/buy/{item}')
def buy(item:int,user=Depends(member)):
    with closing(connect()) as c:
        row=c.execute("SELECT url FROM goods WHERE id=? AND visible=1 AND stock>0",(item,)).fetchone()
        if not row or not row[0]:
            raise HTTPException(404,'商品暂未开售')
        return RedirectResponse(row[0],303)

@app.get('/manage',dependencies=[Depends(admin)])
def manage():
    with closing(connect()) as c:
        return {'goods':[dict(x) for x in c.execute('SELECT * FROM goods ORDER BY id')],
                'sales':[dict(x) for x in c.execute('SELECT * FROM sales ORDER BY rowid DESC')]}

class Product(BaseModel):
    id:int=0
    name:str=Field(min_length=1,max_length=60)
    category:str=Field(min_length=1,max_length=20)
    cents:int=Field(gt=0,le=100000000)
    description:str=Field(min_length=1,max_length=800)
    design:Literal['月卡','季卡','年卡','表格','工具']
    url:str=Field(max_length=1024)
    visible:bool
    stock:int=Field(ge=0,le=1000000)

@app.post('/manage/products',dependencies=[Depends(admin)])
def save(p:Product):
    if p.url:
        try:
            u=urlsplit(p.url)
            good=u.scheme=='https' and u.netloc=='catfk.com' and u.path.strip('/') and not u.path.startswith('/merchant') and not any(ord(s)<=32 or s==chr(92) for s in p.url)
        except ValueError:
            good=False
        if not good:
            raise HTTPException(400,'请填写 https://catfk.com/ 开头的买家商品链接，不能用商户后台链接')
    with closing(connect()) as c,c:
        vals=(p.name,p.category,p.cents,p.description,p.design,p.url,p.visible,p.stock)
        if p.id:
            if not c.execute('UPDATE goods SET name=?,category=?,cents=?,description=?,design=?,url=?,visible=?,stock=? WHERE id=?',(*vals,p.id)).rowcount:
                raise HTTPException(404,'商品不存在')
        else:
            c.execute('INSERT INTO goods VALUES(NULL,?,?,?,?,?,?,?,?)',vals)
    return {'ok':True}

class Sale(BaseModel):
    ref:str=Field(pattern=r'^[a-zA-Z0-9_-]{3,80}$')
    product:int
    cents:int=Field(gt=0,le=100000000)

@app.post('/manage/sales',dependencies=[Depends(admin)])
def sale(s:Sale):
    with closing(connect()) as c,c:
        try:
            if not c.execute('INSERT INTO sales(ref,product,name,cents) SELECT ?,id,name,? FROM goods WHERE id=?',(s.ref,s.cents,s.product)).rowcount:
                raise HTTPException(404,'商品不存在')
        except sqlite3.IntegrityError:
            raise HTTPException(409,'订单已登记')
        c.execute('UPDATE goods SET stock=max(0,stock-1) WHERE id=?',(s.product,))
    return {'ok':True}

@app.post('/manage/refund/{ref}',dependencies=[Depends(admin)])
def refund(ref:str):
    with closing(connect()) as c,c:
        if not c.execute('UPDATE sales SET refunded=1 WHERE ref=? AND refunded=0',(ref,)).rowcount:
            raise HTTPException(409,'订单不存在或已标记退款')
    return {'ok':True}

