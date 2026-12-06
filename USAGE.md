# 跑步小站使用帮助文档



---

## 1. 环境要求

- **Python**：3.10 及以上版本（推荐 3.11+；本项目在 Python 3.14 下验证通过）
- **其他依赖**：**无**
  - 不需要安装 Node.js / npm（前端零构建依赖）
  - 不需要安装 MySQL / Redis（内置 SQLite）
  - 不需要安装 Pillow / C 编译器（图形验证码使用纯 Python 标准库生成）

检查本地 Python 是否可用：

```powershell
python --version
pip --version
```

---

## 2. 安装依赖（`requirements.txt`）

> `requirements.txt` 位于项目根目录，唯一必需依赖为 `Flask>=3.0.0`。

### 方式一：使用虚拟环境安装（推荐）

**Windows（PowerShell）：**

```powershell
cd e:\cg
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS / Linux：**

```bash
cd /path/to/cg
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 方式二：直接安装到当前 Python 环境

```powershell
pip install -r requirements.txt
```

> 如遇官方 PyPI 下载缓慢，可使用国内镜像加速：
> ```powershell
> pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
> ```

---

## 3. 启动与停止服务

### 3.1 默认启动（严格还原原站规则）

```powershell
python run.py
```

看到控制台输出 `Running on http://127.0.0.1:5000` 后，在浏览器打开：

**<http://127.0.0.1:5000/>**

默认启动会严格执行原站规则：
- 仅北京时间 **06:00–22:30** 且在活动截止日期（`2026-12-20`）前允许开始计时
- 严格按方案的**真实分钟数**倒计时
- 每天最多计入 **1 次** 有效记录
- 连续输错 1 次密码后自动启用图片验证码

### 3.2 本地快速调试 / 演示模式启动

如果想在夜间测试，或希望十几秒内跑完「计时 → 自动提交 → 等待审核 → 审核完成」全流程，可临时传入环境变量：

**Windows（PowerShell）：**

```powershell
$env:CG_ENFORCE_SCHEDULE="0"   # 关闭 06:00-22:30 时段限制
$env:CG_TIME_SCALE="60"        # 60 倍速：1 分钟按 1 秒倒计时
$env:CG_REVIEW_DELAY_SEC="5"   # 提交后模拟审核等待时间（受倍率缩放）
python run.py
```

**使用 `.env` 文件持久化配置（推荐）：**

1. 复制 `.env.example` 为 `.env`：
   ```powershell
   Copy-Item .env.example .env
   ```
2. 按需修改 `.env` 中的配置项后直接运行 `python run.py`（程序会自动加载 `.env`，且终端中显式设置的环境变量优先级更高）。

### 3.3 更换端口或局域网访问

```powershell
$env:CG_HOST="0.0.0.0"
$env:CG_PORT="8080"
python run.py
```

### 3.4 停止服务

在运行 `python run.py` 的终端窗口按下 `Ctrl + C` 即可停止服务。
> 若停止服务时仍有未提交的计时任务，下次启动时系统会自动将其标记为「服务器重启，任务已中止」。

---

## 4. 网页功能操作说明

打开页面后由上到下共分为 4 个区域：

### 顶部「今天的跑步小站」实时统计
- **正在跑步**：当前后台正在计时的任务人数。
- **本站累计提交**：通过本站确认提交的记录总数（含待审核、未通过、不计次数）。
- 页面每 **15 秒** 自动拉取 `/api/stats` 刷新数据。

### 步骤 01：账户登录与验证码
内置 3 个预置演示账号，可体验不同业务分支：

| 学号 | 密码 | 对应演示场景 |
|---|---|---|
| `2023210001` | `123456` | **完整场景**：本学期含 8 条记录（已计入 / 待审核 / 未通过 / 不计次数）、含「曾从已计入变为未通过」的审核变化记录、预览路线时自动跳过 1 条偏差过大的轨迹 |
| `2023210002` | `123456` | **跨学期回退场景**：本学期无合适路线，点击「查看跑步方案」会自动回退到往期学期路线 |
| `2023210003` | `123456` | **路线检查失败场景**：所有历史路线均不满足几何偏差或里程要求，点击「查看跑步方案」会展开「查看路线检查结果」诊断面板 |

