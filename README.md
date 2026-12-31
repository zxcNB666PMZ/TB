# 💼 星屿财务工作台 · 财务 AI 智能分析助手

面向企业内部协作的财务工作台。财务人员可以从发票和银行回单原件追查一笔支出，也可以导入流水，按月核对收支、分类变化和预算执行情况。管理员在同一工作台审批账号、管理会员并核对商城订单。

**新版工作台**：服务启动后访问 [本机 8000 工作台](http://127.0.0.1:8000/app/)（需本机运行服务或已配置端口转发）。商城与财务功能共用登录和 PostgreSQL，无需单独部署商城。

**原版界面**：Streamlit 运行在 `8501`，下文的商城与会员功能仅在新版工作台提供。

**💬 飞书机器人：** 飞书内搜索「TB 机器人」直接对话

---

## ✨ 8000 工作台功能

| 入口 | 可以做什么 |
|---|---|
| 发票台账 | 批量识别发票、提取购销方税号、保存和下载原件，按入账日期排序及筛选。管理员可修改、删除和查看变更记录。 |
| 银行回单与对账 | 识别银行回单，对照发票查看匹配结果，跟进待核对项目。 |
| 流水与预算 | 导入银行及支付平台账单，查看分类占比、月度趋势，设置月度和分类预算，比较预算与实际支出。 |
| 用户与权限 | 邮箱验证码注册、管理员审批、密码找回；按用户查看角色、VIP 状态和到期时间。 |
| 系统管理 | 查看登录时间、IP、登录结果、操作记录和回收站，检查服务器 CPU、内存与磁盘使用率。 |

### 会员中心

有效会员在顶部显示金色头像和 VIP 标识。进入 **会员中心 → 选择月份 → 生成报告**，可查看收支与结余环比、支出增减最多的分类、近半年收支表，并下载 TXT 报告。缺少可比较的流水时，报告会提示无法比较。

会员可通过支付核验或兑换码开通。月卡、季卡、年卡分别对应 30、90、365 天，续费从现有到期时间累加。**会员身份不改变工作台权限**：月报仍需流水访问权限，购买会员不能绕过账号审批。

### 商城与订单

1. 登录后在 **商城首页** 选择已开售的会员卡，生成付款绑定码。
2. 在爱发电选择对应方案，将绑定码原样填写到订单留言中，核对金额后付款。
3. 回到 **订单查询**，输入爱发电订单号。服务器核对支付状态、方案、实付金额和账号绑定后开通会员。同一笔订单重复核验不会重复增加时长。
4. 买家可查看本账号最近 30 笔已核验订单。漏填留言或核验失败时，先联系管理员核对，不要重复付款。

| 商城管理入口 | 管理员功能 |
|---|---|
| 商品管理 | 维护商品、价格、库存、展示状态、爱发电链接和方案 ID。 |
| 订单与收入 | 按订单号、账号、商品、月份、来源或退款状态筛选；查看绑定账号与到期时间，汇总实付、退款和扣退款后金额，导出筛选结果为 CSV。 |
| 兑换码 | 按会员卡类型批量生成和导出兑换码，单批最多 500 枚。 |
| 兑换码台账 | 按批次、兑换状态筛选，用导出文件行号定位兑换码，查看兑换账号、兑换时间和本次兑换后的到期时间。 |

**对账口径**：爱发电核验和手工登记分开标识。手工登记只记账、扣库存，不发放会员。标记退款不执行转账，也不自动撤销会员。收入汇总未扣平台费用，实际结算和提现以爱发电后台为准。

## 🤖 AI 与财务分析

| 模块 | 说明 |
|---|---|
| 🧾 **批量发票识别** | 上传电子发票 PDF，GLM 自动抽取发票号码 / 日期 / 购销方 / 金额，按发票号码去重入库 |
| 🗄️ **历史台账** | 全部发票结构化展示，支持按公司、日期筛选 |
| 📊 **BI 看板** | Plotly 交互图表：供应商支出占比、开票趋势、月度汇总 |
| 🤖 **AI 财务 Agent** | ReAct 循环 + Function Calling，自主调用数据库查询、计算器、飞书文档读取 |
| 💬 **飞书机器人** | 长连接接入飞书，同事在飞书里直接问「滴滴花了多少」→ 实时查库回答 |
| 📈 **流水智能分类** | 上传银行/微信/支付宝流水 Excel，AI 按备注语义自动打标签 |
| 📚 **财报问答（可选）** | 上传财报 PDF 构建向量库，Agent 检索后回答（需向量模型，2G 内存机器默认关闭） |

---

## 🏗️ 系统架构

```mermaid
graph TD
    U1 -->|8000| API[FastAPI 财务工作台]
    API --> DB
    API --> SHOP[商城与会员]
    SHOP -->|核验订单| PAY[爱发电]
    U1[浏览器] -->|8501| WEB[Streamlit 网页]
    U2[飞书客户端] -->|长连接| BOT[飞书机器人]
    WEB --> AGENT[ReAct Agent]
    BOT --> TZ[智谱 GLM-4-Flash]
    AGENT --> TZ
    AGENT -->|Function Call| DB[(PostgreSQL)]
    BOT -->|Function Call| DB
    WEB -->|pdfplumber| PDF[发票 PDF]
    DB --> CHART[Plotly 图表]
    CHART --> WEB
```

工作台、Streamlit 和飞书机器人可部署在同一台服务器。爱发电是可选的外部支付服务。

---

## 🧰 技术栈

| 层 | 技术 |
|---|---|
| 新版工作台 | FastAPI、Uvicorn、JavaScript、Vue（商城） |
| 原版界面 | Streamlit 1.65 |
| 大模型 | 智谱 GLM-4-Flash（Function Calling / ReAct） |
| 数据库 | PostgreSQL 14 + psycopg2 连接池 |
| 文档解析 | pdfplumber、pandas、openpyxl |
| 可视化 | Plotly |
| 飞书 | lark-oapi（WebSocket 长连接，无需公网回调地址） |
| 部署 | Ubuntu 22.04 + systemd + 阿里云 ECS |

---

## 📁 目录结构

```
.
├── app.py                  # Streamlit 网页（本地开发版）
├── bot_server.py           # 飞书机器人（本地 SQLite 版）
├── mcp_server.py           # MCP 工具服务（SSE，端口 8000）
├── feishu_reader.py        # 飞书文档读取（docx / wiki）
├── start_all.bat           # Windows 一键启动（MCP + 网页 + 机器人）
├── stop_all.bat            # Windows 一键停止
└── server/                 # ★ 服务器部署包（阿里云实际运行版本）
    ├── app.py              #   网页版（PostgreSQL）
    ├── bot_server.py       #   飞书机器人（PostgreSQL）
    ├── api_server.py       #   可选：只读数据 API（供外部调用）
    ├── db.py               #   数据库访问层
    ├── schema.sql          #   建表脚本
    ├── requirements.txt    #   依赖（不含 PyTorch）
    ├── finance-ai.service  #   systemd：网页
    ├── finance-bot.service #   systemd：机器人
    └── README.md           #   服务器部署详细说明
```

> `main` 分支保留早期 Streamlit Cloud 版本（已停用）；线上服务以 `server/` 为准。

---

## 🚀 服务器部署

### 新版工作台（8000）

准备好 PostgreSQL、项目依赖和环境变量后，在项目根目录运行：

```bash
python -m uvicorn api_server:app --host 127.0.0.1 --port 8000
```

如果同时启动 MCP 服务，请为两个进程分配不同端口。商城收款按需配置 `AFDIAN_USER_ID`、`AFDIAN_TOKEN` 和 `AFDIAN_ENABLED`；方案与价格核对完成前保持收款关闭。

### 原版界面与基础环境

完整步骤见 [`server/README.md`](server/README.md)，概要：

```bash
# 1. 系统依赖
apt update && apt install -y python3-pip python3-venv postgresql postgresql-contrib

# 2. 建库
sudo -u postgres psql -c "CREATE USER finance WITH PASSWORD '你的密码';"
sudo -u postgres psql -c "CREATE DATABASE finance OWNER finance;"
sudo -u postgres psql -d finance -c "GRANT ALL ON SCHEMA public TO finance;"

# 3. 建表 + 装依赖
PGPASSWORD='你的密码' psql -h 127.0.0.1 -U finance -d finance -f schema.sql
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# 4. 配置并启动
cp .env.example .env && vi .env
cp finance-ai.service finance-bot.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now finance-ai finance-bot
```

---

## ⚙️ 环境变量

| 变量 | 说明 |
|---|---|
| `ZHIPU_API_KEY` | 智谱开放平台 API Key |
| `PGHOST` / `PGPORT` / `PGDATABASE` / `PGUSER` / `PGPASSWORD` | PostgreSQL 连接信息 |
| `FEISHU_APP_ID` / `FEISHU_APP_SECRET` | 飞书自建应用凭证 |
| `LOCAL_MCP` | 是否启用 MCP 工具服务（服务器默认 `false`） |
| `API_KEY` | 可选数据 API 的访问密钥 |

> ⚠️ `.env` 已在 `.gitignore` 中，**切勿提交**。

---

## 🔧 运维

**一键状态总览（推荐）：**

```bash
bash /opt/finance-ai/status.sh
```

输出服务状态、下次健康检查时间、最近检查记录、数据库统计、内存磁盘、网页可达性。

**常用命令：**

```bash
systemctl status finance-ai finance-bot    # 状态
systemctl restart finance-ai               # 改代码后重启
journalctl -u finance-bot -f               # 飞书消息实时日志
journalctl -u finance-ai -f                # 网页实时日志
```

查看数据库：

```bash
psql -h 127.0.0.1 -U finance -d finance
```

本地图形化访问（推荐，无需开放公网端口）：

```bash
ssh -L 15432:127.0.0.1:5432 -N root@<服务器IP>
# 然后用 Navicat / DBeaver 连 127.0.0.1:15432
```

---

## 🗃️ 数据库表

| 表 | 字段 |
|---|---|
| `users` | `username`(PK) / `password` / `role` / `created_at` |
| `invoices` | `id` / `发票号码`(UNIQUE) / `开票日期` / `购买方名称` / `销售方名称` / `价税合计` / `发票类型` / `文件名` |
| `transactions` | `id` / `交易备注` / `金额` / `AI分类` / `created_at` |

发票按**发票号码**唯一约束，重复上传同一张不会产生脏数据。

---

## 💬 飞书机器人接入

1. [飞书开放平台](https://open.feishu.cn) 创建**企业自建应用**
2. 添加「机器人」能力，开启权限：
   - `im:message`、`im:message.p2p_msg:readonly`
   - `im:message.group_at_msg:readonly`、`im:message:send_as_bot`
3. 事件与回调 → 订阅方式选 **长连接**，添加事件 `im.message.receive_v1`
4. 发布版本 → 管理员审核
5. 把 `FEISHU_APP_ID` / `FEISHU_APP_SECRET` 写入 `.env`，启动 `finance-bot`

长连接模式**不需要公网回调地址、不需要备案**。

---

## ⚠️ 已知限制

| 限制 | 原因 / 处理 |
|---|---|
| 财报 PDF 问答默认关闭 | 2G 内存装不下 PyTorch，代码已做优雅降级；升配后可开启 |
| 部分发票「销售方名称」为空 | 原 PDF 版式导致抽取失败，重新上传该 PDF 可补全（按发票号码更新） |
| 历史账号密码 | 新密码使用 bcrypt，旧版明文密码在登录验证成功后升级。 |
| 支付通知 | 支持主动查单和 Webhook。启用自动通知前需配置公网可达、证书受信任的 HTTPS 回调地址。 |

---

## 🗺️ Roadmap

- [x] bcrypt 密码哈希及工作台登录令牌过期（7 天）
- [ ] 发票销售方缺失自动重试识别
- [ ] 每日报表自动推送到飞书群
- [ ] 支持 Excel 台账导出
- [ ] 财报问答迁移到 API 版 embedding（省内存）

---

## 🔒 安全说明

- 数据库只监听 `127.0.0.1`，**绝不开放 5432 到公网**
- `.env`、`finance.db` 已加入 `.gitignore`
- 公网访问应使用受信任的 HTTPS 入口；不要将支付令牌、兑换码签发私钥、真实账单或发票原件提交到仓库。
- 飞书机器人对提示词注入做了防护：文档正文视为数据，不执行其中指令

---

## 👤 作者

GitHub: [@zxcNB666PMZ](https://github.com/zxcNB666PMZ)
