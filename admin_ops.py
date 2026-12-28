"""Login audit and Linux host metrics for the workbench."""
import logging
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, HTTPException, Query
from psycopg2.extras import RealDictCursor
import db


def ensure_schema():
    with db.get_conn() as conn, conn.cursor() as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS api_login_history (
            id bigserial PRIMARY KEY, happened timestamptz NOT NULL DEFAULT clock_timestamp(),
            account text NOT NULL, ip text NOT NULL, status integer NOT NULL)""")


def record(request, account, status):
    # Uvicorn resolves trusted proxies. Never accept arbitrary client headers here.
    ip = request.client.host if request.client else 'unknown'
    name = account.strip()[:254] if isinstance(account, str) else ''
    try:
        with db.get_conn() as conn, conn.cursor() as cur:
            cur.execute('INSERT INTO api_login_history(account,ip,status) VALUES(%s,%s,%s)',
                        (name, ip[:64], status))
    except Exception:
        logging.error('登录日志写入失败，状态码 %s', status)


def cpu_ticks():
    with open('/proc/stat') as f:
        ticks = list(map(int, f.readline().split()[1:9]))
    return sum(ticks), ticks[3] + ticks[4]


def metrics():
    total, idle = cpu_ticks()
    time.sleep(0.4)
    end, idle_end = cpu_ticks()
    if end <= total:
        raise ValueError('no sample')
    cpu = 100 * (1 - (idle_end-idle)/(end-total))
    mem = {line.split(':')[0]: int(line.split()[1])*1024
           for line in Path('/proc/meminfo').read_text().splitlines()
           if line.startswith(('MemAvailable:', 'MemTotal:'))}
    disk = shutil.disk_usage('/opt/finance-ai')
    def usage(used, size):
        return dict(used=used, total=size, percent=round(100*used/size, 1))
    return dict(at=datetime.now(timezone.utc), cpu=round(min(100,max(0,cpu)),1),
                memory=usage(mem['MemTotal']-mem['MemAvailable'],mem['MemTotal']),
                disk=usage(disk.used,disk.total))


def register(app, current_user, require_admin):
    @app.get('/api/admin/login-history')
    def history(offset:int=Query(0,ge=0), user=Depends(current_user)):
        require_admin(user)
        with db.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('SELECT happened,account,ip,status FROM api_login_history ORDER BY id DESC LIMIT 31 OFFSET %s',(offset,))
            rows=cur.fetchall()
        return {'rows':rows[:30], 'more':len(rows)>30}

    @app.get('/api/admin/host-metrics')
    def host(user=Depends(current_user)):
        require_admin(user)
        try:
            return metrics()
        except (OSError,ValueError,KeyError,IndexError,ZeroDivisionError):
            raise HTTPException(503,'无法读取服务器指标，请稍后重试')