- **任意学号体验**：默认（`CG_STRICT_DEMO_USERS=0`）下，输入任意 6 位以上数字学号和 4 位以上任意密码也可登录，系统会自动初始化 2 条示例历史记录，且**不会在数据库中保存密码**。
- **图片验证码**：默认 `auto` 模式下输错一次密码后会弹出 4 位 PNG 图片验证码，支持点击「换一张」刷新（不区分大小写）。
- **退出登录**：点击「退出登录」会清空会话，并自动取消当前尚未提交的计时任务。

### 步骤 02：开始跑步
1. 点击 **「查看跑步方案」**，后端按「本学期优先 → 往期回退」自动选择合适历史路线并计算本次距离和时长。
2. 如需手动指定，可展开 **「调整距离和时间（可选）」** 输入目标公里数（1.0–15.0 km）和分钟数（5–120 分钟），系统会自动校验配速合理性。
3. 确认方案无误后点击 **「开始计时」**：
   - 任务进入 `starting → running` 状态，页面实时显示倒计时与绿色进度条；
   - 关闭或刷新浏览器页面不影响后端继续计时，重新打开后自动恢复进度；
   - 计时阶段可随时点击 **「取消任务」** 中止；
   - 计时结束后自动进入 `uploading → submitted → awaiting_review → finished`，自动写入记录并完成模拟学校审核。

### 步骤 03：我的记录
- 支持切换 **学期**（本学期及往期学期）与 **筛选状态**（全部状态 / 已计入 / 待审核 / 未通过 / 不计次数）。
- 每页展示 6 条，支持上下翻页。
- 展开单条记录的 **「查看详情和审核变化」**，可查看开始/结束时间、均速、步数、热量以及每次查询观测到的状态变更时间轴。
- 展开底部 **「为什么有些记录没通过？」**，可查看无效原因聚合统计、时段异常条数及有效记录的里程/均速/步频中位数区间。

---

## 5. 全部环境变量配置参考

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `CG_HOST` | `127.0.0.1` | 监听地址（改为 `0.0.0.0` 可供局域网设备访问） |
| `CG_PORT` | `5000` | 监听端口 |
| `CG_SECRET_KEY` | 自动生成并保存至 `data/.secret_key` | Flask Session 签名密钥 |
| `CG_DB_PATH` | `data/cgapi.db` | SQLite 数据库文件路径 |
| `CG_PROVIDER` | `local` | 业务 Provider 名称 |
| `CG_ENFORCE_SCHEDULE` | `1` | `1` 严格校验 `06:00–22:30` 与活动起止日期；`0` 不限制时段 |
| `CG_TIME_SCALE` | `1.0` | 计时倍率；`1.0` 为真实时间，`60` 表示 60 倍速 |
| `CG_MAX_DAILY_VALID` | `1` | 每日最多有效计入次数 |
| `CG_CAPTCHA_MODE` | `auto` | 图形验证码模式：`auto`（失败 1 次后触发）/ `always`（每次均需）/ `off`（关闭） |
| `CG_REVIEW_DELAY_SEC` | `15` | 提交后模拟审核耗时（秒，受 `CG_TIME_SCALE` 缩放） |
| `CG_STRICT_DEMO_USERS` | `0` | `0` 允许任意 >=6 位学号本地体验；`1` 仅允许预置演示账号 |
| `CG_ACTIVITY_START` | `2026-09-14` | 本学期活动开始日期（`YYYY-MM-DD`） |
| `CG_ACTIVITY_END` | `2026-12-20` | 本学期活动截止日期（`YYYY-MM-DD`） |

---

## 6. 数据文件与重置方法

