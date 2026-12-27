[English](README.md) | **简体中文**

# 云枢智学

Python + FastAPI 单体后端，Vue 3 + TypeScript 学员端和管理端，MySQL 8.4 + SQLAlchemy，Redis 可选缓存，MinIO 对象存储。已实现基础工程、学员端公共布局、首页及公开统计、学员注册、登录、退出、改密、个人信息、学习路线和分集进度、题库中心、刷题练习（含简答题 AI 判分）与我的错题本，以及管理端登录、系统管理、学科阶段、B 站课程库、学习路线、题库管理、面试题库管理和学员管理。AI 模拟面试待开发。

## 本机启动

要求 Docker Desktop 已启动、三个基础服务正常运行，MinIO 已有私有桶 `yszx-files`；Node.js >=22.12、npm、uv 可用。依赖版本固定在 `package-lock.json` 和 `backend/uv.lock`。

在项目根目录执行：

```bash
make install
make configure
make migrate
make init-admin
```

`make configure` 从 `docker/local/.env` 读取本机连接配置，生成权限为 600 的 `backend/.env`，已有文件不会覆盖。不会打印密码、创建桶或修改桶访问策略。若 MySQL 已有数据，首次迁移会停止，不会覆盖现存表。MySQL 的 DDL 不能保证整批回滚，迁移中断后须检查已有表并制定恢复方案，禁止直接删除数据重试。

`make init-admin` 在终端交互创建首个管理员，用户名默认 `admin`，密码由你设置（8–128 个字符，输入不回显）。没有默认密码；已有有效管理员时不会覆盖。请勿在聊天、命令行参数或版本库中填写密码。

分别在三个终端执行：

```bash
make api
```

```bash
make portal
```

```bash
make admin
```

| 入口 | 地址 |
|---|---|
| 学员端 | http://127.0.0.1:5173/ |
| 管理端 | http://127.0.0.1:5174/admin/ |
| API 文档 | http://127.0.0.1:8000/api/docs |
| 存活检查 | http://127.0.0.1:8000/api/v1/health |
| 依赖就绪检查 | http://127.0.0.1:8000/api/v1/ready |

两个前端独立运行，均将 `/api` 代理到本机 8000 端口。未登录打开学员端时先显示登录页，可选择进入[学员端首页](docs/development/学员端首页.md)（`/home`）浏览公开统计与阶段，题库、刷题、AI 面试等页面暂时占位。[学员账号](docs/development/学员账号.md)支持在 `/register` 注册，转到 `/login` 登录。登录成功后首次进入首页会自动弹出一次新手引导。登录后从右上角头像进入 `/profile` 编辑个人信息、修改密码或从菜单退出。需要已有迁移 `0007`。管理端登录入口为 `/admin/login`，未登录访问业务页会跳转登录，登录后可访问侧栏、顶栏及已实现的管理模块，其他入口保留待开发页面。管理员下拉提供确认退出，退出会撤销 MySQL 会话。AI 面试入口显示即将上线。前后端服务在各自终端按 Ctrl+C 停止；Docker 服务使用 `docker compose` 管理。

## 验证与数据库

```bash
make check
```

后端基础测试使用隔离替身验证健康检查及认证契约，不访问真实业务数据；真实数据库测试另需独立的 `yunshu_test_*` 数据库及 `MYSQL_TEST_DATABASE` 环境变量，涵盖约束、认证和并发频控。`make check` 还执行 Ruff、双前端 TypeScript 检查及生产构建。

- 初始迁移：`backend/migrations/versions/0001_initial.py` 及冻结的 SQL 快照。
- 当前结构导出：`scripts/sql/schema.sql`；历史 SQLite 草案：`scripts/sql/schema.sqlite.sql`。
- SQLAlchemy metadata：`backend/app/infrastructure/models.py`，31 张业务表，禁止物理外键。
- 以 Alembic 版本管理结构，服务启动不会自动建表。初始迁移不自动删除业务表；后续变更须新增迁移并制定回滚计划。
- `backend/.venv/bin/python scripts/export_schema.py` 仅导出当前 metadata，不连接数据库、不改写历史迁移。
- 会话、锁定、频控仍由 MySQL 持久保存；Redis 用于可丢失的缓存。当前只连接三项服务并检查桶是否存在，未开放上传。

