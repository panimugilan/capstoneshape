output "alb_dns_name" {
  description = "Public DNS name of the Application Load Balancer."
  value       = aws_lb.main.dns_name
}

output "ecr_repository_url" {
  description = "ECR repository URL for pushing application container images."
  value       = aws_ecr_repository.app.repository_url
}

output "ecs_cluster_name" {
  description = "ECS cluster name."
  value       = aws_ecs_cluster.main.name
}

output "ecs_service_name" {
  description = "ECS Fargate service name."
  value       = aws_ecs_service.app.name
}

output "rds_endpoint" {
  description = "Private RDS PostgreSQL endpoint."
  value       = aws_db_instance.main.endpoint
}

output "rds_identifier" {
  description = "RDS instance identifier for backups and runbook commands."
  value       = aws_db_instance.main.identifier
}

output "sns_alerts_topic_arn" {
  description = "SNS topic ARN receiving CloudWatch operational alarms."
  value       = aws_sns_topic.alerts.arn
}

output "cloudwatch_dashboard_name" {
  description = "CloudWatch operational dashboard name."
  value       = aws_cloudwatch_dashboard.ops.dashboard_name
}

output "backup_vault_name" {
  description = "AWS Backup vault name storing daily RDS recovery points."
  value       = aws_backup_vault.main.name
}
