# -*- coding: utf-8 -*-
"""
财务 AI 工作台 API（供「星旅工作台」改造后的前端调用）

设计：
  - 一个进程同时提供 API 和静态前端（省掉 Nginx）
  - 登录用用户名密码换 token，token 用 HMAC 签名，不需要存库
  - 数据全部来自 PostgreSQL，前端换设备也能看到同一份数据
  - AI 对话复用 agent.py，和网页/飞书共享同一段对话记忆

启动：
  .venv/bin/python -m uvicorn api_server:app --host 0.0.0.0 --port 8000
  或 systemctl start finance-api
"""

import base64
import hashlib
import hmac
import json
import os
import time

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

from fastapi import Depends, FastAPI, Header, HTTPException, Query  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import FileResponse, RedirectResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

import agent  # noqa: E402
import bitable  # noqa: E402
import db  # noqa: E402
import llm  # noqa: E402
import permissions  # noqa: E402
import push  # noqa: E402

# ==========================================
# 认证
# ==========================================
_secret_src = "|".join(
    [
        os.getenv("API_SECRET", ""),
        os.getenv("PGPASSWORD", ""),
        os.getenv("DEEPSEEK_API_KEY", ""),
    ]
)
SECRET = hashlib.sha256(_secret_src.encode("utf-8")).hexdigest().encode("utf-8")
TOKEN_TTL = 7 * 24 * 3600  # 7 天


