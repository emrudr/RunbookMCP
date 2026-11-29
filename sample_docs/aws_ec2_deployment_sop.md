# AWS EC2 Deployment Standard Operating Procedure (1–2 GB RAM)

## Target Instance Profile
- **Instance Type:** `t3.small` (2 vCPU, 2 GB RAM) or `t3.micro` (1 GB RAM with 2 GB swap).
- **OS:** Ubuntu 24.04 LTS with Docker Engine and Docker Compose v2 plugin.
- **Memory Budget:**
  - PostgreSQL 16 + `pgvector`: ~350 MB
  - Redis 7 Alpine: ~64 MB (`--maxmemory 128mb`)
  - FastAPI + FastEmbed ONNX (`BAAI/bge-small-en-v1.5`): ~450 MB

## Swap Configuration (Required on 1 GB Instances)
```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

## Deployment Steps
1. Pull the latest release tag: `git fetch --tags && git checkout v1.0.0`
2. Verify `.env` contains production `ANTHROPIC_API_KEY`, `POSTGRES_PASSWORD`, and `REDIS_URL`.
3. Build and start containers in detached mode:
   `docker compose up -d --build`
4. Seed initial runbooks:
   `docker compose exec api python scripts/seed_docs.py`
5. Verify health endpoint:
   `curl -sf http://localhost:8000/health` (must return `"status": "healthy"`).

## Rollback Procedure
If `/health` fails or 5xx errors spike after deploy:
1. Check container logs: `docker compose logs --tail=100 api`
2. Check out the previous known-good git tag and run `docker compose up -d --build`.
