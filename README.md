# PM-V2 — 部门项目管理智能体系统 V2

单体 FastAPI 应用，统一数据源接入 → 流程处理 → LLM 分析 → 企业微信推送的端到端平台。

## 快速开始

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 配置环境
cp .env.example .env
# 编辑 .env，填入 SECRET_KEY 和 LLM_API_KEY

# 3. 启动
uvicorn app.main:app --host 0.0.0.0 --port 8000

# 4. 验证
curl http://localhost:8000/healthz  # → {"status":"ok"}
```

首次启动会自动：
- 创建 SQLite 数据库和所有表
- 初始化 admin 用户（密码打印在控制台）
- 首次登录后强制修改密码

## Docker 部署

```bash
docker-compose up -d
curl http://localhost:8000/healthz
```

## 技术栈

| 维度 | 选型 |
|------|------|
| 语言 | Python 3.11+ |
| Web | FastAPI (异步) |
| 模板 | Jinja2 SSR + HTMX + Alpine.js |
| 数据库 | SQLite WAL (可切换 PostgreSQL) |
| ORM | SQLAlchemy 2.x 异步 |
| 调度 | APScheduler |
| LLM | DeepSeek (OpenAI 兼容协议) |

## 模块架构

```
pm-v2/
├── app/
│   ├── core/           # 配置 / 日志 / DB / 异常 / 认证 / RBAC
│   ├── datasources/    # Excel/CSV 数据源管理
│   ├── pipelines/      # DAG 流程引擎 + DSL + 节点执行器
│   ├── editor/         # 卡片式流程编排器 + 模板库
│   ├── sandbox/        # Python 脚本沙箱（子进程隔离）
│   ├── llm/            # LLM 网关（DeepSeek + 限流 + 缓存）
│   ├── skills/         # Skill 管理中心
│   ├── scheduler/      # CRON 定时调度
│   ├── notify/         # 推送引擎 + 部门机器人绑定
│   ├── web/            # Jinja2 模板 + 静态资源
│   └── main.py         # FastAPI 入口
├── legacy/parsers/     # V1 解析器占位
├── migrations/         # Alembic 迁移
├── data/               # 运行时数据
└── tests/              # 测试
```

## API 端点

| 路径 | 鉴权 | 说明 |
|------|------|------|
| `GET /healthz` | 🌐 | 健康检查 |
| `GET /readyz` | 🌐 | 就绪检查 |
| `POST /auth/login` | 🌐 | 登录 |
| `POST /auth/logout` | 🔓 | 登出 |
| `GET /auth/me` | 🔓 | 当前用户 |
| `GET/POST /admin/datasources` | 🔓 | 数据源管理 |
| `POST /admin/datasources/upload` | 🔓 | 文件上传 |
| `GET/POST /admin/pipelines` | 🔓 | 流程管理 |
| `POST /admin/pipelines/{id}/publish` | 🔓 | 发布流程 |
| `POST /admin/pipelines/{id}/run` | 🔓 | 运行流程 |
| `GET/POST /admin/scripts` | 🔓 | 脚本管理 |
| `POST /admin/scripts/test` | 🔓 | 测试脚本 |
| `GET/POST /admin/schedules` | 🔓 | 调度管理 |
| `GET/POST /admin/notifications/templates` | 🔓 | 推送模板 |
| `GET/POST /admin/bots` | 🔓 | 机器人管理 |
| `GET/POST /admin/bindings` | 🔓 | 部门绑定 |

## 配置说明

关键环境变量（见 `.env.example`）：

| 变量 | 说明 |
|------|------|
| `SECRET_KEY` | Session 签名密钥（必填） |
| `ENCRYPTION_KEY` | Webhook URL 加密密钥 |
| `LLM_API_KEY` | DeepSeek API Key |
| `LLM_MODEL` | 模型名，默认 `deepseek-chat` |
| `LLM_RATE_LIMIT_PER_MIN` | LLM 全局速率限制 |

## 开发

```bash
# 运行测试
pytest tests/ -v

# 代码格式化
black app/ tests/

# 数据库迁移
alembic revision --autogenerate -m "description"
alembic upgrade head
```