def make_token(username, role):
    exp = int(time.time()) + TOKEN_TTL
    payload = f"{username}|{role}|{exp}"
    sig = hmac.new(SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    raw = f"{payload}|{sig}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def parse_token(token):
    if not token:
        return None
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8")
        username, role, exp, sig = raw.rsplit("|", 3)
    except Exception:
        return None
    payload = f"{username}|{role}|{exp}"
    expect = hmac.new(SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(sig, expect):
        return None
    if int(exp) < time.time():
        return None
    return {"username": username, "role": permissions.normalize_role(role)}


def current_user(authorization: str = Header(default="")):
    token = (authorization or "").replace("Bearer ", "").strip()
    info = parse_token(token)
    if not info:
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
    return info


# ==========================================
# 应用
# ==========================================
app = FastAPI(title="财务 AI 工作台", version="2.0", docs_url="/api/docs", redoc_url=None)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health():
    try:
        stats = db.invoice_overview_stats()
        return {
            "ok": True,
            "invoices": stats["total_count"],
            "amount": stats["total_amount"],
            "model": llm.describe(),
            "bitable": bitable.is_configured(),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/login")
def login(payload: dict):
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""
    if not username or not password:
        raise HTTPException(status_code=400, detail="请填写用户名和密码")

    user, _upgraded = db.verify_login(username, password)
    if not user:
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    role = permissions.normalize_role(user.get("role"))
    return {
        "ok": True,
        "token": make_token(user["username"], role),
        "username": user["username"],
        "role": role,
        "pages": [p.split(" ", 1)[-1] for p in permissions.allowed_pages(role)],
    }


@app.get("/api/me")
def me(user=Depends(current_user)):
    return {
        "username": user["username"],
        "role": user["role"],
        "pages": [p.split(" ", 1)[-1] for p in permissions.allowed_pages(user["role"])],
    }


# ==========================================
# 财务数据
# ==========================================
@app.get("/api/overview")
def overview(user=Depends(current_user)):
    try:
        return db.invoice_overview_stats()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/invoices")
def invoices(
    q: str = Query(default=""),
    limit: int = Query(default=200, ge=1, le=1000),
    missing: bool = Query(default=False),
    user=Depends(current_user),
):
    try:
        rows = db.search_invoices(keyword=q, limit=limit, only_missing=missing)
        return {
            "count": len(rows),
            "total": round(sum(r.get("价税合计") or 0 for r in rows), 2),
            "rows": rows,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/suppliers")
def suppliers(q: str = Query(default=""), user=Depends(current_user)):
    """按销售方汇总（用于图表）"""
    try:
        rows = db.search_invoices(keyword=q, limit=1000)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    agg = {}
    for r in rows:
        key = r.get("销售方名称") or "（未识别销售方）"
        item = agg.setdefault(key, {"name": key, "count": 0, "amount": 0.0})
        item["count"] += 1
        item["amount"] += r.get("价税合计") or 0
    data = sorted(agg.values(), key=lambda x: -x["amount"])
    return {"rows": data[:20]}


@app.get("/api/transactions")
def transactions(limit: int = Query(default=500, ge=1, le=2000), user=Depends(current_user)):
    """流水列表 + 按分类汇总"""
    try:
        rows = db.list_transactions(limit=limit)
        summary = db.transaction_summary()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return {"rows": rows, "summary": summary}


@app.post("/api/transactions/import")
def import_transactions(payload: dict, user=Depends(current_user)):
    """批量导入流水（备注 + 金额 + 可选分类）"""
    if not permissions.can_access(user["role"], "📈 流水智能分类"):
        raise HTTPException(status_code=403, detail="没有流水导入权限")

    records = payload.get("records") or []
    if not isinstance(records, list) or not records:
        raise HTTPException(status_code=400, detail="没有可导入的记录")

    clean = []
    for r in records:
        note = (r.get("交易备注") or "").strip()
        if not note:
            continue
        try:
            amount = float(r.get("金额") or 0)
        except (TypeError, ValueError):
            continue
        clean.append(
            {"交易备注": note[:200], "金额": amount, "AI分类": (r.get("AI分类") or None)}
        )

    if not clean:
        raise HTTPException(status_code=400, detail="记录格式不对（需要 交易备注 + 金额）")

    try:
        n = db.insert_transactions(clean)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return {"ok": True, "inserted": n}


@app.post("/api/transactions/classify")
def classify_transactions(payload: dict, user=Depends(current_user)):
    """用大模型把备注分类到固定类目"""
    if not permissions.can_access(user["role"], "📈 流水智能分类"):
        raise HTTPException(status_code=403, detail="没有权限")

    remarks = [str(x)[:80] for x in (payload.get("remarks") or []) if str(x).strip()]
    if not remarks:
        raise HTTPException(status_code=400, detail="没有需要分类的备注")
    remarks = remarks[:80]

    categories = ["餐饮", "交通", "办公", "工资", "采购", "娱乐", "其他"]
    prompt = (
        "请把下列消费备注分类到这些类目之一：" + "、".join(categories) + "。"
        "只返回 JSON 对象，键是备注原文，值是类目，不要解释。\n备注："
        + json.dumps(remarks, ensure_ascii=False)
    )
    try:
        text = llm.chat_text(prompt, temperature=0.1)
        mapping = llm.parse_json_reply(text, default={})
        if not isinstance(mapping, dict):
            mapping = {}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"分类失败：{exc}")

    # 兜底：没分出来的标为其他
    result = {r: mapping.get(r, "其他") for r in remarks}
    return {"mapping": result, "categories": categories}


@app.post("/api/chat")
def chat(payload: dict, user=Depends(current_user)):
    message = (payload.get("message") or "").strip()
    if not message:
        raise HTTPException(status_code=400, detail="消息不能为空")

    conv_key = f"user:{user['username']}"
    try:
        outcome = agent.run(conv_key, message, channel="web")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    return {
        "answer": outcome["answer"],
        "tools": [{"name": t["name"], "args": t["args"]} for t in outcome["tools"]],
        "error": outcome["error"],
    }


@app.post("/api/invoices")
def create_invoice(payload: dict, user=Depends(current_user)):
    """网页手工新增一条发票（字段会做清洗和校验）"""
    if not permissions.can_access(user["role"], "🧾 批量发票识别台账"):
        raise HTTPException(status_code=403, detail="没有录入权限")

    number = (payload.get("发票号码") or "").strip()
    if not number:
        raise HTTPException(status_code=400, detail="发票号码不能为空")

    record = {
        "发票号码": number,
        "开票日期": payload.get("开票日期"),
        "购买方名称": payload.get("购买方名称"),
        "销售方名称": payload.get("销售方名称"),
        "价税合计": payload.get("价税合计"),
        "发票类型": payload.get("发票类型") or "增值税电子普通发票",
        "文件名": payload.get("文件名") or f"{number}.pdf",
    }
    try:
        n = db.upsert_invoices([record])
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    return {"ok": n > 0, "upserted": n, "number": number}


@app.get("/api/chat/history")
def chat_history(limit: int = Query(default=30, ge=1, le=200), user=Depends(current_user)):
    try:
        rows = db.chat_history(f"user:{user['username']}", limit=limit)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    out = []
    for r in rows:
        created = r.get("created_at")
        out.append(
            {
                "role": r["role"],
                "content": r["content"],
                "channel": r.get("channel"),
                "time": created.isoformat() if hasattr(created, "isoformat") else str(created or ""),
            }
        )
    return {"rows": out}


# ==========================================
# 待办
# ==========================================
@app.get("/api/todos")
def todos(user=Depends(current_user)):
    try:
        return {"rows": db.list_todos(user["username"])}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/todos")
def add_todo(payload: dict, user=Depends(current_user)):
    row = db.add_todo(user["username"], payload.get("text"), payload.get("tag"))
    if not row:
        raise HTTPException(status_code=400, detail="内容不能为空")
    return {"ok": True, "row": row}


@app.patch("/api/todos/{todo_id}")
def patch_todo(todo_id: int, payload: dict, user=Depends(current_user)):
    ok = db.update_todo(
        user["username"], todo_id, done=payload.get("done"), text=payload.get("text")
    )
    return {"ok": ok}


@app.delete("/api/todos/{todo_id}")
def remove_todo(todo_id: int, user=Depends(current_user)):
    return {"ok": db.delete_todo(user["username"], todo_id)}


# ==========================================
# 手记
# ==========================================
@app.get("/api/notes")
def notes(user=Depends(current_user)):
    try:
        return {"rows": db.list_notes(user["username"])}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/notes")
def add_note(payload: dict, user=Depends(current_user)):
    row = db.add_note(user["username"], payload.get("title"), payload.get("body"))
    if not row:
        raise HTTPException(status_code=400, detail="标题不能为空")
    return {"ok": True, "row": row}


@app.delete("/api/notes/{note_id}")
def remove_note(note_id: int, user=Depends(current_user)):
    return {"ok": db.delete_note(user["username"], note_id)}


# ==========================================
# 飞书多维表格
# ==========================================
@app.get("/api/bitable/status")
def bitable_status(user=Depends(current_user)):
    if not bitable.is_configured():
        return {"configured": False}
    try:
        return {
            "configured": True,
            "records": bitable.count_records(),
            "table": bitable.describe(),
        }
    except Exception as exc:
        return {"configured": True, "error": str(exc)}


@app.post("/api/bitable/sync")
def bitable_sync(user=Depends(current_user)):
    if not permissions.can_access(user["role"], "🧾 批量发票识别台账"):
        raise HTTPException(status_code=403, detail="没有同步权限")
    try:
        created, skipped, errors = bitable.sync_all(only_missing=True)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    if errors:
        push.send_alert("多维表格同步失败", "\n".join(errors)[:500])
    return {"created": created, "skipped": skipped, "errors": errors}


@app.post("/api/push/report")
def push_report(user=Depends(current_user)):
    ok, msg = push.send_summary()
    return {"ok": ok, "msg": msg}


# ==========================================
# 静态前端（星旅工作台改造成的财务工作台）
# ==========================================
FRONTEND_CANDIDATES = [
    os.path.join(BASE_DIR, "frontend", "star-voyage"),
    os.path.join(BASE_DIR, "frontend"),
]
FRONTEND_DIR = next(
    (p for p in FRONTEND_CANDIDATES if os.path.isfile(os.path.join(p, "index.html"))),
    FRONTEND_CANDIDATES[-1],
)
if os.path.isdir(FRONTEND_DIR):
    app.mount("/app", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")


@app.get("/")
def index():
    # 必须重定向到 /app/，否则 index.html 里的相对路径（./finance.js）会 404
    if os.path.isdir(FRONTEND_DIR):
        return RedirectResponse("/app/")
    return RedirectResponse("/api/docs")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")
