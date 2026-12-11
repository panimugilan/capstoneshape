# Architecture & Design Decisions

## System Overview

`ops-notes-api` is a containerized Python HTTP service backed by PostgreSQL, structured for a production handoff to an operations team.

![Production AWS Architecture](./architecture.svg)

```mermaid
flowchart LR
    User([Clients]) -->|HTTPS 443| ALB[Application Load Balancer<br/>Public Subnets]
    ALB -->|HTTP 8080 /readyz| ECS1[ECS Fargate Task AZ-a<br/>Private App Subnet]
    ALB -->|HTTP 8080 /readyz| ECS2[ECS Fargate Task AZ-b<br/>Private App Subnet]
    ECS1 -->|TCP 5432 SSL| RDS[(RDS PostgreSQL Primary<br/>Isolated DB Subnet)]
    ECS2 -->|TCP 5432 SSL| RDS
    RDS <-->|Sync Replication| RDS2[(RDS Multi-AZ Standby)]
    ECS2 -.->|Pull Image / Secret| Platform[ECR & Secrets Manager]
    ECS2 -->|JSON Logs & Metrics| CW[CloudWatch Logs, Dashboard & 7 Alarms]
    CW -->|Threshold Breached| SNS[SNS Ops Alerts]
    RDS -.->|Daily 03:00 UTC + 14d PITR| Backup[AWS Backup Vault]
```

## Component Breakdown

| Layer | Resource | Purpose |
| --- | --- | --- |
| **Ingress** | Application Load Balancer (`aws_lb.main`) | Public entry point across 2 AZs. Terminates TLS 1.3 when `acm_certificate_arn` is provided and routes `/readyz` health checks to ECS tasks. |
| **Compute** | ECS Fargate (`aws_ecs_service.app`) | Serverless containers running in private subnets with no public IPs, least-privilege IAM roles, and `deployment_circuit_breaker` auto-rollback enabled. |
| **Database** | RDS PostgreSQL 16 (`aws_db_instance.main`) | Multi-AZ encrypted PostgreSQL in isolated DB subnets (no route to Internet Gateway), storage autoscaling (`20–100 GiB`), and Performance Insights enabled. |
| **Secrets** | AWS Secrets Manager | Generates and stores the DB connection string (`DATABASE_URL`), injected into the container at runtime—never committed to Git or Terraform vars. |
| **Backups** | RDS Automated Backups + AWS Backup | 14-day RDS automated snapshots with Point-in-Time Recovery (PITR), `deletion_protection`, final snapshot on destroy, plus a 35-day AWS Backup Vault policy. |
| **Observability** | CloudWatch + SNS + Prometheus `/metrics` | Structured single-line JSON logs (30-day retention), CloudWatch Overview Dashboard, and 7 CloudWatch Alarms wired to an SNS email topic. |

## Key Design Decisions & Trade-offs

1. **ECS Fargate over EKS (Kubernetes)**
   - *Decision*: Run stateless API containers on ECS Fargate instead of EKS.
   - *Why*: Eliminates control-plane upgrades, worker-node patching, and cluster autoscaler maintenance for a single-service workload while preserving container isolation and rolling zero-downtime deployments.
2. **Managed RDS Multi-AZ over Self-Hosted PostgreSQL**
   - *Decision*: Use RDS PostgreSQL with Multi-AZ standby and automated backups.
   - *Why*: Provides automated failover, encrypted storage, WAL-based Point-in-Time Recovery, and OS/engine patching out of the box—critical for a small operations team.
3. **Three-Tier Network Isolation**
   - *Decision*: Separate public (ALB/NAT), private app (ECS), and isolated DB (RDS) subnets across two Availability Zones.
   - *Why*: Only the ALB is reachable from the internet; ECS tasks only accept port `8080` from the ALB security group; RDS only accepts port `5432` from the ECS security group and has zero route to an Internet Gateway.
4. **Separate Liveness (`/healthz`) and Readiness (`/readyz`)**
   - *Decision*: Container `HEALTHCHECK` probes `/healthz` (process alive), while the ALB Target Group probes `/readyz` (verifies live `SELECT 1` against PostgreSQL).
   - *Why*: Prevents the ALB from routing user traffic to tasks whose DB connectivity is broken, without causing unnecessary container restarts during transient DB failovers.
5. **Single NAT Gateway Default**
   - *Decision*: One NAT Gateway for outbound ECS calls (ECR pulls, Secrets Manager, CloudWatch) instead of one per AZ.
   - *Why*: Keeps baseline cost low for a capstone/small-prod footprint; adding a second NAT Gateway per AZ is a one-block change in `network.tf` if strict AZ-independent egress SLA is required.
