# -*- coding: utf-8 -*-
"""
数据库访问层：自建 PostgreSQL（替代 Supabase）
所有 SQL 都在这里，app.py 只调用函数，方便以后换库。
"""

import os
import re
import threading
from contextlib import contextmanager
from datetime import date as _date_cls
from datetime import datetime

import bcrypt
import psycopg2
from psycopg2 import pool as pg_pool
from psycopg2.extras import RealDictCursor, execute_values

import invoice_parser

# 自己加载 .env：这样任何脚本 import db 都能直接连库，不必依赖调用方先 load_dotenv
try:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
except Exception:
    pass

_pool = None


def _conn_kwargs():
    return {
        "host": os.getenv("PGHOST", "127.0.0.1"),
        "port": int(os.getenv("PGPORT", "5432") or 5432),
        "dbname": os.getenv("PGDATABASE", "finance"),
        "user": os.getenv("PGUSER", "finance"),
        "password": os.getenv("PGPASSWORD", ""),
        "connect_timeout": 10,
    }


def init_pool(minconn=1, maxconn=10):
    """初始化连接池（Streamlit 是多线程的，必须用池）"""
    global _pool
    if _pool is None:
        _pool = pg_pool.ThreadedConnectionPool(minconn, maxconn, **_conn_kwargs())
    return _pool


@contextmanager
def get_conn():
    pool = init_pool()
    conn = pool.getconn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)


def _num(value):
    """转成数字，失败返回 None（兼容 "1,234.56" / "¥88.8" / "88.8元"）"""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)

    text = str(value).strip()
    if not text:
        return None
    text = (
        text.replace(",", "")
        .replace("，", "")
        .replace("¥", "")
        .replace("￥", "")
        .replace("元", "")
        .replace(" ", "")
        .replace("\u00a0", "")
    )
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return float(match.group())
    except ValueError:
        return None


def _date(value):
    """统一成 YYYY-MM-DD，失败返回 None（兼容 2026/11/01、2026年11月01日）"""
    if not value:
        return None

    text = str(value).strip()
    if not text:
        return None

    if isinstance(value, datetime):
        return value.date().isoformat()

    if isinstance(value, _date_cls):
        return value.isoformat()

    # 2026/11/01、2026.11.01、2026年11月01日 → 2026-11-01
    normalized = (
        text.replace("/", "-")
        .replace(".", "-")
        .replace("年", "-")
        .replace("月", "-")
        .replace("日", "")
        .strip()
    )
    match = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", normalized)
    if not match:
        return None
    year, month, day = match.groups()
    try:
        return _date_cls(int(year), int(month), int(day)).isoformat()
    except ValueError:
        return None


def _like_escape(text):
    """转义 LIKE 里的通配符，避免用户输入的 % 和 _ 改变匹配范围"""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ==========================================
# 用户
# ==========================================
def find_user(username):
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            "SELECT username, password, role FROM users WHERE username = %s",
            (username,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def hash_password(password):
    """bcrypt 加盐哈希"""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def _is_hash(value):
    return bool(value) and value.startswith(("$2a$", "$2b$", "$2y$"))


def set_password(username, password):
    """把用户密码改成 bcrypt 哈希存储"""
    hashed = hash_password(password)
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("UPDATE users SET password = %s WHERE username = %s", (hashed, username))


def verify_login(username, password):
    """
    校验登录。返回 (user 或 None, 是否刚升级为哈希)
    兼容历史明文密码：校验通过后自动改写为 bcrypt 哈希。
    """
    user = find_user(username)
    if not user:
        return None, False

    stored = user.get("password") or ""
    if _is_hash(stored):
        try:
            ok = bcrypt.checkpw(password.encode("utf-8"), stored.encode("utf-8"))
        except ValueError:
            ok = False
        return (user if ok else None), False

    # 旧明文密码
    if stored == password:
        set_password(username, password)
        return user, True
    return None, False


def list_users():
    """列出所有用户（不含密码）"""
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT username, role FROM users ORDER BY username")
        return [dict(r) for r in cur.fetchall()]


def create_user(username, password, role):
    """
    新建用户。返回 (是否成功, 提示信息)
    用户名已存在时不覆盖，避免误改别人的密码。
    """
    username = (username or "").strip()
    if not username:
        return False, "用户名不能为空"
    if not password or len(password) < 6:
        return False, "密码至少 6 位"
    if find_user(username):
        return False, f"用户「{username}」已存在"

    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO users (username, password, role) VALUES (%s, %s, %s)",
            (username, hash_password(password), role),
        )
    return True, f"已创建用户「{username}」，角色：{role}"


