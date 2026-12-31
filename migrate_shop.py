"""One-time import. Stop old shop writes before running; never import credentials."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
from dotenv import load_dotenv
load_dotenv()
import db
import shop_module

TABLES = {
    'goods':'id,name,category,cents,description,design,url,visible,stock',
    'sales':'ref,product,name,cents,refunded,created',
    'batches':'id,product,title,days,quantity,actor,created',
    'exports':'batch,actor,created',
}


def migrate():
    shop_module.issuer()
    shop_module.ensure_schema()
    path=Path(os.getenv('SHOP_DATA','/opt/finance-shop'))/'shop.sqlite'
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as src, db.get_conn() as conn, conn.cursor() as c:
        src.execute('BEGIN')
        if src.execute('PRAGMA integrity_check').fetchone()!=('ok',):
            raise RuntimeError('SQLite integrity check failed')
        c.execute('LOCK TABLE shop_goods,shop_sales,shop_batches,shop_exports IN ACCESS EXCLUSIVE MODE')
        for table,columns in TABLES.items():
            c.execute(f'SELECT 1 FROM shop_{table} LIMIT 1')
            if c.fetchone():
                raise RuntimeError('Target already populated; refusing to overwrite')
            rows=list(src.execute(f'SELECT {columns} FROM {table}'))
            if table=='goods' and not rows:
                raise RuntimeError('No products in source')
            values=[tuple(bool(v) if name in ('visible','refunded') else v for name,v in zip(columns.split(','),row)) for row in rows]
            placeholders=','.join(['%s']*len(columns.split(',')))
            c.executemany(f'INSERT INTO shop_{table}({columns}) VALUES({placeholders})', values)
            c.execute(f'SELECT {columns} FROM shop_{table}')
            if sorted(tuple(map(str,r)) for r in c.fetchall())!=sorted(tuple(map(str,r)) for r in values):
                raise RuntimeError('Data mismatch: '+table)
            print(table,len(rows),'verified')
        c.execute("SELECT setval(pg_get_serial_sequence('shop_goods','id'),max(id)) FROM shop_goods")


if __name__=='__main__':
    migrate()

