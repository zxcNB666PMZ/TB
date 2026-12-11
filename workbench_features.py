from fastapi import Request
from invoice_filters import where_clause
import statement_templates
"""8000-only additions. Shared Streamlit modules and configuration stay untouched."""
import csv
import io
import logging
import threading
from functools import lru_cache

from fastapi import Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from psycopg2.extras import RealDictCursor

import bitable
import db
import llm
import permissions
import push

CHAT_PAGE = "🤖 AI Agent 智能对话"
FLOW_PAGE = "📈 流水智能分类"
RECEIPT_PAGE = "🏦 银行回单识别"
_reports = {}
_reports_lock = threading.Lock()


def csv_response(rows, fields, name):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(fields)
    for row in rows:
        # Keep exported user text from becoming a spreadsheet formula.
        values = []
        for key in fields:
            v = row.get(key)
            if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")):
                v = "'" + v
            values.append(v)
        writer.writerow(values)
    return Response(("\ufeff" + out.getvalue()).encode("utf-8"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})


def read_statement(name, raw):
    import pandas as pd
    if len(raw) > 15 * 1024 * 1024:
        raise HTTPException(413, "流水文件不能超过 15MB")
    suffix = name.lower().rsplit(".", 1)[-1]
    try:
        if suffix in ("xlsx", "xls"):
            frame = pd.read_excel(io.BytesIO(raw), dtype=str, keep_default_na=False)
        elif suffix in ("csv", "txt"):
            text = None
            for encoding in ("utf-8-sig", "gb18030"):
                try:
                    text = raw.decode(encoding)
                    break
                except UnicodeDecodeError:
                    continue
            if text is None:
                raise ValueError("无法解码，请另存为 UTF-8 CSV")
            try:
                delimiter = csv.Sniffer().sniff(text[:8192], delimiters=",;\t").delimiter
            except csv.Error:
                delimiter = ","
            frame = pd.read_csv(io.StringIO(text), sep=delimiter, dtype=str,
                                keep_default_na=False)
        else:
            raise HTTPException(400, "支持 CSV、XLSX、XLS 文件")
    except ImportError as exc:
        raise HTTPException(503, "服务器缺少 Excel 读取依赖，请联系管理员") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, f"流水文件读取失败：{exc}") from exc
    if frame.empty:
        raise HTTPException(400, "文件没有数据行")
    if len(frame) > 10000:
        raise HTTPException(400, "单次最多导入 10000 行，请拆分文件")
    return {"headers": [str(c) for c in frame.columns],
            "rows": frame.fillna("").astype(str).values.tolist(), "count": len(frame)}


def report_status(username):
    try:
        import langchain_huggingface  # noqa
        import langchain_chroma  # noqa
        import langchain_text_splitters  # noqa
        available, reason = True, ""
    except ImportError:
        available = False
        reason = "与原版相同：服务器未安装向量模型，财报 PDF 检索暂不可用；发票与回单不受影响。"
    with _reports_lock:
        state = _reports.get(username, {})
        return {"available": available, "reason": reason,
                "chunks": state.get("chunks", 0), "filename": state.get("filename", ""),
                "storage": "仅当前服务运行期间保留，服务重启后需重新上传"}


@lru_cache(maxsize=1)
def embeddings():
    from langchain_huggingface import HuggingFaceEmbeddings
    return HuggingFaceEmbeddings(model_name="BAAI/bge-small-zh-v1.5")


def rag_tools(username):
    with _reports_lock:
        store = _reports.get(username, {}).get("store")
    if not store:
        return [], {}

    def search(args):
        docs = store.similarity_search(str(args.get("query", "")), k=3)
        return "\n\n".join(d.page_content for d in docs) or "没有检索到相关内容"

    return [{"type": "function", "function": {
        "name": "search_financial_report", "description": "检索当前用户上传的财报 PDF 内容。",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}},
                       "required": ["query"]}}}], {"search_financial_report": search}


