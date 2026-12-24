# 云枢智学 Docker 生产部署方案（阿里云 ECS 2C2G）

> 适用环境：阿里云 ECS `47.120.50.34`（华南 2 河源 / Alibaba Cloud Linux 4 LTS 64 位 / 2 vCPU / 2 GiB RAM / 40 GiB ESSD / 2 Mbps 带宽）。  
> 部署策略：全部服务基于 `docker/prod/compose.yaml` 容器化编排，仅 Nginx 对公网暴露 `80` 端口；当前采用公网 IP 直连 HTTP 模式。

---

## 1. 服务器资源基线与注意事项

| 项目 | 当前配置 | 部署约束与应对 |
|---|---|---|
| 实例规格 | `ecs.e-c1m1.large`（2 vCPU / 2 GiB RAM，实际可用约 1.6 GiB） | 已确认维持 2C2G 不升配；稳态总内存约 500 MiB、可用 >1.1 GiB，开启 **4 GiB Swap**（`vm.swappiness=20`）兜底并为各容器设置 `mem_limit` |
| 操作系统 | Alibaba Cloud Linux 4 LTS 64 位 | 已预装 Docker 社区版；按需配置镜像加速源与日志轮转 |
| 公网 / 私网 IP | `47.120.50.34` / `172.29.153.95` | 安全组已放行 `22 / 80 / 443`，另开放 `8081 / 8443` 作为后续预留端口（当前宿主机仅监听 `22` 与 `80`，`8081 / 8443` 暂无服务监听）；`3306 / 6379 / 9000 / 9001 / 8000` 不对公网暴露 |
| 公网带宽 | 2 Mbps 固定带宽 | Nginx 开启 Gzip 压缩 + `/assets/` 1 年强缓存，降低首屏传输体积 |
| 系统盘 | 40 GiB ESSD Entry | Docker 容器日志限制 `10m × 3` 轮转，数据库备份仅保留最近 7 天 |
| 到期时间 | `2026-12-31 02:59:59` | 提醒：实例到期前及时续费或做好异地备份 |

---

## 2. 容器化架构与内存配额

所有服务运行在独立 Docker 网络 `yunshu-net` 内，通过服务名互访：

```mermaid
flowchart LR
    User["浏览器访问 http://47.120.50.34"] --> Web["web: Nginx 1.27 Alpine<br/>宿主机 :80"]
    Web -->|"/" 学员端静态产物| Portal["portal/dist"]
    Web -->|"/admin/" 管理端静态产物| Admin["admin/dist"]
    Web -->|"/api/" 反向代理| API["api: FastAPI + Uvicorn (1 worker)<br/>内部 :8000"]
    API --> MySQL["mysql: MySQL 8.4<br/>内部 :3306"]
    API --> Redis["redis: Redis 7.4 Alpine<br/>内部 :6379"]
    API --> MinIO["minio: 对象存储<br/>内部 :9000 / 私有桶 yszx-files"]
    API -.->|HTTPS 出网| LLM["DeepSeek API"]
```

| 容器服务 | 镜像 / 构建方式 | `mem_limit` | 关键调优 |
|---|---|---|---|
| `web` | `node:22-alpine` 多阶段构建 → `nginx:1.27-alpine` | `64m` | Gzip、强缓存、SPA 回退、`client_max_body_size 25m`、`proxy_read_timeout 300s` |
| `api` | `python:3.13-slim` + `uv`（按 `uv.lock` 锁定） | `512m` | `--workers 1 --proxy-headers --forwarded-allow-ips=*`（兼容内存预览态与单机内存） |
| `mysql` | `mysql:8.4` | `512m` | `innodb_buffer_pool_size=256M`、`performance_schema=OFF`、`max_connections=50`、`utf8mb4` |
| `minio` | `debian:bookworm-slim` + 预编译 MinIO 二进制（见 §8） | `256m` | 私有桶 `yszx-files`，不对外暴露 9000/9001 |
| `redis` | `redis:7.4-alpine` | `96m` | `--maxmemory 64mb --maxmemory-policy allkeys-lru --appendonly yes` |

