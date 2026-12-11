"""API-only email enrollment for an administrator-approved internal workspace."""
import hashlib
import hmac
import logging
import os
import re
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, HTTPException, Request
from psycopg2.extras import RealDictCursor
import db

load_dotenv(Path(__file__).with_name('.env.email-api'))
TTL = 600
SECRET = b''


def ensure_schema():
    with db.get_conn() as conn, conn.cursor() as cur:
        cur.execute('''
        CREATE TABLE IF NOT EXISTS api_email_codes (
          email text NOT NULL, purpose text NOT NULL, digest text NOT NULL,
          password_hash text, expires_at bigint NOT NULL, attempts integer NOT NULL DEFAULT 0,
          sent_at bigint NOT NULL, PRIMARY KEY(email,purpose));
        CREATE TABLE IF NOT EXISTS api_email_members (
          email text PRIMARY KEY, password_hash text NOT NULL, status text NOT NULL DEFAULT 'pending',
          requested_at timestamptz NOT NULL DEFAULT now(), reviewed_by text, reviewed_at timestamptz);
        CREATE TABLE IF NOT EXISTS api_auth_versions (
          username text PRIMARY KEY, version bigint NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS api_auth_limits (
          key text NOT NULL, bucket bigint NOT NULL, hits integer NOT NULL,
          PRIMARY KEY(key,bucket));
        CREATE TABLE IF NOT EXISTS api_email_aliases (
          email text PRIMARY KEY, username text NOT NULL UNIQUE REFERENCES users(username) ON DELETE CASCADE,
          bound_at timestamptz NOT NULL DEFAULT now());
        ''')

def resolve_login(username):
    if '@' not in username:return username
    with db.get_conn() as conn,conn.cursor() as cur:
        cur.execute('SELECT username FROM api_email_aliases WHERE email=%s',(username.lower(),))
        row=cur.fetchone()
        return row[0] if row else username

def bind_existing(email,username):
    email=normalize_email(email)
    with db.get_conn() as conn,conn.cursor() as cur:
        cur.execute('SELECT username FROM users WHERE username=%s FOR UPDATE',(username,))
        if not cur.fetchone():raise ValueError('Target account does not exist')
        cur.execute('SELECT 1 FROM users WHERE lower(username)=%s',(email,))
        if cur.fetchone():raise ValueError('Email already has a separate account; no changes made')
        cur.execute('SELECT username FROM api_email_aliases WHERE email=%s',(email,))
        row=cur.fetchone()
        if row and row[0]!=username:raise ValueError('Email bound to another account')
        cur.execute("SELECT 1 FROM api_email_members WHERE email=%s AND status IN ('pending','approved')",(email,))
        if cur.fetchone():raise ValueError('Email has an existing registration; inspect before binding')
        cur.execute('INSERT INTO api_email_aliases(email,username) VALUES(%s,%s) ON CONFLICT(email) DO NOTHING',(email,username))


def session_version(username):
    with db.get_conn() as conn, conn.cursor() as cur:
        cur.execute('SELECT version FROM api_auth_versions WHERE username=%s', (username,))
        row = cur.fetchone()
        return row[0] if row else 0


def revoke_sessions(username):
    with db.get_conn() as conn, conn.cursor() as cur:
        cur.execute('INSERT INTO api_auth_versions(username,version) VALUES(%s,1) '
                    'ON CONFLICT(username) DO UPDATE SET version=api_auth_versions.version+1', (username,))


def normalize_email(value):
    if not isinstance(value, str):
        raise HTTPException(400, '请填写有效的邮箱地址')
    email = value.strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,63}", email):
        raise HTTPException(400, '请填写有效的邮箱地址')
    local,domain=email.split('@')
    if len(local)>64 or '|' in local or local.startswith('.') or local.endswith('.') or '..' in local or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in domain.split('.')):
        raise HTTPException(400, '请填写有效的邮箱地址')
    return email


