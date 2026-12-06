# 跑步小站 · NJTU（本地版）
>[!WARNING]
>**低调使用**

>[!NOTE]
>作者本人没有使用与测试过，不保证可用
>请用户自行测试

完整复刻 `cgapi.ooeao.com` 的前端界面与全部 11 个后端 Flask API、后台计时状态机及 SQLite 持久化层，零前端构建工具依赖，本地开箱即可运行。

> 详细安装步骤、页面操作指南、全部配置项与常见问题排查请查看 **[使用帮助文档（USAGE.md）](./USAGE.md)**。

## 快速启动

1. 安装依赖（已安装 Flask 3.x 可直接启动）：

```powershell
pip install -r requirements.txt
```

2. 启动服务：

```powershell
python run.py
```

3. 浏览器打开：<http://127.0.0.1:5000/>

## 演示账号（默认内置）

| 学号 | 密码 | 演示场景 |
|---|---|---|
| `2023210001` | `123456` | 完整场景：多学期记录、已计入/待审核/未通过/不计次数、审核状态从有效变为未通过、自动跳过几何偏差路线 |
| `2023210002` | `123456` | 回退往期场景：本学期路线偏差过大，预览时自动回退至往期学期路线 |
| `2023210003` | `123456` | 路线检查失败场景：触发「查看路线检查结果」诊断面板 |

> 默认还支持输入任意 6 位以上数字学号与 >=4 位密码直接本地体验（密码不会保存）；如需限制仅演示账号登录，设置 `CG_STRICT_DEMO_USERS=1`。

## 环境变量配置

复制 `.env.example` 为 `.env` 或在启动前设置环境变量：

```powershell
# 示例：开启 60 倍速本地调试（1 分钟按 1 秒倒计时）并关闭时段限制
$env:CG_ENFORCE_SCHEDULE="0"
$env:CG_TIME_SCALE="60"
python run.py
```

| 变量 | 默认值 | 说明 |
|---|---|---|
| `CG_HOST` / `CG_PORT` | `127.0.0.1` / `5000` | 监听地址与端口 |
| `CG_DB_PATH` | `data/cgapi.db` | SQLite 数据库文件位置 |
| `CG_PROVIDER` | `local` | 业务 Provider 名称 |
| `CG_ENFORCE_SCHEDULE` | `1` | `1` 严格校验 `06:00–22:30` 与本学期截止日期；`0` 任意时段可计时 |
| `CG_TIME_SCALE` | `1.0` | 计时倍率，`1.0` 为真实秒数，`60` 为 60 倍速 |
| `CG_MAX_DAILY_VALID` | `1` | 每日最多有效计入次数 |
| `CG_CAPTCHA_MODE` | `auto` | 图形验证码：`auto`（失败 1 次后启用）/`always`/`off` |
| `CG_REVIEW_DELAY_SEC` | `15` | 提交后模拟审核耗时（秒，受 `CG_TIME_SCALE` 缩放） |
| `CG_STRICT_DEMO_USERS` | `0` | 是否仅允许预置演示账号登录 |

## 扩展自定义 Provider

所有外部认证、学期查询、记录同步、路线采样、提交与审核核对均收敛在 `cgapi/providers/base.py` 的 `RunningProvider` 抽象类中：

1. 新建 `cgapi/providers/custom.py` 继承 `RunningProvider`；
2. 在 `cgapi/providers/__init__.py` 中通过 `register_provider("custom", CustomProvider)` 注册；
3. 设置环境变量 `CG_PROVIDER=custom` 启动即可。

## 运行测试

```powershell
python -m unittest discover -s tests -v
```
