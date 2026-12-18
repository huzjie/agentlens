# 部署

AgentLens 没有常驻依赖，部署形态就三种：**直接跑 CLI**、**容器里跑接收端**、**systemd 托管看板**。

## 1. 直接跑（最简单）

```bash
pip install -e .            # 或直接 python -m agentlens（仓库根）
python -m agentlens serve --port 4317 --viewer 8787
```

`serve` 会同时起 OTLP/HTTP 接收端（`/v1/traces`）和看板（`/`）。
接收端与看板都能单独起（`--viewer` 可省）。

## 2. 容器

```bash
docker build -f deploy/docker/Dockerfile -t agentlens:1.0.0 .
docker run -p 4317:4317 -p 8787:8787 -v $PWD/data:/data agentlens:1.0.0
```

或者 `docker compose -f deploy/docker/docker-compose.yml up`。

## 3. systemd（看板托管）

```bash
sudo cp deploy/systemd/agentlens.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now agentlens
journalctl -u agentlens -f
```

## 4. Kubernetes

`deploy/k8s/` 下有 `deployment.yaml` / `service.yaml` / `configmap.yaml`；
Helm chart 在 `deploy/helm/agentlens/`。

## 5. nginx 反代

`deploy/nginx/agentlens.conf` 提供一个最小配置（含 `proxy_buffering off`，
因为 OTLP 是小包高频，缓冲反而拖延迟）。

## 健康检查

```bash
curl -s http://127.0.0.1:8787/health      # {"status":"ok","spans":N}
python tools/healthcheck.py               # 5 项探针（含 doctor）
```

## 配置

- 预设文件在 `configs/*.json`；`configs/default.json` 是稳态默认。
- 接收端 body 上限由 `max_body_bytes` 控制（默认 8MB，超限先读完 body 再回 413——
  Windows 上不读完直接断开会导致 `WinError 10053`，见 ADR-0008）。
- 数据库路径用 `AGENTLENS_DB` 环境变量指定（容器里挂到 `/data`）。
