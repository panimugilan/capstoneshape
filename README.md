# Production-Shaped Deployment Capstone (`ops-notes-api`)

A production-shaped AWS deployment package ready for handoff to an operations team: containerized API service, Terraform Infrastructure as Code, automated backups, CloudWatch monitoring & SNS alerting, an architecture diagram, and operational runbooks for the two most likely failure modes.

## Deliverables Checklist

- **Infrastructure as Code**: Modular AWS Terraform configuration in [`infra/terraform/`](infra/terraform/) (VPC across 2 AZs, ALB, ECS Fargate with circuit-breaker rollback, Multi-AZ RDS PostgreSQL, Secrets Manager, ECR).
- **Backups**: 14-day RDS automated snapshots with Point-in-Time Recovery (PITR), deletion protection, final snapshot on destroy, plus a daily AWS Backup plan & vault (`infra/terraform/backups.tf`).
- **Monitoring & Alerts**: Structured JSON logging, `/healthz`, `/readyz`, and Prometheus `/metrics` endpoints in the app; CloudWatch Dashboard, 30-day log retention, and 7 CloudWatch Alarms wired to an SNS alert topic (`infra/terraform/monitoring.tf`), plus local Prometheus alert rules (`monitoring/alerts.yml`).
- **Runbooks**: Step-by-step triage, mitigation, and verification procedures for the two most likely failures (Service Outage / 5xx Spike and Database Failure / Restore) in [`docs/RUNBOOK.md`](docs/RUNBOOK.md).
- **Architecture Diagram**: Vector diagram in [`docs/architecture.svg`](docs/architecture.svg) and detailed design notes in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Architecture

![Production AWS Architecture](docs/architecture.svg)

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the full Mermaid diagram, network isolation rules, and trade-offs (e.g., ECS Fargate vs. EKS, managed RDS Multi-AZ, single NAT Gateway cost/availability balance).

---

## Repository Structure

```text
├── app/                     # Containerized Python HTTP service (/healthz, /readyz, /metrics, /api/v1/notes)
├── tests/                   # End-to-end HTTP integration tests
├── infra/terraform/         # AWS IaC (VPC, Security Groups, RDS, ECS Fargate, ALB, Backups, CloudWatch)
├── monitoring/              # Local Prometheus scrape config & alert rules
├── docs/
│   ├── architecture.svg     # System architecture diagram
│   ├── ARCHITECTURE.md      # Component breakdown and design decisions
│   └── RUNBOOK.md           # Operational runbook for top 2 failure modes + backup drill
├── Dockerfile               # Non-root production container with HEALTHCHECK
├── docker-compose.yml       # Local stack: app + PostgreSQL + Prometheus
└── .github/workflows/ci.yml # CI checks: Python tests + Terraform fmt/validate
```

---

## How to Run Locally

### 1. Run Unit & Integration Tests (Python 3.11+)
The test suite uses an in-memory SQLite repository so you can verify all HTTP endpoints without external dependencies:

```bash
python -m unittest discover -s tests -v
```

You can also run the server directly for quick local testing:

```bash
python -m app.server
# Verify in another terminal:
curl http://127.0.0.1:8080/healthz
curl http://127.0.0.1:8080/readyz
curl -X POST http://127.0.0.1:8080/api/v1/notes -H "Content-Type: application/json" -d '{"title":"Check backups"}'
```

### 2. Run Full Local Stack (App + PostgreSQL + Prometheus)
```bash
docker compose up --build
```
- API: `http://localhost:8080/healthz`, `http://localhost:8080/readyz`, `http://localhost:8080/metrics`
- Prometheus UI & alert rules: `http://localhost:9090`

---

## How to Deploy to AWS (Terraform)

1. **Configure variables:**
   ```bash
   cd infra/terraform
   cp terraform.tfvars.example terraform.tfvars
   # Edit terraform.tfvars and set alert_email (and optional acm_certificate_arn)
   ```
2. **Validate and plan:**
   ```bash
   terraform init
   terraform fmt -check
   terraform validate
   terraform plan -out=tfplan
   ```
3. **Provision infrastructure:**
   ```bash
   terraform apply tfplan
   ```
4. **Build and push container image to ECR:**
   ```bash
   ECR_URL=$(terraform output -raw ecr_repository_url)
   aws ecr get-login-password --region us-east-1 | docker login --username AWS --password-stdin "$ECR_URL"
   docker build -t "${ECR_URL}:latest" ../..
   docker push "${ECR_URL}:latest"
   aws ecs update-service \
     --cluster "$(terraform output -raw ecs_cluster_name)" \
     --service "$(terraform output -raw ecs_service_name)" \
     --force-new-deployment
   ```
5. **Confirm SNS alert subscription:** Check the inbox for `alert_email` and click **Confirm subscription** so CloudWatch alarms deliver notifications.

> **Note:** For team/production usage, uncomment the `backend "s3"` block in [`infra/terraform/versions.tf`](infra/terraform/versions.tf) after creating your state bucket and DynamoDB lock table.