def update_user_role(username, role):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("UPDATE users SET role = %s WHERE username = %s", (role, username))
        return cur.rowcount


def delete_user(username):
    """删除用户，返回是否删掉了"""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM users WHERE username = %s", (username,))
        return cur.rowcount > 0


def count_by_role(role):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM users WHERE role = %s", (role,))
        return cur.fetchone()[0]


def admin_count():
    return count_by_role("管理员")


# ==========================================
# 飞书身份绑定
# ==========================================
def find_user_by_feishu(open_id):
    """按飞书 open_id 找到对应的网页账号"""
    if not open_id:
        return None
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            "SELECT username, role FROM users WHERE feishu_open_id = %s", (open_id,)
        )
        row = cur.fetchone()
        return dict(row) if row else None


def bind_feishu(username, open_id):
    """把飞书 open_id 绑到网页账号上；一个飞书号只能绑一个账号"""
    if not username or not open_id:
        return False, "用户名和 open_id 都不能为空"

    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT username FROM users WHERE feishu_open_id = %s", (open_id,))
        row = cur.fetchone()
        if row and row["username"] != username:
            return False, f"这个飞书号已经绑定到「{row['username']}」了，请先解绑"

        cur.execute(
            "UPDATE users SET feishu_open_id = %s WHERE username = %s",
            (open_id, username),
        )
        if cur.rowcount == 0:
            return False, f"用户「{username}」不存在"
    return True, f"已把飞书号绑定到「{username}」"


def unbind_feishu(username):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE users SET feishu_open_id = NULL WHERE username = %s", (username,)
        )
        return cur.rowcount > 0


def list_feishu_bindings():
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            "SELECT username, role, feishu_open_id FROM users "
            "WHERE feishu_open_id IS NOT NULL ORDER BY username"
        )
        return [dict(r) for r in cur.fetchall()]


def find_username_by_open_id(open_id):
    u = find_user_by_feishu(open_id)
    return u["username"] if u else None


# ==========================================
# 对话记忆（网页和飞书共用）
# ==========================================
_chat_schema_ready = False
_chat_schema_lock = threading.Lock()


