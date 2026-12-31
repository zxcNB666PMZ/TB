# -*- coding: utf-8 -*-
"""
财务 AI 工作台 API（供「星旅工作台」改造后的前端调用）

设计：
  - 一个进程同时提供 API 和静态前端（省掉 Nginx）
  - 登录用用户名密码换 token，token 用 HMAC 签名，不需要存库
  - 数据全部来自 PostgreSQL，前端换设备也能看到同一份数据
  - AI 对话复用 agent.py，和网页/飞书共享同一段对话记忆

启动：
  .venv/bin/python -m uvicorn api_server:app --host 127.0.0.1 --port 8000
  或 systemctl start finance-api
"""

import base64
import hashlib
import hmac
import json
import os
import time
import logging
import sys

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(BASE_DIR, "api_vendor"))
load_dotenv(os.path.join(BASE_DIR, ".env"))

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile  # noqa: E402
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, RedirectResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

import agent  # noqa: E402
import bitable  # noqa: E402
import db  # noqa: E402
import llm  # noqa: E402
import permissions  # noqa: E402
import push  # noqa: E402
import email_accounts  # noqa: E402
import invoice_booking
import ledger_history
import admin_ops
import vip
import shop_module
import statement_templates
import cashflow_analysis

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
    version = email_accounts.session_version(username)
    payload = f"{username}|{role}|{exp}|{version}"
    sig = hmac.new(SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    raw = f"{payload}|{sig}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def parse_token(token):
    if not token:
        return None
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8")
        parts = raw.split('|')
        if len(parts) == 5:
            username, role, exp, version, sig = parts
            payload = f"{username}|{role}|{exp}|{version}"
        elif len(parts) == 4:
            username, role, exp, sig = parts
            version = '0'
            payload = f"{username}|{role}|{exp}"
        else:
            return None
        expiry = int(exp)
        generation = int(version)
    except Exception:
        return None
    expect = hmac.new(SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(sig, expect):
        return None
    if expiry < time.time():
        return None
    return {"username": username, "role": permissions.normalize_role(role), "session_version": generation}


def authenticate_header(authorization):
    token = (authorization or "").replace("Bearer ", "").strip()
    info = parse_token(token)
    if not info:
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
    # Role changes and account deletion take effect without waiting for token expiry.
    account = db.find_user(info["username"])
    if not account:
        raise HTTPException(status_code=401, detail="账号已不存在，请重新登录")
    if info['session_version'] != email_accounts.session_version(info['username']):
        raise HTTPException(status_code=401, detail="密码已更新，请重新登录")
    info["role"] = permissions.normalize_role(account.get("role"))
    return info


def current_user(request: Request):
    # Middleware authenticates before parsing uploads. Fall back for non-API mounts.
    return getattr(request.state, 'identity', None) or authenticate_header(request.headers.get('authorization',''))


# ==========================================
# 应用
# ==========================================
from contextlib import asynccontextmanager  # noqa: E402


@asynccontextmanager
async def lifespan(_app):
    """启动时把表建好，避免并发首请求时抢着建索引（曾导致偶发 500）"""
    try:
        db.ping()
        db.ensure_chat_schema()
        db.ensure_workspace_schema()
        db.ensure_receipts_schema()
        db.ensure_file_columns()
        email_accounts.ensure_schema()
        invoice_booking.ensure_schema()
        statement_templates.ensure_schema()
        cashflow_analysis.ensure_schema()
        ledger_history.ensure_schema()
        admin_ops.ensure_schema()
        vip.ensure_schema()
        shop_module.ensure_schema()
        print("[startup] 数据库连接正常，表结构已就绪", flush=True)
    except Exception:
        logging.exception("8000 数据库初始化失败")
        raise
    yield


app = FastAPI(
    title="财务 AI 工作台",
    version="2.0",
    docs_url=None,
    openapi_url=None,
    redoc_url=None,
    lifespan=lifespan,
)

EXPENSIVE_PATHS = {
    '/api/chat','/api/invoices/extract','/api/receipts/extract',
    '/api/rag/upload','/api/transactions/classify','/api/bitable/sync',
}
PUBLIC_API = {
    ('GET','/api/health'), ('POST','/api/login'), ('GET','/api/auth/config'),
    ('POST','/api/auth/register/code'), ('POST','/api/auth/register/verify'),
    ('POST','/api/auth/reset/code'), ('POST','/api/auth/reset/verify'),
    ('POST','/api/shop/afdian/webhook'),
}


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse({'detail':'请求参数格式不正确'},status_code=422)


@app.exception_handler(HTTPException)
async def api_exception(request, exc):
    if exc.status_code>=500:
        logging.error('API error %s %s',exc.status_code,request.url.path)
    detail='服务暂时不可用，请稍后重试' if exc.status_code>=500 else exc.detail
    return JSONResponse({'detail':detail},status_code=exc.status_code,headers=exc.headers)


@app.middleware("http")
async def protect(request, call_next):
    path=request.url.path
    is_api=path.startswith('/api/')
    origin=request.headers.get('origin')
    own_origin=str(request.base_url).rstrip('/')
    if is_api and origin and origin!=own_origin:
        return JSONResponse({'detail':'不允许跨站访问'},403)
    if is_api and request.method in ('POST','PUT','PATCH','DELETE'):
        size=request.headers.get('content-length','0')
        if 'transfer-encoding' in request.headers or not size.isascii() or not size.isdigit() or len(size)>10:
            return JSONResponse({'detail':'请提供有效的请求长度'},400)
        cap=65536 if (request.method,path) in PUBLIC_API else 25*1024*1024
        if int(size)>cap:
            return JSONResponse({'detail':'请求内容过大'},413)
    try:
        if is_api and (request.method,path) not in PUBLIC_API:
            request.state.identity=await run_in_threadpool(
                authenticate_header,request.headers.get('authorization',''))
            if request.method=='POST' and path in EXPENSIVE_PATHS:
                await run_in_threadpool(email_accounts.rate_limit,
                    'workload:'+request.state.identity['username'],30,60)
        response=await call_next(request)
    except HTTPException as exc:
        response=await api_exception(request,exc)
    except Exception:
        logging.exception("请求失败：%s %s", request.method, path)
        response=JSONResponse({'detail':'服务暂时不可用'},500)
    if is_api:
        response.headers['Cache-Control']='no-store'
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['Content-Security-Policy']="frame-ancestors 'none'; object-src 'none'; base-uri 'self'"
    return response


app.add_middleware(TrustedHostMiddleware,allowed_hosts=[
    '127.0.0.1','localhost','8.140.220.172','pmzfinance.online','www.pmzfinance.online'])


def require_page(user, page):
    if not permissions.can_access(user["role"], page):
        raise HTTPException(status_code=403, detail="当前角色没有此功能的权限")


@app.get("/api/health")
def health():
    try:
        if db.ping():
            return {"ok": True}
    except Exception:
        logging.exception("数据库健康检查失败")
    return JSONResponse({"ok":False},status_code=503)


@app.post("/api/login")
def login(payload: dict, request: Request):
    try:
        result = authenticate_login(payload, request)
    except HTTPException as exc:
        admin_ops.record(request, payload.get('username'), exc.status_code)
        raise
    except Exception:
        admin_ops.record(request, payload.get('username'), 500)
        raise
    admin_ops.record(request, result['username'], 200)
    return result


def authenticate_login(payload, request):
    username = payload.get("username") or ""
    password = payload.get("password") or ""
    if not isinstance(username,str) or not isinstance(password,str) or len(username)>254 or len(password.encode('utf-8'))>72:
        raise HTTPException(status_code=400, detail="账号或密码格式不正确")
    username = username.strip()
    if '@' in username:
        username = username.lower()
    email_accounts.limit_login(request,username)
    if not username or not password:
        raise HTTPException(status_code=400, detail="请填写用户名和密码")

    user, _upgraded = db.verify_login(email_accounts.resolve_login(username), password)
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
        rows = invoice_booking.list_rows(q,limit,missing)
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
    require_page(user, "📈 流水智能分类")
    try:
        rows = statement_templates.list_rows(limit=limit)
        summary = db.transaction_summary()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return {"rows": rows, "summary": summary,"directions":statement_templates.direction_summary()}


@app.post("/api/invoices/extract")
def extract_invoices(files: list[UploadFile] = File(...), user=Depends(current_user)):
    """
    上传 PDF 发票 → 提取文字 → AI 抽取字段 → 返回结构化结果（不入库）

    注意：这里必须是普通的 def（不是 async def）。
    pdfplumber 解析和大模型调用都是阻塞操作，写成 async def 会卡住整个事件循环，
    导致同一时间其他请求（比如台账列表）全部排队、页面显示"加载中"转圈。
    写成 def 后 FastAPI 会自动放到线程池执行，互不影响。
    """
    if not permissions.can_access(user["role"], "🧾 批量发票识别台账"):
        raise HTTPException(status_code=403, detail="没有发票识别权限")

    import io

    import pdfplumber

    import invoice_parser

    prompt_tpl = (
        "你是一个专业的财务票据识别助手。请从以下发票文本中提取关键信息，并严格返回 JSON 格式：\n"
        '{{"发票号码": "发票号码", "开票日期": "YYYY-MM-DD", "购买方名称": "公司名", '
        '"销售方名称": "公司名", "购买方纳税人识别号": "税号或null", "销售方纳税人识别号": "税号或null", "价税合计": 123.45, "发票类型": "增值税专票/普票/其他"}}\n'
        "没有找到的项填 null，金额必须是纯数字，不要任何解释。\n发票文本：{text}"
    )

    results = []
    for up in files[:20]:
        name = up.filename or "未命名.pdf"
        try:
            up.file.seek(0)
            raw = up.file.read()
        except Exception as exc:
            logging.exception("读取失败")
            results.append({"file": name, "error": "读取失败"})
            continue

        if len(raw) > 15 * 1024 * 1024:
            results.append({"file": name, "error": "文件超过 15MB"})
            continue
        if not name.lower().endswith(".pdf"):
            results.append({"file": name, "error": "只支持 PDF 文件"})
            continue

        # 原件一律落盘保存（识别失败也保留）
        archive = ""
        try:
            import storage

            archive = storage.save_pdf("invoices", name, raw)
        except Exception as exc:
            print(f"[extract] 原件存档失败 {name}: {exc}", flush=True)

        try:
            with pdfplumber.open(io.BytesIO(raw)) as pdf:
                text = "".join((page.extract_text() or "") for page in pdf.pages)
        except Exception as exc:
            logging.exception("PDF 解析失败")
            results.append({"file": name, "error": "PDF 解析失败"})
            continue

        if not text.strip():
            results.append({"file": name, "error": "PDF 没有文字层（扫描件/照片无法识别）"})
            continue

        try:
            reply = llm.chat_text(prompt_tpl.format(text=text[:2000]), temperature=0.1)
            data = llm.parse_json_reply(reply, default={})
        except Exception as exc:
            logging.exception("AI 提取失败")
            results.append({"file": name, "error": "AI 提取失败"})
            continue

        if not isinstance(data, dict) or not data:
            results.append({"file": name, "error": "AI 未返回可解析的字段"})
            continue

        data["文件名"] = name
        data["原件路径"] = archive
        try:
            record = invoice_parser.clean_invoice_record(data)
            for key in ['购买方纳税人识别号','销售方纳税人识别号']:
                record[key] = str(data[key]).strip().upper() if data.get(key) else None
            if archive:
                record["原件路径"] = archive
            problems = invoice_parser.validate_invoice_record(record)
        except Exception as exc:
            logging.exception("字段清洗失败")
            results.append({"file": name, "error": "字段清洗失败"})
            continue

        results.append({"file": name, "record": record, "problems": problems})

    ok = sum(1 for r in results if r.get("record"))
    print(f"[extract] 收到 {len(files)} 个文件，成功识别 {ok} 个", flush=True)
    for r in results:
        if r.get("error"):
            print(f"[extract] {r.get('file')} 失败：{r['error']}", flush=True)
    return {"results": results, "ok_count": ok, "total": len(results)}


@app.post("/api/invoices/batch")
def batch_invoices(payload: dict, user=Depends(current_user)):
    """批量入库（供识别结果确认后调用）"""
    if not permissions.can_access(user["role"], "🧾 批量发票识别台账"):
        raise HTTPException(status_code=403, detail="没有入库权限")

    records = payload.get("records") or []
    if not isinstance(records, list) or not records:
        raise HTTPException(status_code=400, detail="没有可入库的记录")

    import invoice_parser
    clean = [{**invoice_parser.clean_invoice_record(r), "原件路径": r.get("原件路径")}
             for r in records if isinstance(r, dict) and str(r.get("发票号码") or "").strip()]
    if not clean:
        raise HTTPException(status_code=400, detail="所有记录都缺发票号码，无法入库")

    try:
        n = invoice_booking.upsert(records, allow_update=user['role']=='管理员',actor=user['username'])
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    return {"ok": True, "upserted": n, "skipped": len(records) - n,
            "warnings": ['重复编号已跳过，只有管理员可以修改已有发票'] if n<len(clean) else []}


@app.post("/api/transactions/import")
def import_transactions(payload: dict, user=Depends(current_user)):
    """批量导入流水（备注 + 金额 + 可选分类）"""
    if not permissions.can_access(user["role"], "📈 流水智能分类"):
        raise HTTPException(status_code=403, detail="没有流水导入权限")

    records = payload.get("records") or []
    if not isinstance(records, list) or not records:
        raise HTTPException(status_code=400, detail="没有可导入的记录")

    n,skipped=statement_templates.insert(records)
    return {"ok":True,"inserted":n,"skipped":skipped}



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
    require_page(user, "🤖 AI Agent 智能对话")
    message = (payload.get("message") or "").strip()
    if not message:
        raise HTTPException(status_code=400, detail="消息不能为空")

    conv_key = f"user:{user['username']}"
    try:
        from workbench_features import rag_tools
        extra_tools, extra_handlers = rag_tools(user["username"])
        outcome = agent.run(conv_key, message, channel="web",
                            extra_tools=extra_tools, extra_handlers=extra_handlers)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    return {
        "answer": outcome["answer"],
        "tools": [{"name": t["name"], "args": t["args"], "result": str(t.get("result", ""))} for t in outcome["tools"]],
        "error": outcome["error"],
        "meta": outcome.get("meta"),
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
        n = invoice_booking.upsert([{**record, "入账日期": payload.get("入账日期"),
                                    "购买方纳税人识别号": payload.get("购买方纳税人识别号"),
                                    "销售方纳税人识别号": payload.get("销售方纳税人识别号")}],allow_update=user['role']=='管理员',actor=user['username'])
        if n == 0:
            raise HTTPException(409,'发票号码已存在，只有管理员可以修改已有发票')
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    return {"ok": n > 0, "upserted": n, "number": number}


@app.get("/api/chat/history")
def chat_history(limit: int = Query(default=30, ge=1, le=200), user=Depends(current_user)):
    require_page(user, "🤖 AI Agent 智能对话")
    try:
        rows = db.chat_history(f"user:{user['username']}", limit=limit)
    except Exception as exc:
        logging.exception("读取对话历史失败")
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
        logging.exception("飞书连接失败")
        return {"configured": True, "error": "飞书连接失败"}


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
    require_page(user, "🧾 批量发票识别台账")
    ok, msg = push.send_summary()
    return {"ok": ok, "msg": msg}


# ==========================================
# 图表数据
# ==========================================
@app.get("/api/charts/monthly")
def charts_monthly(months: int = Query(default=12, ge=1, le=36), user=Depends(current_user)):
    try:
        return {"rows": db.monthly_summary(months=months)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# ==========================================
# 用户与权限（仅管理员）
# ==========================================
def require_admin(user):
    if not permissions.can_manage_users(user["role"]):
        raise HTTPException(status_code=403, detail="只有管理员可以管理用户")


@app.get("/api/users")
def users(user=Depends(current_user)):
    require_admin(user)
    try:
        rows = db.list_users()
        bindings = db.list_feishu_bindings()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    bound = {b["username"]: b["feishu_open_id"] for b in bindings}
    with db.get_conn() as conn,conn.cursor() as cur:
        cur.execute('SELECT username,email FROM api_email_aliases')
        emails=dict(cur.fetchall())
        cur.execute("""SELECT username,max(expires),max(expires)>now()
                       FROM api_vip_history WHERE username IS NOT NULL GROUP BY username""")
        memberships={name:(expiry,active) for name,expiry,active in cur.fetchall()}
    return {
        "rows": [
            {
                "username": u["username"],
                "role": permissions.normalize_role(u.get("role")),
                "feishu": bound.get(u["username"]),
                "email": emails.get(u['username']) or (u['username'] if '@' in u['username'] else None),
                "vip_expires": memberships.get(u['username'],(None,False))[0],
                "vip_active": memberships.get(u['username'],(None,False))[1],
            }
            for u in rows
        ],
        "roles": permissions.ALL_ROLES,
    }


@app.post("/api/users")
def create_user(payload: dict, user=Depends(current_user)):
    require_admin(user)
    ok, msg = db.create_user(
        payload.get("username"), payload.get("password"),
        permissions.normalize_role(payload.get("role")),
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "msg": msg}


@app.patch("/api/users/{username}")
def patch_user(username: str, payload: dict, user=Depends(current_user)):
    require_admin(user)

    role = payload.get("role")
    if role:
        current = db.find_user(username)
        if not current:
            raise HTTPException(status_code=404, detail="用户不存在")
        if (
            permissions.normalize_role(current.get("role")) == "管理员"
            and permissions.normalize_role(role) != "管理员"
            and db.admin_count() <= 1
        ):
            raise HTTPException(status_code=400, detail="不能降级最后一个管理员")
        db.update_user_role(username, permissions.normalize_role(role))

    pwd = payload.get("password")
    if pwd:
        if len(pwd) < 6:
            raise HTTPException(status_code=400, detail="密码至少 6 位")
        db.set_password(username, pwd)
        email_accounts.revoke_sessions(username)

    feishu = payload.get("feishu_open_id")
    if feishu is not None:
        if feishu == "":
            db.unbind_feishu(username)
        else:
            ok, msg = db.bind_feishu(username, feishu.strip())
            if not ok:
                raise HTTPException(status_code=400, detail=msg)

    return {"ok": True}


@app.delete("/api/users/{username}")
def remove_user(username: str, user=Depends(current_user)):
    require_admin(user)
    if username == user["username"]:
        raise HTTPException(status_code=400, detail="不能删除自己")
    target = db.find_user(username)
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    if permissions.normalize_role(target.get("role")) == "管理员" and db.admin_count() <= 1:
        raise HTTPException(status_code=400, detail="不能删除最后一个管理员")
    deleted = db.delete_user(username)
    if deleted:
        email_accounts.revoke_sessions(username)
    return {"ok": deleted}


# ==========================================
# 财报检索（RAG）
# ==========================================
@app.get("/api/rag/status")
def rag_status(user=Depends(current_user)):
    """服务器是否装了向量模型（决定财报检索是否可用）"""
    require_page(user, "🤖 AI Agent 智能对话")
    from workbench_features import report_status
    return report_status(user["username"])


# ==========================================
# 银行回单：识别 / 入库 / 查询
# ==========================================
@app.get("/api/recon/summary")
def recon_summary(user=Depends(current_user)):
    require_page(user, "🔗 发票回单对账")
    try:
        return db.reconcile_summary()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/recon/run")
def recon_run(payload: dict | None = None, user=Depends(current_user)):
    """执行自动对账：金额相等 + 日期相差不超过 N 天"""
    require_page(user, "🔗 发票回单对账")
    payload = payload or {}
    try:
        day_window = int(payload.get("day_window") or 3)
        result = db.reconcile_receipts(day_window=max(0, min(day_window, 30)))
        result["summary"] = db.reconcile_summary()
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# ==========================================
# 原件存档：下载 / 统计
# ==========================================
@app.get("/api/files")
def download_file(path: str = Query(default=""), user=Depends(current_user)):
    """按数据库里的相对路径取回 PDF 原件（已防目录穿越）"""
    import storage

    abs_path = storage.resolve(path)
    root = os.path.realpath(storage.UPLOAD_ROOT)
    resolved = os.path.realpath(abs_path) if abs_path else ''
    if not resolved.startswith(root + os.sep) or not resolved.lower().endswith('.pdf'):
        raise HTTPException(status_code=404, detail="原件不存在或已被清理")
    category=os.path.relpath(resolved,root).split(os.sep)[0]
    if category=='receipts':
        require_page(user,'🏦 银行回单识别')
    elif category=='invoices':
        require_page(user,'🗄️ 历史数据查询')
    else:
        raise HTTPException(404,detail="原件不存在或已被清理")

    from fastapi.responses import FileResponse

    return FileResponse(
        resolved, media_type="application/pdf", filename=os.path.basename(resolved)
    )


@app.get("/api/files/stats")
def file_stats(user=Depends(current_user)):
    import storage

    return storage.stats()


# ==========================================
# 银行回单：识别 / 入库 / 查询
# ==========================================
@app.post("/api/receipts/extract")
def extract_receipts(files: list[UploadFile] = File(...), user=Depends(current_user)):
    """上传银行回单 PDF → 提取文字 → AI 抽字段 → 返回结果（不入库）"""
    if not permissions.can_access(user["role"], "🏦 银行回单识别"):
        raise HTTPException(status_code=403, detail="没有回单识别权限")

    import io

    import pdfplumber

    import receipt_parser

    results = []
    for up in files[:20]:
        name = up.filename or "未命名.pdf"
        try:
            up.file.seek(0)
            raw = up.file.read()
        except Exception as exc:
            logging.exception("读取失败")
            results.append({"file": name, "error": "读取失败"})
            continue

        if len(raw) > 15 * 1024 * 1024:
            results.append({"file": name, "error": "文件超过 15MB"})
            continue
        if not name.lower().endswith(".pdf"):
            results.append({"file": name, "error": "只支持 PDF 文件"})
            continue

        # 原件一律落盘保存（识别失败也保留）
        archive = ""
        try:
            import storage

            archive = storage.save_pdf("receipts", name, raw)
        except Exception as exc:
            print(f"[receipts] 原件存档失败 {name}: {exc}", flush=True)

        try:
            with pdfplumber.open(io.BytesIO(raw)) as pdf:
                text = "".join((page.extract_text() or "") for page in pdf.pages)
        except Exception as exc:
            logging.exception("PDF 解析失败")
            results.append({"file": name, "error": "PDF 解析失败"})
            continue

        if not text.strip():
            results.append({"file": name, "error": "PDF 没有文字层（扫描件需 OCR）"})
            continue

        try:
            reply = llm.chat_text(receipt_parser.build_prompt(text), temperature=0.1)
            data = llm.parse_json_reply(reply, default={})
        except Exception as exc:
            logging.exception("AI 提取失败")
            results.append({"file": name, "error": "AI 提取失败"})
            continue

        if not isinstance(data, dict) or not data:
            results.append({"file": name, "error": "AI 未返回可解析字段"})
            continue

        data["文件名"] = name
        data["原件路径"] = archive
        try:
            record = receipt_parser.clean_receipt_record(data)
            if archive:
                record["原件路径"] = archive
            problems = receipt_parser.validate_receipt_record(record)
        except Exception as exc:
            logging.exception("字段清洗失败")
            results.append({"file": name, "error": "字段清洗失败"})
            continue

        results.append({"file": name, "record": record, "problems": problems})

    ok = sum(1 for r in results if r.get("record"))
    print(f"[receipts] 收到 {len(files)} 个回单，成功识别 {ok} 个", flush=True)
    for r in results:
        if r.get("error"):
            print(f"[receipts] {r.get('file')} 失败：{r['error']}", flush=True)
    return {"results": results, "ok_count": ok, "total": len(results)}


@app.post("/api/receipts/batch")
def batch_receipts(payload: dict, user=Depends(current_user)):
    """识别结果确认后批量入库（按回单编号 upsert）"""
    if not permissions.can_access(user["role"], "🏦 银行回单识别"):
        raise HTTPException(status_code=403, detail="没有回单入库权限")

    records = payload.get("records") or []
    if not isinstance(records, list) or not records:
        raise HTTPException(status_code=400, detail="没有可入库的回单")

    import receipt_parser
    cleaned = [{**receipt_parser.clean_receipt_record(r), "原件路径": r.get("原件路径")}
               for r in records if isinstance(r, dict) and str(r.get("回单编号") or "").strip()]
    clean = list({r["回单编号"]: r for r in cleaned}.values())
    if not clean:
        raise HTTPException(status_code=400, detail="所有回单都缺回单编号")

    try:
        n = db.upsert_receipts(clean)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return {"ok": True, "upserted": n, "skipped": len(records) - len(clean)}


@app.get("/api/receipts")
def receipts(
    q: str = Query(default=""),
    limit: int = Query(default=300, ge=1, le=1000),
    user=Depends(current_user),
):
    """回单列表 + 统计"""
    require_page(user, "🏦 银行回单识别")
    try:
        rows = db.list_receipts(keyword=q, limit=limit)
        stats = db.receipt_stats()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return {"rows": rows, "stats": stats, "count": len(rows)}


@app.delete("/api/receipts")
def remove_receipts(payload: dict, user=Depends(current_user)):
    require_admin(user)
    ids = payload.get("ids") or []
    return ledger_history.remove('bank_receipts',ids,user)


# ==========================================
# 系统日志（仅管理员）
# ==========================================
LOG_SERVICES = {
    "api": "finance-api",
    "web": "finance-ai",
    "bot": "finance-bot",
    "backup": "finance-backup",
    "healthcheck": "finance-healthcheck",
}


@app.get("/api/logs")
def system_logs(
    service: str = Query(default="api"),
    lines: int = Query(default=120, ge=20, le=500),
    keyword: str = Query(default=""),
    user=Depends(current_user),
):
    """读取 systemd 日志（服务名走白名单，不会执行任意命令）"""
    require_admin(user)

    unit = LOG_SERVICES.get(service)
    if not unit:
        raise HTTPException(status_code=400, detail="不支持的服务名")

    import subprocess

    cmd = [
        "journalctl", "-u", unit, "-n", str(lines),
        "--no-pager", "--output=short-iso",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=20)
        text = proc.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="读取日志超时")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"读取日志失败：{exc}")

    rows = [line for line in text.splitlines() if line.strip()]

    # 关键词过滤（纯字符串匹配，不安全字符直接忽略）
    kw = "".join(ch for ch in (keyword or "") if ch.isalnum() or ch in "-_.中" or "\u4e00" <= ch <= "\u9fff")
    if kw:
        low = kw.lower()
        rows = [r for r in rows if low in r.lower()]

    return {
        "service": service,
        "unit": unit,
        "count": len(rows),
        "lines": rows,
        "remaining": proc.returncode if hasattr(proc, "returncode") else 0,
    }


# ==========================================
# 静态前端（星旅工作台改造成的财务工作台）
# ==========================================
from workbench_features import register_features  # noqa: E402
register_features(app, current_user, require_admin, require_page)
email_accounts.register(app, current_user, require_admin, SECRET)
invoice_booking.register_admin_routes(app,current_user,require_admin)
ledger_history.register(app,current_user,require_admin)
admin_ops.register(app,current_user,require_admin)
vip.register(app,current_user,require_page)
shop_module.register(app,current_user,require_admin)
from workbench_features import csv_response
statement_templates.register(app,current_user,require_page,csv_response)
cashflow_analysis.register(app,current_user,require_page)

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
    raise HTTPException(404,'未安装工作台前端')


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="info")
