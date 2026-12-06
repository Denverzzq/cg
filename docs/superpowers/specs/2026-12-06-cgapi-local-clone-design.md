# 跑步小站（cgapi.ooeao.com）本地全栈复刻设计文档

- **日期**：2026-12-06
- **工作区**：`e:\cg`
- **技术栈**：Python 3 + Flask + SQLite + 原生 HTML/CSS/JS（Bootstrap v5.3.8 精简样式 + 原站自定义样式）

---

## 1. 目标与边界

1. **前端 1:1 复刻**：完整复刻 `https://cgapi.ooeao.com/`（跑步小站 · 南京工业大学）的视觉设计、排版、SVG 图标、文案、响应式断点（`>=992px`、`<=767px`、`<=374px`）及全部交互状态（登录/验证码、账户状态、方案预览/路线检查诊断、实时倒计时与进度条、上次任务折叠面板、多学期记录与筛选分页、审核变化历史、无效原因分析）。
2. **后端完整复刻**：按原站全部 11 个 `/api/*` 接口与任务状态机在本地重新实现，数据持久化至本地 SQLite，开箱即可本地完整运行。
3. **可插拔架构**：将外部学校/创高交互抽象为 `RunningProvider` 接口，默认内置 `LocalProvider` 实现完整本地模拟；同时保留环境变量开关以便本地调试或接入自定义 Provider。
4. **默认严格规则**：默认严格遵循原站业务规则（北京时间 `06:00–22:30`、每日最多计入 `1` 次、活动截止 `2026-12-20`、按实际方案秒数倒计时），并全部支持通过环境变量覆盖。

---

## 2. 项目目录结构

```text
e:\cg\
├── run.py
├── requirements.txt
├── .env.example
├── README.md
├── docs/superpowers/specs/2026-12-06-cgapi-local-clone-design.md
├── cgapi/
│   ├── __init__.py          # Flask App Factory
│   ├── config.py            # 规则常量与环境变量加载
│   ├── storage.py           # SQLite 持久化层与 180 天诊断保留
│   ├── captcha.py           # 纯 Python 标准库 PNG 验证码生成器
│   ├── jobs.py              # 后台计时状态机引擎
│   ├── routes.py            # 11 个 /api/* 接口 + 页面路由
│   └── providers/
│       ├── __init__.py      # Provider 注册与工厂
│       ├── base.py          # RunningProvider 抽象基类与数据类型
│       └── local.py         # LocalProvider 本地实现与预置数据
├── templates/
│   └── index.html
├── static/
│   ├── css/
│   │   ├── bootstrap.min.css
│   │   └── app.css
│   └── js/
│       └── app.js
└── tests/
    ├── conftest.py
    ├── test_api_auth.py
    ├── test_preview_jobs.py
    └── test_records_stats.py
```

---

## 3. 配置与环境变量（`cgapi/config.py`）

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `CG_HOST` | `127.0.0.1` | 监听地址 |
| `CG_PORT` | `5000` | 监听端口 |
| `CG_SECRET_KEY` | 自动持久化密钥 | Flask Session 签名密钥 |
| `CG_DB_PATH` | `data/cgapi.db` | SQLite 数据库路径 |
| `CG_PROVIDER` | `local` | 使用的 Provider 名称 |
| `CG_ENFORCE_SCHEDULE` | `1` | `1` 严格校验 `06:00–22:30` 与活动截止日 `2026-12-20`；`0` 跳过时段限制 |
| `CG_TIME_SCALE` | `1.0` | 计时倍率；`1.0` 为真实秒数，`60` 表示 1 分钟按 1 秒运行 |
| `CG_MAX_DAILY_VALID` | `1` | 每日最多有效计入次数 |
| `CG_CAPTCHA_MODE` | `auto` | `auto`（失败 1 次后启用）/ `always` / `off` |
| `CG_REVIEW_DELAY_SEC` | `15` | 提交后自动模拟学校审核的等待秒数（受 `CG_TIME_SCALE` 缩放，下限 0.2s） |
| `CG_STRICT_DEMO_USERS` | `0` | `0` 允许预置账号及任意 >=6 位学号+任意密码登录；`1` 仅允许预置账号 |
| `CG_ACTIVITY_START` | `2026-09-14` | 当前学期活动开始日期 |
| `CG_ACTIVITY_END` | `2026-12-20` | 当前学期活动截止日期 |

---

