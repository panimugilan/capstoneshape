variable "project_name" {
  description = "Short identifier used to prefix all cloud resources."
  type        = string
  default     = "ops-notes"
}

variable "environment" {
  description = "Deployment environment name (e.g., prod, staging)."
  type        = string
  default     = "prod"
}

variable "aws_region" {
  description = "AWS region for deployment."
  type        = string
  default     = "us-east-1"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC."
  type        = string
  default     = "10.20.0.0/16"
}

variable "container_image" {
  description = "Full container image URI (defaults to the provisioned ECR repository :latest)."
  type        = string
  default     = ""
}

variable "app_port" {
  description = "Port exposed by the application container."
  type        = number
  default     = 8080
}

variable "desired_count" {
  description = "Number of ECS Fargate tasks to run across availability zones."
  type        = number
  default     = 2
}

variable "task_cpu" {
  description = "Fargate CPU units (256 = 0.25 vCPU, 512 = 0.5 vCPU)."
  type        = number
  default     = 256
}

variable "task_memory" {
  description = "Fargate memory in MiB."
  type        = number
  default     = 512
}

variable "db_instance_class" {
  description = "RDS PostgreSQL instance class."
  type        = string
  default     = "db.t4g.micro"
}

variable "db_allocated_storage" {
  description = "Initial RDS storage in GiB."
  type        = number
  default     = 20
}

variable "db_max_allocated_storage" {
  description = "Maximum autoscaled RDS storage in GiB."
  type        = number
  default     = 100
}

variable "db_multi_az" {
  description = "Enable Multi-AZ standby for automatic RDS failover."
  type        = bool
  default     = true
}

variable "db_backup_retention_days" {
  description = "Number of days to retain automated RDS snapshots and PITR logs."
  type        = number
  default     = 14
}

variable "enable_deletion_protection" {
  description = "Protect ALB and RDS from accidental deletion."
  type        = bool
  default     = true
}

variable "acm_certificate_arn" {
  description = "Optional ACM certificate ARN for HTTPS on the ALB. Leave empty for HTTP-only sandbox demos."
  type        = string
  default     = ""
}

variable "alert_email" {
  description = "Operations distribution email subscribed to CloudWatch alert notifications."
  type        = string
}
