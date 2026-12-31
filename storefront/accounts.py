import hashlib, secrets, sqlite3, time
from contextlib import closing
from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from typing import Literal

class Credentials(BaseModel):
    name:str=Field(pattern=r'^[\w.@+-]{2,64}$')
    password:str=Field(min_length=10,max_length=128)
    bootstrap:str=''

class Change(BaseModel):
    role:Literal['admin','buyer']
    active:bool

def digest(pw,salt):
    return hashlib.scrypt(pw.encode(),salt=salt,n=16384,r=8,p=1,dklen=32)

def session_id(req):
    return hashlib.sha256(req.cookies.get('pmz_shop','').encode()).digest()

def setup(app,connect):
    with closing(connect()) as c,c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS people(name TEXT PRIMARY KEY,salt BLOB,hash BLOB,role TEXT,active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS sessions(id BLOB PRIMARY KEY,name TEXT,expires INTEGER);
        CREATE TABLE IF NOT EXISTS attempts(ip TEXT,at INTEGER);
        """)
    @app.middleware('http')
    async def origin(req:Request,call_next):
        local=req.client and req.client.host in ('127.0.0.1','::1') and req.url.hostname in ('localhost','127.0.0.1')
        if req.url.scheme!='https' and not local:
            return Response('请通过本机安全入口或 HTTPS 访问商城',status_code=403,media_type='text/plain')
        allowed={f'{req.url.scheme}://{req.url.netloc}'}
        if req.url.scheme=='https' and req.url.hostname=='8.140.220.172':
            allowed.add('https://8.140.220.172:8443')
        if req.headers.get('origin') not in allowed|{None} or (req.method=='POST' and not req.headers.get('content-type','').startswith('application/json')):
            return Response(status_code=403)
        r=await call_next(req)
        r.headers['Cache-Control']='no-store'
        r.headers['X-Frame-Options']='SAMEORIGIN'
        r.headers['Content-Security-Policy']="frame-ancestors 'self'; base-uri 'none'; object-src 'none'"
        return r

    @app.get('/account')
    def account(request:Request):
        with closing(connect()) as c:
            u=c.execute('SELECT p.name,p.role FROM sessions s JOIN people p ON p.name=s.name WHERE s.id=? AND expires>? AND active=1',(session_id(request),time.time())).fetchone()
            return dict(u) if u else {'setup':False}

    def member(u=Depends(account)):
        if not u.get('name'):raise HTTPException(401,'请登录商城')
        return u

    def admin(u=Depends(member)):
        if u['role'] not in ('owner','admin'):raise HTTPException(403,'仅管理员可操作')
        return u

    def owner(u=Depends(admin)):
        if u['role']!='owner':raise HTTPException(403,'仅店主可管理人员')
        return u

    @app.post('/auth/{action}')
    def auth(action:Literal['login','register'],p:Credentials,request:Request,response:Response):
        ip=request.client.host
        now=int(time.time())
        with closing(connect()) as c,c:
            c.execute('DELETE FROM attempts WHERE at<?',(now-300,))
            if c.execute('SELECT count(*) FROM attempts WHERE ip=?',(ip,)).fetchone()[0]>=25:
                raise HTTPException(429,'操作过于频繁，请稍后再试')
            c.execute('INSERT INTO attempts VALUES(?,?)',(ip,now))
        name=p.name.casefold()
        with closing(connect()) as c,c:
            c.execute('BEGIN IMMEDIATE')
            if action!='login':
                role='buyer'
                salt=secrets.token_bytes(16)
                try:c.execute('INSERT INTO people(name,salt,hash,role) VALUES(?,?,?,?)',(name,salt,digest(p.password,salt),role))
                except sqlite3.IntegrityError:raise HTTPException(409,'账号名已使用')
            else:
                row=c.execute('SELECT * FROM people WHERE name=?',(name,)).fetchone()
                actual=digest(p.password,row['salt'] if row else bytes(16))
                if not row or not row['active'] or not secrets.compare_digest(row['hash'],actual):
                    raise HTTPException(401,'登录失败，请检查账号、密码或账号状态')
            token=secrets.token_urlsafe(32)
            c.execute('DELETE FROM sessions WHERE expires<=? OR id=?',(now,session_id(request)))
            c.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).digest(),name,now+28800))
        response.set_cookie('pmz_shop',token,path='/api/shop/',httponly=True,samesite='strict',secure=request.url.scheme=='https',max_age=28800)
        return {'ok':True}

    @app.post('/logout')
    def logout(request:Request,response:Response):
        with closing(connect()) as c,c:c.execute('DELETE FROM sessions WHERE id=?',(session_id(request),))
        response.delete_cookie('pmz_shop',path='/api/shop/')
        return {'ok':True}

    @app.get('/people')
    def people(u=Depends(owner)):
        with closing(connect()) as c:return [dict(x) for x in c.execute('SELECT name,role,active FROM people')]

    @app.post('/people/{name}')
    def change(name:str,p:Change,u=Depends(owner)):
        with closing(connect()) as c,c:
            if not c.execute("UPDATE people SET role=?,active=? WHERE name=? AND role!='owner'",(p.role,p.active,name)).rowcount:
                raise HTTPException(409,'无法修改该账号')
            c.execute('DELETE FROM sessions WHERE name=?',(name,))
        return {'ok':True}
    return member,admin