def ensure_chat_schema():
    """建对话表和飞书绑定字段（可重复执行，线程安全）"""
    global _chat_schema_ready
    if _chat_schema_ready:
        return
    # 加锁：避免多个请求并发时同时建索引，触发 pg_class 唯一约束冲突（曾导致 500）
    with _chat_schema_lock:
        if _chat_schema_ready:
            return
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS chat_messages (
                    id BIGSERIAL PRIMARY KEY,
                    conversation_key TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    channel TEXT,
                    created_at TIMESTAMPTZ DEFAULT now()
                )
                """
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_chat_key_id "
                "ON chat_messages (conversation_key, id)"
            )
            cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS feishu_open_id TEXT")
            cur.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_feishu_open_id "
                "ON users (feishu_open_id) WHERE feishu_open_id IS NOT NULL"
            )
        _chat_schema_ready = True


def save_chat(conversation_key, role, content, channel=None):
    ensure_chat_schema()
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO chat_messages (conversation_key, role, content, channel) "
            "VALUES (%s, %s, %s, %s)",
            (conversation_key, role, (content or "")[:8000], channel),
        )


def load_chat(conversation_key, limit=20):
    """取最近 limit 轮消息，转成模型能吃的格式（user/assistant 交替）"""
    ensure_chat_schema()
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            "SELECT role, content FROM ("
            "  SELECT id, role, content FROM chat_messages "
            "  WHERE conversation_key = %s AND role IN ('user','assistant') "
            "  ORDER BY id DESC LIMIT %s"
            ") t ORDER BY id",
            (conversation_key, limit),
        )
        return [{"role": r["role"], "content": r["content"]} for r in cur.fetchall()]


def chat_history(conversation_key, limit=50):
    """给界面展示用：带时间和渠道"""
    ensure_chat_schema()
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            "SELECT role, content, channel, created_at FROM ("
            "  SELECT id, role, content, channel, created_at FROM chat_messages "
            "  WHERE conversation_key = %s ORDER BY id DESC LIMIT %s"
            ") t ORDER BY id",
            (conversation_key, limit),
        )
        return [dict(r) for r in cur.fetchall()]


def clear_chat(conversation_key):
    ensure_chat_schema()
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM chat_messages WHERE conversation_key = %s", (conversation_key,))
        return cur.rowcount


def chat_stats():
    """统计有多少个会话、多少条消息"""
    ensure_chat_schema()
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            "SELECT count(DISTINCT conversation_key) AS conversations, count(*) AS messages "
            "FROM chat_messages"
        )
        return dict(cur.fetchone())


# ==========================================
# 发票
# ==========================================
def query_invoices(name):
    """
    按供应商名模糊查询（购买方 + 销售方都查），并做**供应商别名归一化匹配**：
    搜"滴滴"也能命中"北京滴滴出行科技有限公司"、"滴滴出行科技有限公司"等不同写法。

    返回 (匹配行列表, 库内现有销售方名称样例)
    """
    keyword = (name or "").strip()
    pattern = "%" + _like_escape(keyword) + "%"

    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cols = (
            '"发票号码", "开票日期", "价税合计", "购买方名称", "销售方名称", "发票类型", "原件路径"'
        )
        cur.execute(
            f'SELECT {cols} FROM invoices '
            'WHERE "购买方名称" ILIKE %s OR "销售方名称" ILIKE %s',
            (pattern, pattern),
        )
        rows = [dict(r) for r in cur.fetchall()]

        # 归一化别名匹配：把库里所有销售方名称取出来，找出与关键词"同一家公司"的
        if keyword:
            cur.execute(
                'SELECT DISTINCT "销售方名称" AS s FROM invoices '
                'WHERE "销售方名称" IS NOT NULL AND trim("销售方名称") <> \'\''
            )
            existing_names = [r["s"] for r in cur.fetchall()]
            aliases = [n for n in existing_names if invoice_parser.same_supplier(keyword, n)]

            def _key(item):
                # 优先用发票号码去重；没有号码时退回字段组合
                if item.get("发票号码"):
                    return item["发票号码"]
                return (
                    item.get("销售方名称"),
                    item.get("购买方名称"),
                    str(item.get("价税合计")),
                    str(item.get("开票日期")),
                )

            found = {_key(r) for r in rows}
            extra = [n for n in aliases if not any(r.get("销售方名称") == n for r in rows)]
            if extra:
                cur.execute(
                    f'SELECT {cols} FROM invoices WHERE "销售方名称" = ANY(%s)',
                    (extra,),
                )
                for r in cur.fetchall():
                    item = dict(r)
                    k = _key(item)
                    if k not in found:
                        found.add(k)
                        rows.append(item)

        samples = []
        if not rows:
            cur.execute(
                'SELECT DISTINCT "销售方名称" AS s FROM invoices '
                'WHERE "销售方名称" IS NOT NULL ORDER BY s LIMIT 20'
            )
            samples = [r["s"] for r in cur.fetchall()]

        return rows, samples


def quality_summary():
    """数据质量概览：总数、缺销售方名称的条数与金额"""
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            """
            SELECT
              count(*) AS total,
              count(*) FILTER (
                WHERE "销售方名称" IS NULL OR trim("销售方名称") = ''
              ) AS no_seller,
              coalesce(sum("价税合计") FILTER (
                WHERE "销售方名称" IS NULL OR trim("销售方名称") = ''
              ), 0) AS no_seller_amount,
              coalesce(sum("价税合计"), 0) AS total_amount,
              count(*) FILTER (
                WHERE "价税合计" IS NULL OR "价税合计" <= 0
              ) AS bad_amount
            FROM invoices
            """
        )
        return dict(cur.fetchone())


def all_invoices():
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute('SELECT * FROM invoices ORDER BY "开票日期" DESC NULLS LAST, id DESC')
        return [dict(r) for r in cur.fetchall()]


INVOICE_COLS = ["发票号码", "开票日期", "购买方名称", "销售方名称", "价税合计", "发票类型", "文件名"]


def ensure_file_columns():
    """给发票/回单表补上「原件路径」字段（老库升级用，可重复执行）"""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute('ALTER TABLE invoices ADD COLUMN IF NOT EXISTS "原件路径" TEXT')
        cur.execute(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema='public' AND table_name='bank_receipts'"
        )
        if cur.fetchone():
            cur.execute('ALTER TABLE bank_receipts ADD COLUMN IF NOT EXISTS "原件路径" TEXT')


def set_invoice_file(invoice_no, path):
    if not invoice_no or not path:
        return
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute('UPDATE invoices SET "原件路径"=%s WHERE "发票号码"=%s', (path, invoice_no))


def upsert_invoices(records):
    """
    批量写入发票，按发票号码去重（有则更新，无则插入）。
    没有发票号码的记录会被跳过（无法去重，写进去只会产生垃圾数据）。
    返回实际写入条数。
    """
    if not records:
        return 0
    ensure_file_columns()

    # 同一批次里发票号码可能重复，先合并，避免 ON CONFLICT 报错；顺便丢掉无号码的
    seen = {}
    for r in records:
        key = str(r.get("发票号码") or "").strip()
        if not key:
            continue
        seen[key] = r
    if not seen:
        return 0
    records = list(seen.values())

    values = []
    for r in records:
        values.append((
            r.get("发票号码"),
            _date(r.get("开票日期")),
            r.get("购买方名称"),
            r.get("销售方名称"),
            _num(r.get("价税合计")),
            r.get("发票类型"),
            r.get("文件名"),
            r.get("原件路径"),
        ))

    sql = (
        'INSERT INTO invoices ("发票号码","开票日期","购买方名称","销售方名称","价税合计","发票类型","文件名","原件路径") '
        "VALUES %s "
        'ON CONFLICT ("发票号码") DO UPDATE SET '
        '"开票日期" = EXCLUDED."开票日期", '
        '"购买方名称" = EXCLUDED."购买方名称", '
        '"销售方名称" = EXCLUDED."销售方名称", '
        '"价税合计" = EXCLUDED."价税合计", '
        '"发票类型" = EXCLUDED."发票类型", '
        '"文件名" = EXCLUDED."文件名", '
        '"原件路径" = COALESCE(EXCLUDED."原件路径", invoices."原件路径")'
    )

    with get_conn() as conn, conn.cursor() as cur:
        execute_values(cur, sql, values, page_size=100)
        return len(values)


def insert_transactions(records):
    """批量写入银行流水"""
    if not records:
        return 0
    values = [(r.get("交易备注"), _num(r.get("金额")), r.get("AI分类")) for r in records]
    sql = 'INSERT INTO transactions ("交易备注","金额","AI分类") VALUES %s'
    with get_conn() as conn, conn.cursor() as cur:
        execute_values(cur, sql, values, page_size=200)
        return len(values)


# ==========================================
# 工作台：待办 / 手记（多设备共享）
# ==========================================
_workspace_ready = False
_workspace_lock = threading.Lock()


def ensure_workspace_schema():
    """建待办表和手记表（可重复执行，线程安全）"""
    global _workspace_ready
    if _workspace_ready:
        return
    with _workspace_lock:
        if _workspace_ready:
            return
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS todos (
                    id BIGSERIAL PRIMARY KEY,
                    username TEXT NOT NULL,
                    text TEXT NOT NULL,
                    done BOOLEAN NOT NULL DEFAULT FALSE,
                    tag TEXT,
                    created_at TIMESTAMPTZ DEFAULT now(),
                    updated_at TIMESTAMPTZ DEFAULT now()
                )
                """
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_todos_user ON todos (username, id DESC)"
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS notes (
                    id BIGSERIAL PRIMARY KEY,
                    username TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT,
                    created_at TIMESTAMPTZ DEFAULT now(),
                    updated_at TIMESTAMPTZ DEFAULT now()
                )
                """
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_notes_user ON notes (username, id DESC)"
            )
        _workspace_ready = True


def list_todos(username):
    ensure_workspace_schema()
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            "SELECT id, text, done, tag, created_at FROM todos "
            "WHERE username = %s ORDER BY done ASC, id DESC",
            (username,),
        )
        rows = [dict(r) for r in cur.fetchall()]
    for r in rows:
        if r.get("created_at"):
            r["created_at"] = r["created_at"].isoformat()
    return rows


def add_todo(username, text, tag=None):
    ensure_workspace_schema()
    text = (text or "").strip()
    if not text:
        return None
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            "INSERT INTO todos (username, text, tag) VALUES (%s, %s, %s) "
            "RETURNING id, text, done, tag",
            (username, text[:200], tag),
        )
        return dict(cur.fetchone())


def update_todo(username, todo_id, done=None, text=None):
    ensure_workspace_schema()
    sets, values = [], []
    if done is not None:
        sets.append("done = %s")
        values.append(bool(done))
    if text is not None:
        sets.append("text = %s")
        values.append(str(text).strip()[:200])
    if not sets:
        return False
    sets.append("updated_at = now()")
    values.extend([todo_id, username])
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE todos SET " + ", ".join(sets) + " WHERE id = %s AND username = %s",
            values,
        )
        return cur.rowcount > 0


def delete_todo(username, todo_id):
    ensure_workspace_schema()
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM todos WHERE id = %s AND username = %s", (todo_id, username))
        return cur.rowcount > 0


def list_notes(username):
    ensure_workspace_schema()
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            "SELECT id, title, body, created_at FROM notes "
            "WHERE username = %s ORDER BY id DESC",
            (username,),
        )
        rows = [dict(r) for r in cur.fetchall()]
    for r in rows:
        if r.get("created_at"):
            r["created_at"] = r["created_at"].isoformat()
    return rows


def add_note(username, title, body=""):
    ensure_workspace_schema()
    title = (title or "").strip()
    if not title:
        return None
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            "INSERT INTO notes (username, title, body) VALUES (%s, %s, %s) "
            "RETURNING id, title, body",
            (username, title[:120], (body or "")[:4000]),
        )
        return dict(cur.fetchone())


def delete_note(username, note_id):
    ensure_workspace_schema()
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM notes WHERE id = %s AND username = %s", (note_id, username))
        return cur.rowcount > 0


def invoice_overview_stats():
    """财务总览：总额、张数、缺销售方、本月、最近 5 条"""
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            """
            SELECT
              count(*) AS total_count,
              coalesce(sum("价税合计"), 0) AS total_amount,
              count(*) FILTER (WHERE "销售方名称" IS NULL OR trim("销售方名称") = '') AS missing_seller,
              count(*) FILTER (WHERE "开票日期" >= date_trunc('month', current_date)) AS this_month_count,
              coalesce(sum("价税合计") FILTER (
                WHERE "开票日期" >= date_trunc('month', current_date)
              ), 0) AS this_month_amount
            FROM invoices
            """
        )
        stats = dict(cur.fetchone())
        cur.execute(
            'SELECT "发票号码","开票日期","销售方名称","价税合计" FROM invoices '
            'ORDER BY "开票日期" DESC NULLS LAST, id DESC LIMIT 5'
        )
        stats["recent"] = [dict(r) for r in cur.fetchall()]

    stats["total_amount"] = float(stats.get("total_amount") or 0)
    stats["this_month_amount"] = float(stats.get("this_month_amount") or 0)
    stats["total_count"] = int(stats.get("total_count") or 0)
    stats["missing_seller"] = int(stats.get("missing_seller") or 0)
    stats["this_month_count"] = int(stats.get("this_month_count") or 0)
    for r in stats["recent"]:
        if r.get("开票日期"):
            r["开票日期"] = str(r["开票日期"])
        r["价税合计"] = float(r.get("价税合计") or 0)
    return stats


def search_invoices(keyword="", limit=200, only_missing=False):
    """台账列表：关键词模糊搜索，可只看缺销售方的"""
    kw = (keyword or "").strip()
    sql = (
        'SELECT id,"发票号码","开票日期","购买方名称","销售方名称","价税合计","发票类型","原件路径" '
        "FROM invoices WHERE 1=1"
    )
    params = []
    if kw:
        pattern = "%" + _like_escape(kw) + "%"
        sql += ' AND ("发票号码" ILIKE %s OR "销售方名称" ILIKE %s OR "购买方名称" ILIKE %s)'
        params += [pattern, pattern, pattern]
    if only_missing:
        sql += " AND (\"销售方名称\" IS NULL OR trim(\"销售方名称\") = '')"
    sql += ' ORDER BY "开票日期" DESC NULLS LAST, id DESC LIMIT %s'
    params.append(max(1, min(int(limit or 200), 1000)))

    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, params)
        rows = [dict(r) for r in cur.fetchall()]
    for r in rows:
        if r.get("开票日期"):
            r["开票日期"] = str(r["开票日期"])
        r["价税合计"] = float(r.get("价税合计") or 0)
    return rows


# ==========================================
# 流水（银行/支付账单）
# ==========================================
def list_transactions(limit=500):
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            'SELECT id, "交易备注", "金额", "AI分类", created_at FROM transactions '
            "ORDER BY id DESC LIMIT %s",
            (max(1, min(int(limit or 500), 2000)),),
        )
        rows = [dict(r) for r in cur.fetchall()]
    for r in rows:
        r["金额"] = float(r.get("金额") or 0)
        if r.get("created_at"):
            r["created_at"] = r["created_at"].isoformat()
    return rows


def transaction_summary():
    """按 AI 分类汇总金额与笔数"""
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            """
            SELECT coalesce("AI分类", '未分类') AS name,
                   count(*) AS count,
                   coalesce(sum("金额"), 0) AS amount
            FROM transactions
            GROUP BY 1
            ORDER BY amount DESC
            """
        )
        rows = [dict(r) for r in cur.fetchall()]
        cur.execute('SELECT count(*) AS c, coalesce(sum("金额"),0) AS s FROM transactions')
        total = dict(cur.fetchone())
    for r in rows:
        r["amount"] = float(r.get("amount") or 0)
        r["count"] = int(r.get("count") or 0)
    return {
        "rows": rows,
        "total_count": int(total.get("c") or 0),
        "total_amount": float(total.get("s") or 0),
    }


def delete_transactions_by_ids(ids):
    ids = [int(i) for i in (ids or []) if str(i).isdigit()]
    if not ids:
        return 0
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM transactions WHERE id = ANY(%s)", (ids,))
        return cur.rowcount


# ==========================================
# 银行回单
# ==========================================
_receipts_ready = False
_receipts_lock = threading.Lock()


def ensure_receipts_schema():
    """建银行回单表（可重复执行，线程安全）"""
    global _receipts_ready
    if _receipts_ready:
        return
    with _receipts_lock:
        if _receipts_ready:
            return
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS bank_receipts (
                    id BIGSERIAL PRIMARY KEY,
                    "回单编号" TEXT NOT NULL UNIQUE,
                    "交易日期" DATE,
                    "付款方名称" TEXT,
                    "付款方账号" TEXT,
                    "收款方名称" TEXT,
                    "收款方账号" TEXT,
                    "金额" NUMERIC(14,2),
                    "用途" TEXT,
                    "摘要" TEXT,
                    "文件名" TEXT,
                    "原件路径" TEXT,
                    "发票号码" TEXT,
                    "对账状态" TEXT DEFAULT '未匹配',
                    created_at TIMESTAMPTZ DEFAULT now()
                )
                """
            )
            cur.execute(
                'CREATE INDEX IF NOT EXISTS idx_receipts_date ON bank_receipts ("交易日期" DESC)'
            )
            cur.execute(
                'CREATE INDEX IF NOT EXISTS idx_receipts_amount ON bank_receipts ("金额")'
            )
        _receipts_ready = True