- 所有运行数据默认保存在 `e:\cg\data\` 目录：
  - `data/cgapi.db`：SQLite 数据库（用户、学期、记录、审核事件、任务历史、180 天诊断数据）
  - `data/.secret_key`：自动生成的本地会话密钥
- **重置全部数据到初始状态**：先停止 `python run.py`，删除 `data/cgapi.db`（及同目录下 `-wal` / `-shm` 文件），再次运行 `python run.py` 即可自动重建数据库并重新写入预置演示数据。

---

## 7. 后端 API 接口速查

| 路径 | 方法 | 鉴权 | 说明 |
|---|---|---|---|
| `/` | `GET` | 否 | 首页 HTML |
| `/api/stats` | `GET` | 否 | 全站实时统计（`running_count`、`submitted_count`） |
| `/api/session` | `GET` | 否 | 检查当前登录会话 |
| `/api/login` | `POST` | 否 | 学号密码（及可选验证码）登录 |
| `/api/captcha` | `POST` | 否 | 获取/刷新 PNG 图片验证码 |
| `/api/logout` | `POST` | 否 | 退出登录并取消未提交任务 |
| `/api/terms` | `GET` | 是 | 获取学期列表 |
| `/api/records` | `POST` | 是 | 查询指定学期记录、审核变化与无效原因分析 |
| `/api/preview` | `POST` | 是 | 生成跑步方案或返回路线检查诊断 |
| `/api/submit` | `POST` | 是 | 根据 `preview_id` 启动后台计时任务 |
| `/api/job` | `GET` | 是 | 轮询当前/最近任务状态与服务器时间 |
| `/api/job/cancel` | `POST` | 是 | 取消尚未进入上传阶段的任务 |

---

## 8. 扩展自定义 Provider

如需替换默认的 `LocalProvider` 接入自定义业务后端，只需实现 `cgapi/providers/base.py` 中的 `RunningProvider` 抽象类（包含 `authenticate`、`refresh_captcha`、`list_terms`、`fetch_records`、`preview_run`、`submit_run`、`check_review` 7 个方法）：

1. 在 `cgapi/providers/` 下新建模块（例如 `my_provider.py`）并继承 `RunningProvider`；
2. 在 `cgapi/providers/__init__.py` 中调用 `register_provider("my_provider", MyProvider)`；
3. 设置环境变量 `CG_PROVIDER=my_provider` 后启动 `python run.py`。

---

## 9. 运行自动化测试

使用 Python 内置 `unittest` 即可运行全套 13 项测试（无需安装额外测试库）：

```powershell
python -m unittest discover -s tests -v
```

如果已安装 `pytest`，也可以直接运行：

```powershell
pytest -v
```

---

## 10. 常见问题排查（FAQ）

1. **启动时报 `Address already in use`（端口 5000 被占用）**
   - 换用其他端口启动：`$env:CG_PORT="5050"; python run.py`。
2. **夜间点击「查看跑步方案」提示「当前不在 06:00–22:30 有效跑步时段内」，无法点击「开始计时」**
   - 这是严格还原原站规则的正常行为。如需本地调试，设置 `$env:CG_ENFORCE_SCHEDULE="0"` 后重启服务即可。
3. **同一账号今天提交过一次后提示「今天已有 1 次有效或待审核记录」**
   - 默认每天最多计入 1 次。如需一天内多次测试，可设置 `$env:CG_MAX_DAILY_VALID="10"`，或更换其他演示学号（如 `2023210002` 或任意 6 位以上新学号）。
4. **PowerShell 激活 `.venv` 时报错「在此系统上禁止运行脚本」**
   - 可不激活虚拟环境，直接用虚拟环境内的解释器执行：
     ```powershell
     .\.venv\Scripts\python.exe -m pip install -r requirements.txt
     .\.venv\Scripts\python.exe run.py
     ```
5. **如何确认自己安装了 `requirements.txt` 里的依赖？**
   - 运行 `python -c "import flask; print('OK')"`，输出 `OK` 即说明依赖就绪。
