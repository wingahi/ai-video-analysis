FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/srv/app

# 全能力镜像：ffmpeg、WeasyPrint(Pango/Cairo)、OpenCV/MediaPipe 运行库、中文字体
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg curl \
        libpango-1.0-0 libpangoft2-1.0-0 libcairo2 libgdk-pixbuf-2.0-0 \
        libffi8 libgl1 libglib2.0-0 libsm6 libxext6 libxrender1 \
        libsndfile1 libgomp1 \
        fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv/app
# 本地/CPU 部署默认安装 CPU 轮子，避免拉取 nvidia_* 依赖；
# 上 GPU 真机时另行构建：docker build --build-arg TORCH_VARIANT=gpu ...
ARG TORCH_VARIANT=cpu
# 国内网络可传 --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple；
# 默认仍用 PyPI 官方源，保证公开可复现。
ARG PIP_INDEX_URL=https://pypi.org/simple
ENV PIP_RETRIES=10 \
    PIP_TIMEOUT=120
COPY pyproject.toml ./
COPY app ./app
COPY scripts ./scripts
COPY alembic.ini ./
RUN pip install --index-url "$PIP_INDEX_URL" --upgrade pip \
    && if [ "$TORCH_VARIANT" = "cpu" ]; then \
         pip install --index-url https://download.pytorch.org/whl/cpu torch==2.2.2 torchaudio==2.2.2; \
       fi \
    && pip install --index-url "$PIP_INDEX_URL" .

# 本地说话人分离兜底模型（sherpa-onnx）：公开下载、无需任何平台授权，约 34MB。
# pyannote segmentation-3.0 转 ONNX（MIT，CNRS）+ 3D-Speaker CAM++ zh/en（Apache-2.0）。
ARG SHERPA_ONNX_RELEASE_BASE=https://github.com/k2-fsa/sherpa-onnx/releases/download
ENV DIARIZATION_LOCAL_MODEL_DIR=/srv/models/diarization
RUN set -e; \
    mkdir -p "$DIARIZATION_LOCAL_MODEL_DIR" /tmp/diar; \
    download() { \
        url="$1"; out="$2"; \
        for attempt in 1 2 3 4 5; do \
            if curl -fL --retry 5 --retry-all-errors --retry-delay 2 \
                --connect-timeout 20 -o "$out" "$url"; then \
                return 0; \
            fi; \
            echo "model download failed (attempt $attempt): $url"; \
            sleep 3; \
        done; \
        return 1; \
    }; \
    download "${SHERPA_ONNX_RELEASE_BASE}/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2" \
        /tmp/diar/segmentation.tar.bz2; \
    python -c "import tarfile; tarfile.open('/tmp/diar/segmentation.tar.bz2').extractall('$DIARIZATION_LOCAL_MODEL_DIR')"; \
    rm -rf /tmp/diar; \
    download "${SHERPA_ONNX_RELEASE_BASE}/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx" \
        "$DIARIZATION_LOCAL_MODEL_DIR/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"; \
    ls -lh "$DIARIZATION_LOCAL_MODEL_DIR"

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=10s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/healthz || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