def upsert_receipts(records):
    """按回单编号 upsert，返回写入条数"""
    ensure_receipts_schema()
    if not records:
        return 0

    rows = []
    for r in records:
        rows.append(
            (
                r.get("回单编号"),
                r.get("交易日期") or None,
                r.get("付款方名称") or None,
                r.get("付款方账号") or None,
                r.get("收款方名称") or None,
                r.get("收款方账号") or None,
                r.get("金额"),
                r.get("用途") or None,
                r.get("摘要") or None,
                r.get("文件名") or None,
                r.get("原件路径") or None,
            )
        )

    sql = """
        INSERT INTO bank_receipts
            ("回单编号", "交易日期", "付款方名称", "付款方账号",
             "收款方名称", "收款方账号", "金额", "用途", "摘要", "文件名", "原件路径")
        VALUES %s
        ON CONFLICT ("回单编号") DO UPDATE SET
            "交易日期" = EXCLUDED."交易日期",
            "付款方名称" = EXCLUDED."付款方名称",
            "付款方账号" = EXCLUDED."付款方账号",
            "收款方名称" = EXCLUDED."收款方名称",
            "收款方账号" = EXCLUDED."收款方账号",
            "金额" = EXCLUDED."金额",
            "用途" = EXCLUDED."用途",
            "摘要" = EXCLUDED."摘要",
            "文件名" = EXCLUDED."文件名",
            "原件路径" = COALESCE(EXCLUDED."原件路径", bank_receipts."原件路径")
    """
    with get_conn() as conn, conn.cursor() as cur:
        execute_values(cur, sql, rows)
        return len(rows)