def password_hash(value):
    if not isinstance(value, str) or len(value) < 12 or len(value.encode('utf-8')) > 72:
        raise HTTPException(400, '密码至少 12 个字符，最多 72 个 UTF-8 字节')
    if not re.search('[A-Za-z]', value) or not re.search('[0-9]', value):
        raise HTTPException(400, '密码需同时包含字母和数字')
    return db.hash_password(value)


def rate_limit(key, maximum, seconds):
    bucket = int(time.time()) // seconds * seconds
    key = hashlib.sha256(key.encode()).hexdigest()
    with db.get_conn() as conn, conn.cursor() as cur:
        cur.execute('INSERT INTO api_auth_limits(key,bucket,hits) VALUES(%s,%s,1) '
                    'ON CONFLICT(key,bucket) DO UPDATE SET hits=api_auth_limits.hits+1 RETURNING hits', (key,bucket))
        hits = cur.fetchone()[0]
        cur.execute('DELETE FROM api_auth_limits WHERE bucket < %s', (int(time.time())-172800,))
    if hits > maximum:
        raise HTTPException(429, '操作过于频繁，请稍后再试')


def client_key(request):
    # Never trust user-supplied X-Forwarded-For. Configure trusted proxy handling in uvicorn.
    return request.client.host if request.client else 'unknown'


def limit_login(request, username):
    rate_limit('login-ip:'+client_key(request), 50, 900)
    rate_limit('login-user:'+str(username).lower(), 15, 900)


def configured():
    return all(os.getenv(k) for k in ['EMAIL_SMTP_HOST','EMAIL_SMTP_USER','EMAIL_SMTP_PASSWORD','EMAIL_FROM'])


def send_code(email, code, purpose):
    if not configured():
        raise HTTPException(503, '邮箱服务尚未配置，请联系管理员')
    msg = EmailMessage()
    msg['From'] = os.environ['EMAIL_FROM']
    msg['To'] = email
    msg['Subject'] = '财务工作台 - ' + ('注册验证码' if purpose == 'register' else '重置密码验证码')
    msg.set_content(f'你的验证码是：{code}\n\n10 分钟内有效，请勿转发。'
                    '\n如果不是你本人操作，请忽略此邮件。\n注册完成后仍需管理员审批才能加入公司工作台。')
    host = os.environ['EMAIL_SMTP_HOST']
    port = int(os.getenv('EMAIL_SMTP_PORT','465'))
    context = ssl.create_default_context()
    if port == 465:
        connection = smtplib.SMTP_SSL(host, port, timeout=15, context=context)
    else:
        connection = smtplib.SMTP(host, port, timeout=15)
    with connection as smtp:
        if port != 465:
            smtp.starttls(context=context)
        smtp.login(os.environ['EMAIL_SMTP_USER'], os.environ['EMAIL_SMTP_PASSWORD'])
        smtp.send_message(msg)


def digest(email, purpose, code):
    return hmac.new(SECRET, f'{email}|{purpose}|{code}'.encode(), hashlib.sha256).hexdigest()