> 容器内存上限合计 `1440m`，预留约 560 MiB 给操作系统与 Docker Daemon；4 GiB Swap 兜底镜像构建、Excel/PDF 导入及 Argon2id 哈希峰值。

---

## 3. 生产适配与安全设计

1. **前后端地址解耦**：
   - 学员端 `App.vue` 构建时注入 `VITE_ADMIN_URL=/admin/login`。
   - 管理端 `AdminLayout.vue` 与 `LoginView.vue` 读取 `VITE_PORTAL_URL`，构建时注入 `VITE_PORTAL_URL=/`。
2. **Origin 校验与 Cookie**：
   - 当前 IP 直连 HTTP 模式：
     - `STUDENT_ALLOWED_ORIGINS=["http://47.120.50.34"]`
     - `ADMIN_ALLOWED_ORIGINS=["http://47.120.50.34"]`
     - `STUDENT_COOKIE_SECURE=false`、`ADMIN_COOKIE_SECURE=false`
   - 后续接入域名 HTTPS 后，将 Origin 改为 `https://域名` 并将 `*_COOKIE_SECURE` 设为 `true`。
3. **真实客户端 IP 透传**：
   - Nginx 使用 `proxy_set_header X-Forwarded-For $remote_addr;` 覆盖客户端伪造头。
   - Uvicorn 开启 `--proxy-headers --forwarded-allow-ips=*`（`8000` 端口不对公网开放），保证管理端登录限流（5 分钟 10 次/IP）与审计日志记录真实来源 IP。
4. **生产接口文档关闭**：
   - `APP_ENV=production` 时 FastAPI 自动关闭 `/api/docs` 与 `/api/openapi.json`。
5. **凭据与敏感文件隔离**：
   - 真实环境变量仅保存在服务器 `/opt/yunshu/docker/prod/.env`（权限 `600`），不入版本库、不打包进镜像。
   - 固定 `PRESENTATION_TOKEN_SECRET`，避免容器重启后进行中的刷题令牌失效。
   - `.dockerignore` 排除 `Notes.md`、`.env`、`backend/.backups` 等（含中文路径的 `文档数据/` 目录在 `rsync` 同步时排除，避免触发 Docker 24 BuildKit 非 ASCII 报错，见 §8.3）。

---

## 4. 部署目录结构

```text
docker/prod/
├── compose.yaml            # 5 个核心服务编排、健康检查、内存限制、日志轮转
├── Dockerfile.api          # 后端 Python 3.13 + uv 镜像
├── Dockerfile.web          # 双前端多阶段构建 + Nginx 运行镜像
├── Dockerfile.minio        # MinIO 镜像（使用预编译二进制）
├── Dockerfile.minio.source # MinIO 源码编译版（备用，需大内存环境）
├── minio-bin/              # 预编译 MinIO 二进制目录（仅存 ECS 本地，不入版本库）
├── nginx.conf              # /、/admin/、/api/ 统一反向代理与 Gzip/缓存规则
├── mysql.cnf               # 2C2G 专用 MySQL 8.4 参数调优
├── backup-db.sh            # 每日 mysqldump 压缩备份并清理 7 天前旧备份
└── .env.example            # 生产环境变量模板
```

---

## 5. 标准部署流程

### 5.1 初始化 ECS 环境
1. 使用 SSH 私钥登录服务器（默认 `root@47.120.50.34`）。
2. 检查并配置 4 GiB Swap（`/swapfile`、`vm.swappiness=20`）。
3. 确认 Docker 与 `docker compose` 版本；如拉取镜像慢或超时，在 `/etc/docker/daemon.json` 配置国内镜像加速源。
4. 创建目录 `/opt/yunshu` 与 `/opt/yunshu/backups`。