def register_features(app, current_user, require_admin, require_page):
    @app.delete("/api/chat/history")
    def clear_history(payload: dict, user=Depends(current_user)):
        require_page(user, CHAT_PAGE)
        if payload.get("confirm") != "CLEAR":
            raise HTTPException(400, "请确认清空对话")
        return {"deleted": db.clear_chat(f"user:{user['username']}")}

    @app.post("/api/chat/push")
    def push_answer(payload: dict, user=Depends(current_user)):
        require_page(user, CHAT_PAGE)
        text = str(payload.get("text") or "").strip()
        if not text or len(text) > 20000:
            raise HTTPException(400, "回答内容为空或超过 20000 字")
        with db.get_conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT feishu_open_id FROM users WHERE username=%s", (user["username"],))
            row = cur.fetchone()
        oid = row[0] if row else None
        if not oid:
            raise HTTPException(400, "请先让管理员绑定你的飞书账号")
        import requests
        from feishu_notify import get_token
        response = requests.post("https://open.feishu.cn/open-apis/im/v1/messages",
            params={"receive_id_type": "open_id"},
            headers={"Authorization": "Bearer " + get_token()},
            json={"receive_id": oid, "msg_type": "text", "content": __import__('json').dumps({"text": text}, ensure_ascii=False)}, timeout=20)
        result = response.json()
        return {"ok": response.ok and result.get("code") == 0, "msg": result.get("msg", "")}

    @app.get("/api/workspace/status")
    def workspace_status(user=Depends(current_user)):
        with db.get_conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT feishu_open_id FROM users WHERE username=%s", (user["username"],))
            row = cur.fetchone()
        data = {"model": llm.describe(), "feishu_bound": bool(row and row[0]),
                "roles": [{"role": r, "pages": pages} for r, pages in permissions.role_summary()]}
        if permissions.can_manage_users(user["role"]):
            data["chat"] = db.chat_stats()
            users = db.list_users()
            data["users"] = {"total": len(users), "roles": {
                role: sum(permissions.normalize_role(u.get("role")) == role for u in users)
                for role in permissions.ALL_ROLES}}
        return data

    @app.get("/api/history/summary")
    def history_summary(user=Depends(current_user)):
        quality = db.quality_summary()
        with db.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('SELECT count(DISTINCT "开票日期") AS days FROM invoices')
            days = cur.fetchone()["days"]
            cur.execute('SELECT coalesce(nullif(trim("购买方名称"),\'\'),\'（未识别购买方）\') AS name, '
                        'count(*) AS count, coalesce(sum("价税合计"),0) AS amount FROM invoices GROUP BY 1 ORDER BY amount DESC')
            buyers = [dict(r) for r in cur.fetchall()]
            cur.execute('SELECT "开票日期" AS day, count(*) AS count, coalesce(sum("价税合计"),0) AS amount '
                        'FROM invoices WHERE "开票日期" IS NOT NULL GROUP BY 1 ORDER BY 1')
            daily = [dict(r) for r in cur.fetchall()]
        return {"quality": quality, "days": days, "buyers": buyers, "daily": daily}

    @app.get("/api/recon/details")
    def recon_details(user=Depends(current_user)):
        require_page(user, "🔗 发票回单对账")
        with db.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('SELECT * FROM bank_receipts ORDER BY "交易日期" DESC NULLS LAST, id DESC')
            receipts = [dict(r) for r in cur.fetchall()]
        matched = [r for r in receipts if r.get("对账状态") == "已匹配"]
        numbers = {r.get("发票号码") for r in matched}
        return {"summary": db.reconcile_summary(), "matched": matched,
                "unmatched_receipts": [r for r in receipts if r.get("对账状态") != "已匹配"],
                "unmatched_invoices": [r for r in db.all_invoices() if r.get("发票号码") not in numbers
                    and not str(r.get("发票号码") or "").startswith(("FAKE", "WEB", "NAV"))]}

    @app.get("/api/invoices/export")
    def export_invoices(request: Request, user=Depends(current_user)):
        where,params=where_clause(request.query_params)
        with db.get_conn() as conn,conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('SELECT * FROM invoices'+where+' ORDER BY "入账日期" DESC NULLS LAST,id DESC',params)
            rows=[dict(r) for r in cur.fetchall()]
        return csv_response(rows, ["入账日期", "开票日期", "发票号码", "销售方名称", "销售方纳税人识别号", "购买方名称", "购买方纳税人识别号", "价税合计", "发票类型", "文件名"], "invoices")

    @app.get("/api/invoices/page")
    def invoice_page(request: Request, limit: int = Query(100, ge=1, le=500),
                     offset: int = Query(0, ge=0), user=Depends(current_user)):
        where,params=where_clause(request.query_params)
        with db.get_conn() as conn,conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('SELECT count(*) AS count, coalesce(sum("价税合计"),0) AS total FROM invoices'+where,params)
            stats=dict(cur.fetchone())
            cur.execute('SELECT * FROM invoices'+where+' ORDER BY "入账日期" DESC NULLS LAST,id DESC LIMIT %s OFFSET %s',params+[limit,offset])
            rows=[dict(r) for r in cur.fetchall()]
        return {**stats,"rows":rows}

    @app.post("/api/transactions/preview")
    def preview_statement(file: UploadFile = File(...), user=Depends(current_user)):
        require_page(user, FLOW_PAGE)
        return statement_templates.preview(file.filename or "",file.file.read(15 * 1024 * 1024 + 1),read_statement)

    @app.get("/api/transactions/export")
    def export_transactions(user=Depends(current_user)):
        require_page(user, FLOW_PAGE)
        return csv_response(statement_templates.list_rows(),statement_templates.EXPORT_FIELDS,"transactions")

    @app.get("/api/receipts/export")
    def export_receipts(q: str = "", user=Depends(current_user)):
        require_page(user, RECEIPT_PAGE)
        with db.get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('SELECT * FROM bank_receipts ORDER BY "交易日期" DESC NULLS LAST, id DESC')
            rows = [dict(r) for r in cur.fetchall()]
        if q:
            rows = [r for r in rows if any(q.casefold() in str(r.get(k) or "").casefold()
                    for k in ("回单编号", "付款方名称", "收款方名称", "用途", "摘要"))]
        return csv_response(rows, ["交易日期", "回单编号", "付款方名称", "付款方账号", "收款方名称", "收款方账号", "金额", "用途", "摘要", "对账状态"], "bank-receipts")

    @app.get("/api/bitable/check")
    def check_bitable(user=Depends(current_user)):
        require_admin(user)
        return {"checks": [{"name": n, "ok": ok, "detail": detail} for n, ok, detail in bitable.self_check()]}

    @app.get("/api/bitable/fields")
    def bitable_fields(user=Depends(current_user)):
        require_admin(user)
        if not bitable.is_configured():
            raise HTTPException(400, "尚未配置多维表格")
        return {"rows": [{"name": f.get("field_name"), "type": f.get("type")} for f in bitable.list_fields()]}

    @app.post("/api/rag/upload")
    def upload_report(file: UploadFile = File(...), user=Depends(current_user)):
        require_page(user, CHAT_PAGE)
        status = report_status(user["username"])
        if not status["available"]:
            raise HTTPException(503, status["reason"])
        raw = file.file.read(15 * 1024 * 1024 + 1)
        if not (file.filename or "").lower().endswith(".pdf") or len(raw) > 15 * 1024 * 1024:
            raise HTTPException(400, "请上传 15MB 以内的财报 PDF")
        import pdfplumber
        from langchain_text_splitters import RecursiveCharacterTextSplitter
        from langchain_chroma import Chroma
        import uuid
        try:
            with pdfplumber.open(io.BytesIO(raw)) as pdf:
                text = "\n".join(p.extract_text() or "" for p in pdf.pages)
            if not text.strip():
                raise HTTPException(400, "PDF 没有文字层，请使用电子版财报")
            chunks = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50).split_text(text)
            store = Chroma.from_texts(chunks, embeddings(), collection_name="report_" + uuid.uuid4().hex)
            with _reports_lock:
                previous = _reports.pop(user["username"], None)
                _reports[user["username"]] = {"store": store, "chunks": len(chunks), "filename": file.filename}
            if previous:
                previous["store"].delete_collection()
            return report_status(user["username"])
        except HTTPException:
            raise
        except Exception as exc:
            logging.exception("财报上传失败")
            raise HTTPException(500, "财报解析失败，请在系统日志查看原因") from exc