def issue(request, email, purpose, hashed=None):
    if not configured():
        raise HTTPException(503, '邮箱服务尚未配置，请联系管理员')
    rate_limit('send-ip:'+client_key(request), 12, 3600)
    rate_limit('send-email:'+email, 5, 3600)
    now = int(time.time())
    code = f'{secrets.randbelow(1000000):06d}'
    value = digest(email,purpose,code)
    with db.get_conn() as conn, conn.cursor() as cur:
        cur.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', ('email:'+email,))
        cur.execute('SELECT sent_at FROM api_email_codes WHERE email=%s AND purpose=%s', (email,purpose))
        row = cur.fetchone()
        if row and now-row[0] < 60:
            raise HTTPException(429, '请等待 60 秒后再获取验证码')
        # A reset request must not create a public account or disclose its existence.
        if purpose == 'reset':
            cur.execute("SELECT 1 FROM api_email_members m JOIN users u ON u.username=m.email WHERE m.email=%s AND m.status='approved' UNION ALL SELECT 1 FROM api_email_aliases WHERE email=%s", (email,email))
            if not cur.fetchone():
                return {'ok': True, 'message':'若邮箱已有获批账号，将收到验证码；请检查收件箱及垃圾邮件。'}
        cur.execute('INSERT INTO api_email_codes(email,purpose,digest,password_hash,expires_at,sent_at) '
                    'VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(email,purpose) DO UPDATE SET '
                    'digest=excluded.digest,password_hash=excluded.password_hash,expires_at=excluded.expires_at,attempts=0,sent_at=excluded.sent_at',
                    (email,purpose,value,hashed,now+TTL,now))
    try:
        send_code(email,code,purpose)
    except Exception:
        with db.get_conn() as conn, conn.cursor() as cur:
            cur.execute('DELETE FROM api_email_codes WHERE email=%s AND purpose=%s AND digest=%s',(email,purpose,value))
        logging.error('Verification email delivery failed; check API-only SMTP configuration')
        raise HTTPException(503, '验证码发送失败，请稍后重试或联系管理员')
    return {'ok':True, 'message':'验证码已发送，10 分钟内有效。' if purpose=='register' else '若邮箱已有获批账号，将收到验证码；请检查收件箱及垃圾邮件。'}


def consume(email, purpose, code, callback):
    valid = False
    if not isinstance(code,str) or not re.fullmatch('[0-9]{6}',code):
        raise HTTPException(400,'请填写 6 位验证码')
    with db.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute('SELECT * FROM api_email_codes WHERE email=%s AND purpose=%s FOR UPDATE',(email,purpose))
        row = cur.fetchone()
        if row and row['expires_at'] > int(time.time()) and row['attempts'] < 5:
            cur.execute('UPDATE api_email_codes SET attempts=attempts+1 WHERE email=%s AND purpose=%s',(email,purpose))
            valid = hmac.compare_digest(row['digest'],digest(email,purpose,code))
            if valid:
                callback(cur,row)
                cur.execute('DELETE FROM api_email_codes WHERE email=%s AND purpose=%s',(email,purpose))
    # Raise after commit so failed attempts remain counted.
    if not valid:
        raise HTTPException(400,'验证码错误、已过期或尝试次数过多，请重新获取')


