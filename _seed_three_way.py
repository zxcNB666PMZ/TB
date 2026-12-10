# -*- coding: utf-8 -*-
"""
生成三方测试数据：
  - 8 张滴滴发票，合计 ¥320（40 元 × 8）
  - 8 张对应银行回单（金额/日期一致）
  - 8 条对应流水
  - 2 张没有回单的星巴克发票（用于展示未匹配差异）
在服务器上以 .venv/bin/python 运行。
"""

from datetime import date, timedelta

import db

print("=== 1. 生成滴滴 8 张发票 + 回单 + 流水 ===")
base = date(2026, 12, 1)
invoices, receipts, txs = [], [], []
for i in range(8):
    d = base + timedelta(days=i)
    amt = 40.00
    inv_no = f"TESTDIDI{i + 1:03d}"
    invoices.append(
        {
            "发票号码": inv_no,
            "开票日期": d.isoformat(),
            "购买方名称": "北京示例科技有限公司",
            "销售方名称": "北京滴滴出行科技有限公司",
            "价税合计": amt,
            "发票类型": "增值税电子普通发票",
            "文件名": f"{inv_no}.pdf",
        }
    )
    receipts.append(
        {
            "回单编号": f"RCPT{i + 1:03d}",
            "交易日期": d.isoformat(),
            "付款方名称": "北京示例科技有限公司",
            "付款方账号": "6222020200112345678",
            "收款方名称": "北京滴滴出行科技有限公司",
            "收款方账号": "1109012345678901",
            "金额": amt,
            "用途": "差旅费报销",
            "摘要": f"滴滴打车 {d.month}月{d.day}日",
            "文件名": f"RCPT{i + 1:03d}.pdf",
        }
    )
    txs.append(
        {
            "交易备注": f"滴滴出行 打车费 {d.isoformat()}",
            "金额": amt,
            "AI分类": "交通",
        }
    )

print("  发票写入:", db.upsert_invoices(invoices))
print("  回单写入:", db.upsert_receipts(receipts))
print("  流水写入:", db.insert_transactions(txs))

print()
print("=== 2. 生成 2 张无回单的星巴克发票（制造差异）===")
extra = [
    {
        "发票号码": "TESTSTAR001",
        "开票日期": "2026-12-03",
        "购买方名称": "北京示例科技有限公司",
        "销售方名称": "星巴克咖啡（北京）有限公司",
        "价税合计": 58.00,
        "发票类型": "增值税电子普通发票",
        "文件名": "TESTSTAR001.pdf",
    },
    {
        "发票号码": "TESTSTAR002",
        "开票日期": "2026-12-04",
        "购买方名称": "北京示例科技有限公司",
        "销售方名称": "星巴克咖啡（北京）有限公司",
        "价税合计": 42.00,
        "发票类型": "增值税电子普通发票",
        "文件名": "TESTSTAR002.pdf",
    },
]
print("  写入:", db.upsert_invoices(extra))

print()
print("=== 3. 校验总量 ===")
print("  概览:", db.invoice_overview_stats())
print("  回单:", db.receipt_stats())