### 5.2 同步代码与生成 `.env`
1. 通过 `git clone`（或 `rsync` 排除 `.git`、`Notes.md`、`node_modules`、`.venv`、`.env`、`backend/.backups`、`文档数据`、`prototype`）将项目同步到 `/opt/yunshu`。
2. 基于 `docker/prod/.env.example` 创建 `/opt/yunshu/docker/prod/.env`（权限 `600`），生成全新的强随机 MySQL / MinIO / `PRESENTATION_TOKEN_SECRET` 密码，并配置 `LLM_*`（DeepSeek）。

### 5.3 准备 MinIO 镜像、启动基础服务与数据迁移（方案 A）
0. MinIO 镜像须先准备好预编译二进制 `docker/prod/minio-bin/minio`（该目录不入版本库），做法见 §8。
1. 在本机导出 MySQL `yunshu` 全量数据（`mysqldump --single-transaction --routines --triggers --hex-blob --no-tablespaces --set-gtid-purged=OFF`）并压缩上传至 ECS。
2. 如本机 MinIO `yszx-files` 桶存在业务文件（如平台 Logo/头像），一并打包上传。
3. 在 ECS 启动基础服务：
   ```bash
   cd /opt/yunshu
   docker compose -f docker/prod/compose.yaml up -d mysql redis minio
   ```
4. 导入 MySQL 数据，校验关键业务表行数与 `alembic_version`。

### 5.4 构建并启动应用服务
1. 构建镜像：
   ```bash
   cd /opt/yunshu
   docker compose -f docker/prod/compose.yaml build api web
   ```
2. 使用 `api` 镜像执行 MinIO 私有桶 `yszx-files` 幂等初始化（及导入对象文件）、运行 `alembic upgrade head` 确认结构在最新版本、校验配置解析。
3. 启动全部服务：
   ```bash
   docker compose -f docker/prod/compose.yaml up -d
   ```
4. 清理本机和服务器上的临时导出文件。

---

## 6. 验收清单（2026-12-24 服务端与接口验收已通过）

- [x] `GET http://47.120.50.34/api/v1/health` 返回 `200`，状态为 `ok`
- [x] `GET http://47.120.50.34/api/v1/ready` 返回 `200`，`mysql` / `redis` / `minio` 全为 `ok`
- [x] `GET http://47.120.50.34/api/docs` 返回 `404`（生产文档已关闭）
- [x] `GET http://47.120.50.34/api/v1/platform/settings`、`files/2`、`files/3` 与 `/api/v1/portal/home` 返回 `200` 及真实业务数据
- [x] 学员端 `/`、`/routes` 与管理端 `/admin/`、`/admin/login` 均返回 `200`，静态 JS/CSS 已开启 Gzip + 1 年强缓存，且打包产物均不含 `127.0.0.1` 硬编码
- [x] Origin 白名单校验正常（非法来源 `POST /api/v1/admin/auth/sessions` 返回 `403`，合法来源错误凭据返回 `401`）
- [x] ECS `api` 容器内实测 DeepSeek API（`https://api.deepseek.com/v1/models`）鉴权成功，`deepseek-flash` 模型可用
- [x] `docker compose -f docker/prod/compose.yaml ps` 全部 5 个服务正常运行（`api`/`web`/`mysql`/`redis` 均为 `healthy`），0 次重启、0 次 OOM，稳态总内存约 500 MiB、可用 >1.1 GiB
- [x] 每日 03:30 MySQL 自动备份 cron 已写入并手动试跑通过
- [ ] 待用户在浏览器中自行登录体验学员端、管理端看板与 AI 面试/判分完整流程（本机 Chrome 未开启远程调试，未代测浏览器 UI）

---

## 7. 日常运维与备份

### 更新发布
```bash
cd /opt/yunshu
# 拉取最新代码（如使用 git）或从本机 rsync 同步
git pull origin main
docker compose -f docker/prod/compose.yaml build api web
docker compose -f docker/prod/compose.yaml run --rm api /app/.venv/bin/alembic upgrade head
docker compose -f docker/prod/compose.yaml up -d
```