def register(app, current_user, require_admin, secret):
    global SECRET
    SECRET = secret

    @app.get('/api/auth/config')
    def config():
        return {'email_enabled':configured(),'approval_required':True,'password_min_length':12}

    @app.post('/api/auth/register/code')
    def registration_code(payload:dict, request:Request):
        rate_limit('register-ip:'+client_key(request),12,3600)
        email=normalize_email(payload.get('email'))
        allowed=[s.strip().lower() for s in os.getenv('EMAIL_ALLOWED_DOMAINS','').split(',') if s.strip()]
        if allowed and email.split('@')[1] not in allowed:
            raise HTTPException(400,'请使用公司允许的邮箱域名注册')
        return issue(request,email,'register',password_hash(payload.get('password')))

    @app.post('/api/auth/register/verify')
    def registration_verify(payload:dict, request:Request):
        email=normalize_email(payload.get('email'))
        rate_limit('verify-ip:'+client_key(request),30,900)
        def finish(cur,row):
            cur.execute('SELECT 1 FROM api_email_aliases WHERE email=%s',(email,))
            if cur.fetchone():raise HTTPException(409,'邮箱已绑定现有账号，请登录或找回密码')
            cur.execute('SELECT 1 FROM users WHERE lower(username)=%s',(email,))
            if cur.fetchone():
                raise HTTPException(409,'该邮箱已有账号，请登录或找回密码')
            cur.execute("INSERT INTO api_email_members(email,password_hash,status) VALUES(%s,%s,'pending') "
                        "ON CONFLICT(email) DO UPDATE SET password_hash=excluded.password_hash,status='pending',"
                        'requested_at=now(),reviewed_by=NULL,reviewed_at=NULL',(email,row['password_hash']))
        consume(email,'register',payload.get('code'),finish)
        return {'ok':True,'message':'邮箱验证成功，申请已提交。管理员批准后即可登录。'}

    @app.post('/api/auth/reset/code')
    def reset_code(payload:dict, request:Request):
        return issue(request,normalize_email(payload.get('email')),'reset')

    @app.post('/api/auth/reset/verify')
    def reset_verify(payload:dict, request:Request):
        email=normalize_email(payload.get('email'))
        rate_limit('verify-ip:'+client_key(request),30,900)
        hashed=password_hash(payload.get('password'))
        def finish(cur,row):
            cur.execute('SELECT username FROM api_email_aliases WHERE email=%s FOR UPDATE',(email,))
            alias=cur.fetchone()
            if alias:
                target=alias['username']
                cur.execute('UPDATE users SET password=%s WHERE username=%s',(hashed,target))
                if not cur.rowcount:raise HTTPException(400,'账号不存在，请联系管理员')
                cur.execute('INSERT INTO api_auth_versions(username,version) VALUES(%s,1) ON CONFLICT(username) DO UPDATE SET version=api_auth_versions.version+1',(target,))
                return
            cur.execute("SELECT 1 FROM api_email_members WHERE email=%s AND status='approved' FOR UPDATE",(email,))
            if not cur.fetchone():raise HTTPException(400,'账号尚未获批，请联系管理员')
            cur.execute('UPDATE users SET password=%s WHERE username=%s',(hashed,email))
            if not cur.rowcount:raise HTTPException(400,'账号不存在，请联系管理员')
            cur.execute('UPDATE api_email_members SET password_hash=%s WHERE email=%s',(hashed,email))
            cur.execute('INSERT INTO api_auth_versions(username,version) VALUES(%s,1) ON CONFLICT(username) '
                        'DO UPDATE SET version=api_auth_versions.version+1',(email,))
        consume(email,'reset',payload.get('code'),finish)
        return {'ok':True,'message':'密码已重置，请使用新密码登录。'}

    @app.get('/api/auth/registrations')
    def registrations(user=Depends(current_user)):
        require_admin(user)
        with db.get_conn() as conn,conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('SELECT email,status,requested_at,reviewed_by,reviewed_at FROM api_email_members ORDER BY requested_at DESC LIMIT 500')
            return {'rows':[dict(r) for r in cur.fetchall()]}

    @app.post('/api/auth/registrations/review')
    def review(payload:dict,user=Depends(current_user)):
        require_admin(user)
        email=normalize_email(payload.get('email'))
        action=payload.get('action');role=payload.get('role','查看者')
        if action not in ['approve','reject'] or role not in ['查看者','财务专员']:
            raise HTTPException(400,'请选择批准或拒绝；注册账号仅可分配查看者或财务专员')
        with db.get_conn() as conn,conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('SELECT * FROM api_email_members WHERE email=%s FOR UPDATE',(email,))
            row=cur.fetchone()
            if not row or row['status']!='pending':raise HTTPException(409,'申请不存在或已处理，请刷新')
            if action=='approve':
                cur.execute('INSERT INTO users(username,password,role) VALUES(%s,%s,%s) ON CONFLICT(username) DO NOTHING',
                            (email,row['password_hash'],role))
                if not cur.rowcount:raise HTTPException(409,'同名账号已存在，请先核对')
            cur.execute('UPDATE api_email_members SET status=%s,reviewed_by=%s,reviewed_at=now() WHERE email=%s',
                        ('approved' if action=='approve' else 'rejected',user['username'],email))
        return {'ok':True,'message':'已批准，账号可以登录。' if action=='approve' else '已拒绝该申请。'}
