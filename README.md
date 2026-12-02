# AI 视频人物分析系统

视频上传/拉流 → 语音转写与说话人分离 → 视觉感知（人物/表情/细粒度手势）、OCR → 外部知识库检索与判定 → 报告、人工复核、评分校准与离线评测。后端 FastAPI，前端 Vue 3 + Vite + Element Plus，部署在 `deploy/`。知识库由外部 wgh-rag-system 维护，本系统只保留判定门禁目录。

## 目录结构

```text
.
├── backend/            # FastAPI 服务、Dramatiq worker、Scheduler、Alembic、测试
│   ├── app/
│   ├── tests/
│   ├── alembic.ini
│   ├── pyproject.toml
│   └── Dockerfile
├── frontend/           # Vue 3 + Vite + Element Plus 控制台
│   ├── src/
│   ├── nginx.conf
│   └── Dockerfile
├── deploy/             # docker compose 与环境变量模板
│   ├── docker-compose.yml
│   └── .env.example
├── knowledge-base/     # 外部知识库导入物料（PDF 为主 + Markdown 源文件 + 导入说明）
├── testdata/           # 两个门禁目录的合成测试视频、样本定义、预期结论与生成脚本
└── docs/               # 需求、概设、详设、接口、评分、前端设计
```

后端唯一入口 `backend/app/main.py`，前端唯一入口 `frontend/src/main.ts`。

## 本地开发

### 后端（Python 3.11）

```bash
cd backend
python3.11 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp ../deploy/.env.example .env   # 按需修改数据库/Redis/S3/Token
alembic upgrade head
uvicorn app.main:app --reload --port 18000
```

- 启动时执行能力预检：缺 ffmpeg、ASR 模型、OCR、WeasyPrint、pyannote 说话人模型、MediaPipe 手势等依赖会直接启动失败，`/readyz` 返回 503 与 `missing[]`，不会降级产出部分报告。
- 说话人分离使用 `pyannote/speaker-diarization-3.1`，需在 `.env` 配置 `HF_TOKEN`（并接受模型条款）；`DIARIZATION_DEVICE` 支持 `auto/cpu/cuda`。
- 鉴权默认 `AUTH_TOKEN_MODE=jwt`：直接接受 wgh-rag-system 本地会话凭证（HS256，密钥 `AUTH_JWT_SECRET` 与其 `WGH_AUTH_LOCAL_JWT_SECRET` 相同，校验 `iss`/`aud`=`wgh-local`、`tokenType=local`、`exp`）。`roles=admin` 映射为本系统全量 scope，`scopes`/`scope` claim 直通，租户取 `tenantId`。另有 `registry`（静态注册表，开发默认 Token `dev-token`）与 `parse_only`（仅 dev/test 显式开关，不验签）两种模式。详见 [test-cases.md](docs/test-cases.md)。
- 获取可互通 Token：用 wgh-rag-system 账号登录（`POST http://localhost:8080/api/auth/login`）；本系统反签：`cd deploy && ../backend/.venv/bin/python ../backend/scripts/issue_token.py --sub admin --user-id 16 --roles admin --tenant default --pv 2`。
- 后端镜像默认安装 **CPU 版** torch/torchaudio（不含 `nvidia_*`，镜像更小、构建更快）；GPU 真机部署时用 `docker build --build-arg TORCH_VARIANT=gpu` 另行构建 GPU 镜像。
- 需要 PostgreSQL 15、Redis；对象存储默认使用本地共享卷（`OBJECT_STORE_BACKEND=local`，短期限时签名 URL），也可切换 S3/MinIO。`deploy/` 的 compose 会启动 PostgreSQL、Redis、API、Worker、Scheduler 与前端。
- 判定门禁目录内置在 `backend/app/judge/rule_catalog.py`；条款正文由外部 wgh-rag-system 知识库维护，本系统不存储/不检索知识。导入物料见 [knowledge-base/README.md](knowledge-base/README.md)（PDF + Markdown，含导入与窗口绑定步骤）。

### 前端（Node 20+）

```bash
cd frontend
npm install
npm run dev        # http://localhost:15173，/api 代理到 127.0.0.1:18000
npm run build      # 类型检查 + 生产构建
```

登录页输入 Token，前端调用 `GET /api/v1/me` 校验并读取 scope；Token 存 sessionStorage，401 自动清除会话。

### 一键部署

```bash
cd deploy
cp .env.example .env
docker compose up --build
```

- 控制台：`http://localhost:18080`（nginx 托管静态资源并把 `/api/` 反代到容器内 `api:8000`）。
- API 文档：`http://localhost:18000/docs`。
- 宿主机端口（避开 wgh-rag-system 占用的 8080/8000/5173/9090/5432/6379）：前端 `18080`、API `18000`、PostgreSQL `15432`、Redis `16379`；容器内互访端口仍为 80/8000/5432/6379。
- 统一入口：`http://localhost:18088`（按系统前缀）—— `/video-analysis/` → AIVA 前端、`/video-analysis/api/` → AIVA API、`/rag-system/` → wgh 前端、`/rag-system/api/` → wgh 后端（转发时剥离 `Origin`/`Referer`，规避对方仅白名单 5173 的 CORS 403）；根路径 302 到 `/video-analysis/`。该入口的 wgh 前端镜像由 `deploy/gateway/wgh-frontend.Dockerfile` 只读构建（基路径 `/rag-system/`），需先执行：

```bash
docker build -f deploy/gateway/wgh-frontend.Dockerfile \
  -t aiva-wgh-ui:gateway /Users/joe.wen/Desktop/ai-code/wgh-rag-system/rag-frontend
docker compose build frontend gateway && docker compose up -d frontend gateway
```

## 测试

```bash
cd backend
pytest
```

判定门禁文档与配套测试视频：

```bash
# 重新生成外部知识库导入文档（PDF 为主，附 Markdown 源文件）
backend/.venv/bin/python backend/scripts/build_kb_docs.py

# 查看样本与预期结论；生成需要 ffmpeg 与中文 TTS（macOS say）
python3 testdata/generate.py --list
python3 testdata/generate.py

# 离线评测（需先在「评测平台」导入真实人工标注）
cd backend
python -m app.evaluation.cli --dataset-id evalds_xxx --output var/eval-report.md --iou 0.3
```

训练侧仅为可运行骨架，只导出数据集快照与 manifest，不执行训练、不产出指标：

```bash
cd backend
python -m app.training.train --config scripts/train.example.json --output-dir var/training
```

评分校准流程：在任务报告页/「评分校准」录入真实人工评分 → 计算校准 → 启用后新任务的报告写入 `scoringMode=CALIBRATED` 与 `calibrationId`。

## 文档

| 文档 | 内容 |
|------|------|
| [requirements-analysis.md](docs/requirements-analysis.md) | 需求与验收口径 |
| [design-overview.md](docs/design-overview.md) | 总体架构、部署、安全 |
| [detailed-design.md](docs/detailed-design.md) | 模块、数据模型、实施顺序 |
| [api-design.md](docs/api-design.md) | 北向 API、Webhook、错误码 |
| [scoring-spec.md](docs/scoring-spec.md) | 评分与判定口径 |
| [frontend-design.md](docs/frontend-design.md) | 页面清单、权限点、联调与运行 |
| [testdata/README.md](testdata/README.md) | 规则包测试视频覆盖矩阵、预期结论与重新生成方式 |