def list_receipts(keyword="", limit=300):
    ensure_receipts_schema()
    kw = (keyword or "").strip()
    sql = (
        'SELECT id, "回单编号", "交易日期", "付款方名称", "收款方名称", '
        '"金额", "用途", "摘要", "对账状态", "发票号码", "原件路径" FROM bank_receipts WHERE 1=1'
    )
    params = []
    if kw:
        pattern = "%" + _like_escape(kw) + "%"
        sql += (
            ' AND ("回单编号" ILIKE %s OR "付款方名称" ILIKE %s OR '
            '"收款方名称" ILIKE %s OR "用途" ILIKE %s OR "摘要" ILIKE %s)'
        )
        params += [pattern] * 5
    sql += ' ORDER BY "交易日期" DESC NULLS LAST, id DESC LIMIT %s'
    params.append(max(1, min(int(limit or 300), 1000)))

    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, params)
        rows = [dict(r) for r in cur.fetchall()]
    for r in rows:
        r["金额"] = float(r.get("金额") or 0)
        if r.get("交易日期"):
            r["交易日期"] = str(r["交易日期"])
    return rows


def receipt_stats():
    ensure_receipts_schema()
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            'SELECT count(*) AS c, coalesce(sum("金额"), 0) AS s, '
            'count(*) FILTER (WHERE "对账状态" = \'已匹配\') AS matched '
            "FROM bank_receipts"
        )
        row = dict(cur.fetchone())
    return {
        "count": int(row.get("c") or 0),
        "amount": float(row.get("s") or 0),
        "matched": int(row.get("matched") or 0),
    }


