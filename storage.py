# -*- coding: utf-8 -*-
"""
PDF 原件存档：上传的发票/回单原件一律落盘保存，数据库只存相对路径。
目录结构：uploads/<kind>/<YYYY>/<MM>/<sha1前12位>_<安全文件名>.pdf
"""

import hashlib
import os
import re
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_ROOT = os.path.join(BASE_DIR, "uploads")

KINDS = {"invoices": "发票", "receipts": "银行回单", "reports": "财报"}


def _safe_name(name):
    name = os.path.basename(name or "file.pdf")
    name = re.sub(r"[^\w\u4e00-\u9fff.\-]+", "_", name)
    return name[:80] or "file.pdf"


def save_pdf(kind, filename, raw, invoice_no=""):
    """保存 PDF 原件，返回相对路径（存数据库用）"""
    if kind not in KINDS:
        raise ValueError(f"不支持的存档类型：{kind}")

    now = datetime.now()
    sub_dir = os.path.join(kind, now.strftime("%Y"), now.strftime("%m"))
    abs_dir = os.path.join(UPLOAD_ROOT, sub_dir)
    os.makedirs(abs_dir, exist_ok=True)

    digest = hashlib.sha1(raw).hexdigest()[:12]
    prefix = _safe_name(invoice_no) if invoice_no else ""
    safe = _safe_name(filename)
    fname = f"{digest}_{prefix}_{safe}" if prefix else f"{digest}_{safe}"
    abs_path = os.path.join(abs_dir, fname)

    if not os.path.exists(abs_path):
        tmp = abs_path + ".part"
        with open(tmp, "wb") as fh:
            fh.write(raw)
        os.replace(tmp, abs_path)

    return "/".join([sub_dir.replace(os.sep, "/"), fname])


def resolve(rel_path):
    """把数据库里的相对路径还原成绝对路径（并防止目录穿越）"""
    if not rel_path:
        return None
    rel_path = str(rel_path).replace("\\", "/").lstrip("/")
    abs_path = os.path.abspath(os.path.join(UPLOAD_ROOT, rel_path))
    root = os.path.abspath(UPLOAD_ROOT)
    if not abs_path.startswith(root + os.sep):
        return None
    return abs_path if os.path.isfile(abs_path) else None


def file_size(rel_path):
    p = resolve(rel_path)
    return os.path.getsize(p) if p else 0


def stats():
    """存档统计：份数 + 占用空间"""
    total = 0
    size = 0
    for root, _dirs, files in os.walk(UPLOAD_ROOT):
        for f in files:
            if f.lower().endswith(".pdf"):
                total += 1
                size += os.path.getsize(os.path.join(root, f))
    return {"files": total, "bytes": size, "mb": round(size / 1024 / 1024, 2)}
