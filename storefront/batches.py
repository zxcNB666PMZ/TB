import base64, secrets
from contextlib import closing
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, Field

class Batch(BaseModel):
    product:int
    quantity:int=Field(ge=1,le=500)

def setup(app,connect,admin,data):
    path=data/'issuer.key'
    with closing(connect()) as c,c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS batches(id TEXT PRIMARY KEY,product INTEGER,title TEXT,days INTEGER,quantity INTEGER,actor TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS exports(batch TEXT,actor TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);
        """)
        if not path.exists():
            if c.execute('SELECT 1 FROM batches').fetchone() or (data/'issuer.pub').exists():
                raise RuntimeError('Restore issuer.key before starting')
            with path.open('xb') as f:f.write(Ed25519PrivateKey.generate().private_bytes_raw())
    key=Ed25519PrivateKey.from_private_bytes(path.read_bytes())
    (data/'issuer.pub').write_bytes(key.public_key().public_bytes_raw())

    @app.get('/batches')
    def batches(user=Depends(admin)):
        with closing(connect()) as c:
            return [dict(x) for x in c.execute("""SELECT b.*,count(e.batch) downloads FROM batches b
              LEFT JOIN exports e ON b.id=e.batch GROUP BY b.id ORDER BY b.rowid DESC""")]

    @app.post('/batches')
    def issue(p:Batch,user=Depends(admin)):
        with closing(connect()) as c,c:
            item=c.execute('SELECT * FROM goods WHERE id=?',(p.product,)).fetchone()
            days={'月卡':30,'季卡':90,'年卡':365}.get(item['design']) if item else None
            if not days or item['category']!='会员卡':raise HTTPException(400,'请选择会员卡')
            bid=secrets.token_hex(16)
            c.execute('INSERT INTO batches(id,product,title,days,quantity,actor) VALUES(?,?,?,?,?,?)',
                      (bid,p.product,item['name'],days,p.quantity,user['name']))
            return {'id':bid}

    @app.post('/batches/{bid}/export')
    def export(bid:str,user=Depends(admin)):
        with closing(connect()) as c,c:
            b=c.execute('SELECT * FROM batches WHERE id=?',(bid,)).fetchone()
            if not b:raise HTTPException(404,'批次不存在')
            codes=[]
            for i in range(b['quantity']):
                raw=b['days'].to_bytes(2,'big')+bytes.fromhex(bid)+i.to_bytes(2,'big')
                codes.append('VIP1-'+base64.urlsafe_b64encode(raw+key.sign(b'pmz-vip1:'+raw)).decode())
            c.execute('INSERT INTO exports(batch,actor) VALUES(?,?)',(bid,user['name']))
        return Response('\r\n'.join(codes),media_type='text/plain')

