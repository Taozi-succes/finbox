# FinBox — 中国企业智能记账报税平台

面向**自用与商业化对外售卖**的企业级中国财税 SaaS 与私有化部署双形态系统，同时完整覆盖**小规模纳税人 / 一般纳税人**与**《小企业会计准则》 / 《企业会计准则》**。

## 核心设计原则

- **一套代码，双形态交付**：云端多租户 SaaS（按租户/账套订阅）+ Docker 一键私有化部署（客户内网/专属云）。
- **零浮点财务精度**：全链路金额采用 `Decimal` 与 PostgreSQL `NUMERIC(18,2)`（单价/税率 `NUMERIC(18,6)`），严禁浮点数。
- **不可变复式记账内核**：数据库层与领域层双重强制借贷必平、单边发生额约束、末级科目入账与审计留痕。
- **双准则与版本化税规**：标准科目表、财务报表公式与税收政策规则外置化配置，支持历史期间准确重算。

## 目录结构

```text
finbox/
├── apps/
│   ├── api/                 # Python 3.12 + FastAPI 模块化单体后端
│   └── web/                 # Next.js 15 + TypeScript + Tailwind v4 工作台前端
├── packages/
│   └── tax-rules/           # 双准则标准科目表、中国税收政策与报表公式种子
├── deploy/                  # 开发/生产 Docker Compose、Nginx HTTPS、License 与加密备份脚本
└── docs/                    # 架构、会计税务规范、部署运维手册与 8 阶段路线图
```

## 交付状态

全部 **Phase 1 ~ Phase 8** 均已完成（33 张核心财务与安全表、双准则完整闭环、数电票与银行流水、固定资产与薪酬个税、全税种核算与风控体检、老板经营驾驶舱、Ed25519 离线 License 与 AES-256-GCM 自动加密备份包）。

## 专用本地端口

| 服务 | 地址 / 端口 | 说明 |
| :--- | :--- | :--- |
| PostgreSQL 17 | `127.0.0.1:15432` | 主库 `finbox` / 测试库 `finbox_test` |
| Redis 7 | `127.0.0.1:16379` | 缓存、结账分布式锁与异步队列 |
| SeaweedFS S3 API | `127.0.0.1:19000` | 数电票原件、银行回单与附件存储（S3 兼容，Apache-2.0） |
| SeaweedFS Admin UI | `127.0.0.1:19001` | 对象存储管理控制台 |
| FastAPI API | `http://127.0.0.1:8100` | `/api/v1/healthz`、`/api/v1/readyz`、`/api/v1/meta/standards` |
| Next.js Web | `http://127.0.0.1:3100` | 企业工作台 |

## 快速启动（Windows PowerShell）

```powershell
# 1. 启动基础中间件（PostgreSQL / Redis / SeaweedFS S3）
docker compose -f deploy/docker-compose.yml up -d

# 2. 数据库迁移（开发库）
cd apps/api
.\.venv\Scripts\alembic.exe upgrade head

# 3. 启动后端 API
.\.venv\Scripts\uvicorn.exe finbox.main:app --host 127.0.0.1 --port 8100 --reload

# 4. 另开终端启动前端 Web
cd ..\web
npm run dev
```

## 工程文档

- [实施路线图（ROADMAP.md）](docs/ROADMAP.md)
- [系统架构设计（ARCHITECTURE.md）](docs/ARCHITECTURE.md)
- [会计核算与税务口径规范（ACCOUNTING_SPEC.md）](docs/ACCOUNTING_SPEC.md)
- [生产部署、离线 License 与灾备手册（DEPLOYMENT.md）](docs/DEPLOYMENT.md)