详见 [基础工程说明](docs/development/基础工程搭建.md)。`.env`、依赖目录、构建目录和本地运行数据不提交版本管理；原型位于 `prototype/`，保留作后续业务页面参考。

## 管理端认证

采用 Argon2id 密码哈希和随机会话凭据；MySQL 仅保存凭据 SHA-256 摘要，会话固定 7 天。Cookie 为 `yszx_admin_session`，HttpOnly、SameSite=Strict，Path=/api/v1/admin，本机 HTTP 开发模式 Secure=false。每次导航向后端验证身份；浏览器不将密码或凭据写入 localStorage。

管理端写请求必须携带允许的 Origin 与 `X-Requested-With: XMLHttpRequest`，前端请求封装自动设置。仅允许本机 5174 管理端和 8000 文档来源，无通配 CORS；本机代理保留 Origin，`make api` 禁止信任转发 IP 头。后台登录按后端看到的来源 IP 在固定 UTC 5 分钟窗口最多放行 10 次，MySQL 原子累计，超限返回 429 和 Retry-After。HTTP 本机方案不适用于公网；部署 HTTPS 时设置 `ADMIN_COOKIE_SECURE=true` 并调整明确的来源清单。详见 [认证实现记录](docs/development/管理端认证与页面优化.md)。

系统管理模块已接入真实数据库，新增迁移0002；已有管理员保留原账号密码。详见 [系统管理模块](docs/development/系统管理模块.md)。数据库迁移前备份存于 `backend/.backups/`，不纳入版本管理。

学科与阶段管理已实现，入口 `/admin/subjects`，需应用迁移0003（本机已完成备份和迁移）。支持主题色、阶段图标、排序、启停、删除预览及回收站恢复。详见 [学科与阶段管理](docs/development/学科与阶段管理.md)。

课程及客观题资料已于2026-11-17导入，导入时全部课程未上架、题目为草稿；原始资料和延期项未修改，见 [资料导入记录](docs/development/资料导入记录.md)。请勿为刷新页面重复导入。

B站课程库已接入真实数据，入口 `/admin/courses`。支持增改、上下架、删除恢复及 Excel 预览确认导入；导入文件名为 `B站-课程数据文件.xlsx`，所属学科按完整名称匹配。具体列名、权限与限制见 [B站课程库管理](docs/development/B站课程库管理.md)。本轮无需新增数据库迁移。

[学员端学习路线](docs/development/学员端学习路线.md)入口为 `/routes`。游客可选择学科、查看路线与已上架课程并在新标签页打开课程。登录后点击「学习进度」可标记或撤销分集完成状态，同一课程的进度跨路线共享。

学习路线入口为管理端「内容管理 → 学习路线」（`/admin/routes`）。「预览」显示路线资料、已编排课程及总时长；「学员预览」只显示已上架且可用的课程。适用人群与学历要求需应用迁移 `0004`，详见 [学习路线管理](docs/development/学习路线管理.md)。

题库管理入口为 `/admin/questions`，支持单选、多选、判断和简答题的维护与 Excel 预览去重导入，审核上架后供[学员端题库与刷题](docs/development/学员端题库与刷题.md)使用；需应用迁移 `0008`，详见 [题库管理](docs/development/题库管理.md)。

面试题库入口为 `/admin/question-bank`。支持按学科录入、PDF 预览校正与分批导入、主题和难度维护、上下架与关键词检索。升级前备份数据库，执行 `uv sync --project backend --locked` 并迁移至 `0006`，详见 [面试题库管理](docs/development/面试题库管理.md)。

[学员管理](docs/development/学员管理.md)入口为 `/admin/students`，提供账号查询、学习统计、单个及批量启禁用和逻辑删除、按筛选条件导出 CSV、生成临时密码。需要迁移 `0007`。旧库缺少字段时页面会提示升级，系统不会自动修改数据库。
