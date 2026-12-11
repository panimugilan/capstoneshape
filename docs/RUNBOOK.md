# Operations Runbook — `ops-notes-api`

**Service Owner:** Platform / Backend Engineering  
**On-Call Escalation:** `oncall-ops@example.com` (via SNS topic `ops-notes-prod-ops-alerts`)  
**Dashboard:** CloudWatch Dashboard `ops-notes-prod-overview`  
**Logs:** CloudWatch Log Group `/ecs/ops-notes-prod-api`

---

## Quick Reference: Endpoints & Health Checks

| Endpoint | Expected Response | Purpose |
| --- | --- | --- |
| `GET /healthz` | `200 {"status": "ok", ...}` | Process liveness (used by container health check) |
| `GET /readyz` | `200 {"ready": true, "database": "up"}` | Readiness including live DB `SELECT 1` (used by ALB) |
| `GET /metrics` | `200` Prometheus text metrics | Request totals, latency sums, and `db_connectivity_up` |

---

## Failure 1: Service Outage / High HTTP 5xx Error Rate

**Likely Causes:** Bad application deployment, container CrashLoop due to missing/invalid secret, or sudden traffic spike exhausting task CPU/memory.

### 1. Triggering Alerts
- `ops-notes-prod-alb-5xx-high` (`HTTPCode_Target_5XX_Count >= 5` in 2 minutes)
- `ops-notes-prod-alb-no-healthy-hosts` (`HealthyHostCount < 1`)
- `ops-notes-prod-ecs-cpu-high` / `ops-notes-prod-ecs-memory-high`

### 2. Triage (First 5 Minutes)

1. **Check live endpoints from your workstation or bastion:**
   ```bash
   ALB_DNS=$(terraform -chdir=infra/terraform output -raw alb_dns_name)
   curl -i "http://${ALB_DNS}/healthz"
   curl -i "http://${ALB_DNS}/readyz"
   ```
2. **Inspect ECS service events and stopped task reasons:**
   ```bash
   aws ecs describe-services \
     --cluster ops-notes-prod-cluster \
     --services ops-notes-prod-service \
     --query 'services[0].{running:runningCount,desired:desiredCount,events:events[0:5]}'

   # List recently stopped tasks and inspect exit code / stoppedReason
   STOPPED_TASK=$(aws ecs list-tasks \
     --cluster ops-notes-prod-cluster \
     --service-name ops-notes-prod-service \
     --desired-status STOPPED \
     --query 'taskArns[0]' --output text)

   aws ecs describe-tasks \
     --cluster ops-notes-prod-cluster \
     --tasks "$STOPPED_TASK" \
     --query 'tasks[0].{stoppedReason:stoppedReason,containers:containers[*].{name:name,exitCode:exitCode,reason:reason}}'
   ```
3. **Tail recent structured JSON application logs:**
   ```bash
   aws logs tail /ecs/ops-notes-prod-api --since 15m --format short
   ```

### 3. Mitigation & Recovery

- **Case A — Bad deployment (errors started immediately after a release):**
  1. Check whether the ECS deployment circuit breaker already triggered an automatic rollback in `events`.
  2. If a faulty revision is still active, roll back to the previous known-good task definition revision:
     ```bash
     # List recent task definition revisions
     aws ecs list-task-definitions --family-prefix ops-notes-prod-task --sort DESC --max-items 5

     # Roll back to previous stable revision (replace :N with the prior revision)
     aws ecs update-service \
       --cluster ops-notes-prod-cluster \
       --service ops-notes-prod-service \
       --task-definition ops-notes-prod-task:N \
       --force-new-deployment
     ```
- **Case B — CPU/Memory exhaustion from traffic spike:**
  1. Temporarily scale out desired task count:
     ```bash
     aws ecs update-service \
       --cluster ops-notes-prod-cluster \
       --service ops-notes-prod-service \
       --desired-count 4
     ```
  2. Follow up with a Terraform PR increasing `desired_count` or `task_cpu`/`task_memory` so IaC stays in sync.
- **Case C — Missing/corrupted secret or ECR pull failure:**
  1. Verify `ops-notes-prod/database-url` exists in Secrets Manager and the IAM execution role has `secretsmanager:GetSecretValue`.
  2. Force a new deployment once fixed.

### 4. Verification
- Confirm `runningCount == desiredCount` in ECS and ALB `HealthyHostCount >= 2`.
- Confirm `curl -s "http://${ALB_DNS}/readyz"` returns HTTP `200`.
- Verify both `alb-5xx-high` and `alb-no-healthy-hosts` alarms transition back to `OK`.

---

## Failure 2: Database Failure, Connection Saturation, or Data Loss