def delete_receipts_by_ids(ids):
    ids = [int(i) for i in (ids or []) if str(i).isdigit()]
    if not ids:
        return 0
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM bank_receipts WHERE id = ANY(%s)", (ids,))
        return cur.rowcount


def reconcile_receipts(day_window=3, amount_tolerance=0.01):
    """
    发票 ↔ 银行回单 自动对账：
      金额相等（±0.01）+ 日期相差 ≤ day_window 天 → 标记回单为已匹配，并写回发票号码
    返回本次匹配明细和剩余未匹配清单。
    """
    ensure_receipts_schema()
    ensure_file_columns()

    matched = []
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            """
            SELECT id, "回单编号", "交易日期", "付款方名称", "收款方名称", "金额"
            FROM bank_receipts
            WHERE coalesce("对账状态", '未匹配') = '未匹配'
            ORDER BY "交易日期" NULLS LAST, id
            """
        )
        receipts = [dict(r) for r in cur.fetchall()]

        for rc in receipts:
            amount = float(rc.get("金额") or 0)
            if amount <= 0:
                continue

            cur.execute(
                """
                SELECT "发票号码", "开票日期", "销售方名称", "价税合计"
                FROM invoices
                WHERE abs(coalesce("价税合计", 0) - %s) <= %s
                  AND "开票日期" IS NOT NULL
                  AND %s IS NOT NULL
                  AND abs("开票日期" - %s::date) <= %s
                ORDER BY abs("开票日期" - %s::date), id
                LIMIT 1
                """,
                (
                    amount, amount_tolerance,
                    rc.get("交易日期"), rc.get("交易日期"), day_window,
                    rc.get("交易日期"),
                ),
            )
            hit = cur.fetchone()
            if not hit:
                continue

            cur.execute(
                'UPDATE bank_receipts SET "对账状态"=%s, "发票号码"=%s WHERE id=%s',
                ("已匹配", hit["发票号码"], rc["id"]),
            )
            matched.append(
                {
                    "回单编号": rc["回单编号"],
                    "回单日期": str(rc.get("交易日期") or ""),
                    "回单金额": amount,
                    "发票号码": hit["发票号码"],
                    "开票日期": str(hit.get("开票日期") or ""),
                    "销售方名称": hit.get("销售方名称"),
                }
            )

        # 未匹配回单
        cur.execute(
            'SELECT "回单编号", "交易日期", "付款方名称", "收款方名称", "金额" '
            'FROM bank_receipts WHERE coalesce("对账状态", \'未匹配\') <> \'已匹配\' '
            'ORDER BY "交易日期" DESC NULLS LAST LIMIT 100'
        )
        unmatched_receipts = [
            {
                "回单编号": r["回单编号"],
                "交易日期": str(r.get("交易日期") or ""),
                "付款方": r.get("付款方名称"),
                "收款方": r.get("收款方名称"),
                "金额": float(r.get("金额") or 0),
            }
            for r in cur.fetchall()
        ]

        # 未匹配发票（本月内、且没有对应回单的）
        cur.execute(
            """
            SELECT i."发票号码", i."开票日期", i."销售方名称", i."价税合计"
            FROM invoices i
            WHERE NOT EXISTS (
                SELECT 1 FROM bank_receipts b WHERE b."发票号码" = i."发票号码"
            )
            AND i."发票号码" NOT LIKE 'FAKE%'
            AND i."发票号码" NOT LIKE 'WEB%'
            AND i."发票号码" NOT LIKE 'NAV%'
            ORDER BY i."开票日期" DESC NULLS LAST, i.id DESC
            LIMIT 100
            """
        )
        unmatched_invoices = [
            {
                "发票号码": r["发票号码"],
                "开票日期": str(r.get("开票日期") or ""),
                "销售方名称": r.get("销售方名称"),
                "价税合计": float(r.get("价税合计") or 0),
            }
            for r in cur.fetchall()
        ]

    return {
        "matched": matched,
        "matched_count": len(matched),
        "unmatched_receipts": unmatched_receipts,
        "unmatched_invoices": unmatched_invoices,
    }


