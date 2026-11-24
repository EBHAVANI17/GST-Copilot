# GST Copilot 2.0: Production Deployment & Operations Guide

**Document Version:** 2.0.0
**Classification:** Enterprise SRE / DevOps Runbook
**Target Architecture:** Kubernetes 1.28+ / Managed EKS / GKE / On-Premise Sovereign Cloud

---

## 1. Overview & Architecture Reference

GST Copilot 2.0 is designed for high-availability cloud-native deployment. The operational stack separates workloads into:
1. **Stateless API Services (`gst-copilot-api`):** Horizontal Pod Autoscaled ($4 \dots 32$ replicas) FastAPI instances serving UI, statutory `/ask` multi-hop RAG queries, and invoice checks.
2. **Asynchronous Distributed Workers (`gst-copilot-worker`):** Multi-queue `arq` workers ($4 \dots 24$ replicas) handling PDF parsing, multi-record candidate extraction, and batch GSTR-2B reconciliations.
3. **Database Pre-Deployment Job (`gst-copilot-migration`):** Automated Alembic migration Job executed prior to rolling updates.
4. **Data Persistence (Stateful):** PostgreSQL 16 with `pgvector` extension and Redis 7 cluster.

---

## 2. Infrastructure Prerequisites

| Component | Minimum Specification | Recommended Production |
| :--- | :--- | :--- |
| **Kubernetes Version** | v1.28+ | v1.30+ |
| **PostgreSQL Database** | PostgreSQL 16 + pgvector 0.5+ | AWS Aurora PostgreSQL / Managed Cloud SQL (Read/Write Replicas) |
| **Redis Cluster** | Redis 7.0+ (Standalone or Cluster) | AWS ElastiCache / Redis Enterprise with Multi-AZ |
| **Ingress Controller** | Ingress-NGINX v1.8+ | Ingress-NGINX with TLS termination and Let's Encrypt |
| **Cert-Manager** | v1.12+ | Automated TLS certificate lifecycle management |
| **Metrics Server** | Kubernetes Metrics Server | Prometheus Operator + Node Exporter |

---

## 3. Directory Structure of Manifests

All production Kubernetes manifests are organized under `deploy/k8s/`:

```text
deploy/k8s/
├── namespace.yaml           # Dedicated namespace 'gst-copilot-prod' with PodSecurityStandards
├── configmap.yaml           # Non-sensitive runtime application configurations
├── secrets.yaml.template    # Template for database credentials, LLM keys, and HMAC secrets
├── migration-job.yaml       # Alembic schema migration Job
├── api-deployment.yaml      # FastAPI deployment with securityContext and tmpfs spool
├── worker-deployment.yaml   # Distributed background worker deployment
├── service.yaml             # ClusterIP service on port 8000
├── ingress.yaml             # Ingress with TLS, body buffering disabled, 10MB upload cap
├── hpa.yaml                 # Horizontal Pod Autoscalers for API and Worker pods
└── kustomization.yaml       # Kustomize entrypoint for GitOps (ArgoCD / Flux)
```

---

## 4. Step-by-Step Deployment Procedure

### Step 1: Provision Namespace & Cluster Secrets
Copy the template and inject production secrets:
```bash
cp deploy/k8s/secrets.yaml.template deploy/k8s/secrets.yaml
```
Populate `deploy/k8s/secrets.yaml` with production credentials:
- `DATABASE_URL`: Primary PostgreSQL 16 connection string (asyncpg driver).
- `REDIS_URL`: Redis connection string with authentication.
- `LLM_API_KEY`: Inference endpoint token.
- `IDENTITY_ASSERTION_SECRET`: 64-character hex key for HMAC identity verification.

Apply namespace and secrets:
```bash
kubectl apply -f deploy/k8s/namespace.yaml
kubectl apply -f deploy/k8s/secrets.yaml
```

### Step 2: Execute Database Migrations
Before deploying new API pods, execute the schema migration job:
```bash
kubectl apply -f deploy/k8s/configmap.yaml
kubectl apply -f deploy/k8s/migration-job.yaml

# Wait for migration completion
kubectl wait --for=condition=complete job/gst-copilot-migration -n gst-copilot-prod --timeout=180s
```

### Step 3: Deploy Full Platform via Kustomize
Deploy the entire application suite including API, Workers, Service, Ingress, and HPAs:
```bash
kubectl apply -k deploy/k8s
```

### Step 4: Verify Rollout Status
Verify that all deployment pods reach `Running` and `Ready` states:
```bash
kubectl get pods -n gst-copilot-prod -l app.kubernetes.io/name=gst-copilot
kubectl rollout status deployment/gst-copilot-api -n gst-copilot-prod
kubectl rollout status deployment/gst-copilot-worker -n gst-copilot-prod
```

---

## 5. Health Probes & Operational Verification

### Liveness Probe (`/health`)
Checks if the Python Uvicorn process is active. Does not touch dependencies.
```bash
curl -f https://gst-copilot.company.internal/health
# Expected: {"status": "ok", "version": "0.24.0"}
```

### Readiness Probe (`/ready`)
Verifies active connectivity to PostgreSQL and Redis, and confirms that statutory BGE embeddings and cross-encoder models are warm.
```bash
curl -f https://gst-copilot.company.internal/ready
# Expected: {"status": "ready", "corpus_date": "...", "checks": {"postgres": {"ok": true}, "redis": {"ok": true}, "models": {"ok": true}}}
```

---

## 6. Security & Ingress Invariants

1. **Non-Root Execution:** All containers run as unprivileged user `app` (`UID 10001`).
2. **Read-Only Root Filesystem:** Root filesystem is mounted read-only.
3. **In-Memory Spooling (`tmpfs`):** Uploaded invoice files between 1MB and 5MB spool strictly to an in-memory `tmpfs` volume (`/tmp`, size 64Mi) to prevent sensitive financial data from touching disk storage.
4. **Proxy Buffering Disabled:** NGINX ingress specifies `nginx.ingress.kubernetes.io/proxy-buffering: "off"` to ensure direct streaming and no disk buffering of customer financial documents.
5. **Frame Security & Clickjacking Protection:** `X-Frame-Options: SAMEORIGIN` and `X-Content-Type-Options: nosniff` are strictly enforced.

---

## 7. Zero-Downtime Rollback Procedure

In the event of an operational anomaly, trigger an immediate zero-downtime rollback:
```bash
kubectl rollout undo deployment/gst-copilot-api -n gst-copilot-prod
kubectl rollout undo deployment/gst-copilot-worker -n gst-copilot-prod
```