**Likely Causes:** RDS Multi-AZ failover, connection pool exhaustion / long-running blocking queries, disk space exhaustion, or accidental data deletion/corruption requiring backup restore.

### 1. Triggering Alerts
- `ops-notes-prod-rds-connections-high` (`DatabaseConnections > 60`)
- `ops-notes-prod-rds-storage-low` (`FreeStorageSpace < 2 GiB`)
- `ops-notes-prod-rds-cpu-high` (`CPUUtilization > 80%`)
- Secondary symptom: `/readyz` returns `503 {"ready": false, "database": "down"}`

### 2. Triage (First 5 Minutes)

1. **Check RDS instance state, Multi-AZ failover events, and storage:**
   ```bash
   aws rds describe-db-instances \
     --db-instance-identifier ops-notes-prod-postgres \
     --query 'DBInstances[0].{Status:DBInstanceStatus,AZ:AvailabilityZone,SecondaryAZ:SecondaryAvailabilityZone,StorageGiB:AllocatedStorage,MultiAZ:MultiAZ}'

   aws rds describe-events \
     --source-identifier ops-notes-prod-postgres \
     --source-type db-instance \
     --duration 60
   ```
2. **Verify ECS tasks can reach RDS and inspect DB error logs:**
   ```bash
   aws logs tail /aws/rds/instance/ops-notes-prod-postgres/postgresql --since 30m
   ```

### 3. Mitigation & Recovery

- **Case A — Transient Multi-AZ Failover (~60–120s):**
  - RDS automatically promotes the standby in the secondary AZ and updates DNS.
  - Monitor `describe-db-instances` until `Status == "available"`, then confirm `/readyz` recovers to `200`. No manual DNS change is needed.
- **Case B — Connection Saturation / Runaway Queries:**
  1. Connect from an approved bastion / ECS Exec session using the secret in Secrets Manager:
     ```bash
     DB_URL=$(aws secretsmanager get-secret-value --secret-id ops-notes-prod/database-url --query SecretString --output text)
     psql "$DB_URL" -c "SELECT pid, state, wait_event_type, now() - query_start AS duration, left(query, 80) FROM pg_stat_activity WHERE state <> 'idle' ORDER BY duration DESC;"
     ```
  2. Terminate stuck queries (`SELECT pg_terminate_backend(<pid>);`) or restart ECS tasks cleanly to reset client connections.
- **Case C — Storage Full (`rds-storage-low`):**
  1. Check `MaxAllocatedStorage` (`100 GiB` by default). If autoscaling cooldown or quota blocked expansion, modify storage immediately:
     ```bash
     aws rds modify-db-instance \
       --db-instance-identifier ops-notes-prod-postgres \
       --allocated-storage 50 \
       --apply-immediately
     ```
- **Case D — Data Corruption or Accidental Deletion (Point-in-Time / Backup Restore):**
  1. Stop writes by scaling ECS `desired-count` to `0` if corruption is ongoing.
  2. Restore to a new RDS instance using Point-in-Time Recovery (up to the last second before the incident within the 14-day retention window):
     ```bash
     aws rds restore-db-instance-to-point-in-time \
       --source-db-instance-identifier ops-notes-prod-postgres \
       --target-db-instance-identifier ops-notes-prod-postgres-restored \
       --restore-time "2026-12-10T14:30:00Z" \
       --db-subnet-group-name ops-notes-prod-db-subnets \
       --vpc-security-group-ids "<RDS_SG_ID>"
     ```
     *(Alternatively, restore a recovery point from the AWS Backup vault `ops-notes-prod-backup-vault`.)*
  3. Validate the restored data in `ops-notes-prod-postgres-restored`.
  4. Either update `ops-notes-prod/database-url` in Secrets Manager to point to the restored endpoint and force a new ECS deployment, or rename instances during a maintenance window and run `terraform apply` to reconcile state.

### 4. Verification
- Confirm `GET /readyz` returns `200 {"ready": true, "database": "up"}`.
- Verify a read/write check (`GET /api/v1/notes` and a test `POST /api/v1/notes` in non-prod or synthetic check).
- Confirm all RDS CloudWatch alarms return to `OK`.

---

## Quarterly Backup Restore Verification Drill

To ensure backups are recoverable before an incident occurs, operations should run this drill quarterly:
1. Pick the latest recovery point in `ops-notes-prod-backup-vault` or latest automated RDS snapshot.
2. Restore into a temporary non-production instance `ops-notes-drill-restore`.
3. Run `SELECT count(*), max(created_at) FROM notes;` and verify row integrity.
4. Record the Recovery Time Objective (RTO) achieved and delete `ops-notes-drill-restore` afterward.