## 4. 数据库表设计（SQLite）

1. `site_meta (key TEXT PRIMARY KEY, value TEXT)`：保存 `tracking_since` 与历史兼容计数基数。
2. `users (student_id TEXT PRIMARY KEY, student_name TEXT NOT NULL, password_hash TEXT, is_demo INTEGER, created_at REAL)`：仅预置演示账号存密码哈希，动态用户不保存任何密码。
3. `terms (id TEXT PRIMARY KEY, name TEXT NOT NULL, is_current INTEGER NOT NULL, sort_order INTEGER NOT NULL)`。
4. `records (id TEXT PRIMARY KEY, student_id TEXT NOT NULL, term_id TEXT NOT NULL, begin_time TEXT, end_time TEXT, odometer REAL, geometry_km REAL, active_time TEXT, duration_sec INTEGER, avg_pace TEXT, avg_speed REAL, step_count INTEGER, step_minute INTEGER, calorie INTEGER, is_valid TEXT, check_status TEXT, valid_count INTEGER, tip TEXT, route_issue TEXT, source_job_id TEXT, created_at REAL)`。
5. `record_audit_events (id INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT NOT NULL, student_id TEXT NOT NULL, observed_at REAL NOT NULL, status TEXT NOT NULL, tip TEXT NOT NULL)`：每次查询记录时若状态或提示发生变化则追加事件，并可判定 `changed_from_valid`。
6. `jobs (id TEXT PRIMARY KEY, student_id TEXT NOT NULL, preview_id TEXT, state TEXT NOT NULL, distance_km REAL, duration_sec INTEGER, reference_date TEXT, reference_scope TEXT, created_at REAL, scheduled_at REAL, begin_at REAL, end_at REAL, checked_at REAL, message TEXT, review_error TEXT, record_id TEXT, updated_at REAL)`。
7. `diagnostics (id INTEGER PRIMARY KEY AUTOINCREMENT, student_id TEXT NOT NULL, job_id TEXT, record_id TEXT, distance_km REAL, duration_sec INTEGER, step_minute INTEGER, geometry_deviation_pct REAL, initial_status TEXT, latest_status TEXT, created_at REAL)`：保留 180 天，超期自动清理。

---

## 5. 核心 API 契约与状态机

- **错误响应规范**：
  - 未登录统一返回 `401` + `{"ok": false, "code": "login_required", "error": "请先使用学号和密码登录。"}`
  - 需验证码返回 `200` + `{"ok": false, "code": "captcha_required", "error": "请输入图片验证码。", "captcha_image": "data:image/png;base64,..."}`
- **任务状态流转**：
  - `starting` → `running`（根据 `begin_at` / `end_at` 真实等待）→ `uploading` → `submitted` → `awaiting_review` → `finished`
  - 允许在 `scheduled` / `starting` / `running` 阶段调用 `/api/job/cancel` 或 `/api/logout` 取消任务（转为 `cancelled`）；`uploading` 阶段禁止取消。
  - 服务启动时自动扫描未结束任务（`scheduled`/`starting`/`running`/`uploading`），标记为 `failed`（消息：`服务器已重启，未完成的任务已中止。`）。
- **统计面板口径（`/api/stats`）**：
  - `running_count`：当前处于 `scheduled`/`starting`/`running`/`uploading` 状态的任务数。
  - `submitted_count`：所有通过本站确认提交并生成记录的任务总数（含待审核、未通过、不计次数）。

---

## 6. 验证策略

1. **自动化测试（`pytest`）**：
   - 登录、错误密码触发图形验证码、刷新验证码、会话恢复、退出登录自动取消进行中任务；
   - 路线预览（本学期优先、跳过几何偏差路线、回退往期、全不合格返回 `reference_checks`）、自定义距离/时长校验、时段/每日次数 blocker；
   - 后台任务完整生命周期（使用 `CG_TIME_SCALE` 快速验证从 `starting` → `running` → `uploading` → `submitted` → `awaiting_review` → `finished`）、取消任务、服务重启中止任务；
   - 历史记录查询、审核变化事件追踪（含 `changed_from_valid`）、无效原因与有效区间统计分析、全站 `/api/stats` 实时更新。
2. **真机浏览器端到端验证**：
   - 启动本地 Flask 服务，通过浏览器打开 `http://127.0.0.1:5000`，验证页面视觉还原度、登录、查记录、预览方案、计时与取消全链路交互无报错。