### 定时备份
在 ECS 的 `crontab -e` 中添加每日凌晨 3:30 自动备份：
```cron
30 3 * * * /opt/yunshu/docker/prod/backup-db.sh >> /opt/yunshu/backups/backup.log 2>&1
```

### 常用排查命令
```bash
docker compose -f /opt/yunshu/docker/prod/compose.yaml ps
docker compose -f /opt/yunshu/docker/prod/compose.yaml logs -f --tail=100 api
docker compose -f /opt/yunshu/docker/prod/compose.yaml logs -f --tail=100 web
docker stats --no-stream
free -h
```

---

## 8. 部署经验与已知限制

### 8.1 ECS 位于中国大陆，访问境外资源受限
华南 2（河源）机房访问 Docker Hub、GitHub、PyPI/npm 官方源很慢或不通，与使用者所在地网络无关。因此：
- `docker/daemon.json` 配置了国内镜像加速（`docker.m.daocloud.io`、`docker.1ms.run`、`docker.xuanyuan.me`）。
- `Dockerfile.api` 使用阿里云 PyPI 镜像；`Dockerfile.web` 使用 npmmirror；代码用 `rsync` 从本机同步，不依赖 `git clone`。
- 本机（海外）向 ECS 上传大文件速度波动很大（5 KB/s ~ 10 MB/s），请使用 `rsync --partial --inplace` 断点续传。

### 8.2 MinIO 镜像来源
MinIO 已停止发布社区版镜像，Docker Hub / Quay 及各国内镜像站均无法拉取 `minio/minio`；ECS 仅 1.6 GiB 内存，从源码编译会严重 Swap 抖动（实测 1 小时以上仍未完成）。采用方案：
1. 在内存充足的机器上交叉编译 linux/amd64 静态二进制（本机 Mac 约 1.5 分钟）：
   ```bash
   docker run --rm --platform linux/arm64 -e GOOS=linux -e GOARCH=amd64 -e CGO_ENABLED=0 \
     -v "$PWD/minio-bin":/out golang:1.24.8-bookworm sh -c \
     'go install -trimpath -ldflags="-s -w" github.com/minio/minio@RELEASE.2025-10-15T17-29-55Z && cp /go/bin/linux_amd64/minio /out/minio'
   ```
   （本机若为 x86 则去掉 `--platform linux/arm64`。）
2. 压缩后上传到 ECS `/opt/yunshu/docker/prod/minio-bin/minio`，再执行 `docker compose -f docker/prod/compose.yaml build minio`。
3. 保留 `Dockerfile.minio.source`（源码编译版），仅供内存充足的服务器使用。

### 8.3 其他注意事项
- `.dockerignore` 不能写含中文的路径（Docker 24 BuildKit 会报 `exclude-patterns ... non-printable ASCII`）；`文档数据/` 目录靠 `rsync --exclude` 在同步时排除。
- macOS `tar` 打包的文件会带 `._*` 文件，导入 MinIO 前须过滤。
- 在 `ssh host 'pkill -f "go install"'` 这类命令里，匹配串会命中远端 shell 自己的命令行导致连接被杀（退出码 255），应写成 `pkill -f "[g]o install"`。
- 生产环境 `APP_ENV=production` 会关闭 `/api/docs`，需要查看接口文档时请在本机开发环境使用。

### 后续升级 HTTPS（接入备案域名时）
1. 将域名 A 记录解析至 `47.120.50.34`。
2. 申请 SSL 证书（如 Let's Encrypt / 阿里云免费证书）挂载至 Nginx，配置 `443` 与 `80 -> 443` 重定向，并在 `compose.yaml` 暴露 `443:443`。
3. 更新 `docker/prod/.env`：将 `STUDENT_ALLOWED_ORIGINS`、`ADMIN_ALLOWED_ORIGINS` 改为 `["https://你的域名"]`，将 `STUDENT_COOKIE_SECURE=true`、`ADMIN_COOKIE_SECURE=true`，重启 `api` 服务。
