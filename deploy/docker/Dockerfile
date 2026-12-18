FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AGENTLENS_DB=/data/agentlens.db

WORKDIR /app
COPY . /app

RUN mkdir -p /data
VOLUME ["/data"]

EXPOSE 4317 8787

# 零第三方依赖：不需要 pip install
CMD ["python", "-m", "agentlens", "serve", "--port", "4317", "--viewer", "8787"]
