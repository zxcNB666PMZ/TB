# -*- coding: utf-8 -*-
"""
银行回单解析：把大模型返回的原始 JSON 清洗成规范记录
（金额去千分位/货币符号、日期统一 YYYY-MM-DD、空字段整理）
"""

import hashlib
import re

FIELDS = [
    "回单编号",
    "交易日期",
    "付款方名称",
    "付款方账号",
    "收款方名称",
    "收款方账号",
    "金额",
    "用途",
    "摘要",
]

TEXT_FIELDS = ["回单编号", "付款方名称", "付款方账号", "收款方名称", "收款方账号", "用途", "摘要"]


def _clean_text(value, limit=200):
    if value is None:
        return ""
    text = str(value).strip()
    text = re.sub(r"\s+", " ", text)
    if text.lower() in ("null", "none", "n/a", "-", "无"):
        return ""
    return text[:limit]


def _clean_amount(value):
    """把 ¥1,234.56 / 1234.56元 / (1234.56) 统一成 float"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    text = str(value)
    negative = "(" in text or "-" in text
    digits = re.sub(r"[^\d.]", "", text)
    parts = digits.split(".")
    if not digits:
        return None
    if len(parts) > 2:
        digits = parts[0] + "." + "".join(parts[1:])
    try:
        amount = round(float(digits), 2)
    except ValueError:
        return None
    return -amount if negative else amount


def _clean_date(value):
    """2026年12月5日 / 2026-12-05 / 2026/12/05 / 20261205 → 2026-12-05"""
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    m = re.search(r"(\d{4})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})", text)
    if m:
        y, mo, d = m.groups()
        return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", text)
    if m:
        y, mo, d = m.groups()
        return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"
    return text[:20]


def _auto_id(record):
    """没有回单编号时，用关键字段生成稳定编号，避免重复入库"""
    key = "|".join(
        [
            record.get("交易日期", ""),
            record.get("付款方账号", ""),
            record.get("收款方账号", ""),
            f'{record.get("金额") or 0:.2f}',
            record.get("付款方名称", ""),
            record.get("收款方名称", ""),
        ]
    )
    return "AUTO" + hashlib.md5(key.encode("utf-8")).hexdigest()[:16].upper()


def clean_receipt_record(raw):
    """把模型输出清洗成可直接入库的字典"""
    raw = raw or {}
    record = {}

    for field in TEXT_FIELDS:
        record[field] = _clean_text(raw.get(field))

    record["交易日期"] = _clean_date(raw.get("交易日期"))
    record["金额"] = _clean_amount(raw.get("金额"))

    if not record["回单编号"]:
        record["回单编号"] = _auto_id(record)

    recorder = _clean_text(raw.get("文件名"))
    if recorder:
        record["文件名"] = recorder

    return record


def validate_receipt_record(record):
    """返回问题列表（空列表=正常）"""
    problems = []
    if not record.get("交易日期"):
        problems.append("缺交易日期")
    if record.get("金额") is None:
        problems.append("缺金额")
    elif record["金额"] <= 0:
        problems.append("金额为 0 或负数")
    if not record.get("付款方名称") and not record.get("收款方名称"):
        problems.append("付款方/收款方都没识别到")
    if not record.get("用途") and not record.get("摘要"):
        problems.append("缺用途/摘要")
    return problems


def build_prompt(text):
    return (
        "你是银行回单识别助手。从下面的银行电子回单文本里提取字段，只返回 JSON，不要解释：\n"
        '{"回单编号": "回单号/业务流水号", "交易日期": "YYYY-MM-DD", '
        '"付款方名称": "付款单位名称", "付款方账号": "付款方账号", '
        '"收款方名称": "收款单位名称", "收款方账号": "收款方账号", '
        '"金额": 1234.56, "用途": "用途/交易用途", "摘要": "摘要/备注"}\n'
        "金额必须是纯数字（去掉￥、元、千分位逗号）；没找到的字段填 null。\n"
        f"回单文本：{text[:2000]}"
    )