def reconcile_summary():
    """对账总览：发票 / 回单 / 流水 三方数量与金额"""
    ensure_receipts_schema()
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute('SELECT count(*) AS c, coalesce(sum("金额"),0) AS s, '
                    'count(*) FILTER (WHERE "对账状态"=\'已匹配\') AS m FROM bank_receipts')
        rc = dict(cur.fetchone())
        cur.execute('SELECT count(*) AS c, coalesce(sum("价税合计"),0) AS s FROM invoices '
                    'WHERE "发票号码" NOT LIKE \'FAKE%\' AND "发票号码" NOT LIKE \'WEB%\' '
                    'AND "发票号码" NOT LIKE \'NAV%\'')
        iv = dict(cur.fetchone())
        cur.execute('SELECT count(*) AS c, coalesce(sum("金额"),0) AS s FROM transactions')
        tx = dict(cur.fetchone())
    return {
        "invoices": {"count": int(iv["c"]), "amount": float(iv["s"])},
        "receipts": {
            "count": int(rc["c"]),
            "amount": float(rc["s"]),
            "matched": int(rc["m"]),
            "unmatched": int(rc["c"]) - int(rc["m"]),
        },
        "transactions": {"count": int(tx["c"]), "amount": float(tx["s"])},
    }


# ==========================================
# 图表数据
# ==========================================
def monthly_summary(months=12):
    """按月汇总发票金额与张数"""
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            """
            SELECT to_char(date_trunc('month', "开票日期"), 'YYYY-MM') AS month,
                   count(*) AS count,
                   coalesce(sum("价税合计"), 0) AS amount
            FROM invoices
            WHERE "开票日期" IS NOT NULL
            GROUP BY 1
            ORDER BY 1 DESC
            LIMIT %s
            """,
            (max(1, min(int(months or 12), 36)),),
        )
        rows = [dict(r) for r in cur.fetchall()]
    for r in rows:
        r["amount"] = float(r.get("amount") or 0)
        r["count"] = int(r.get("count") or 0)
    return list(reversed(rows))


# ==========================================
# 健康检查
# ==========================================
def ping():
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1")
        return cur.fetchone() is not None
