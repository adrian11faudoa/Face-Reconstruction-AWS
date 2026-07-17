variable "aws_region" {
  description = "AWS region to deploy into"
  type        = string
  default     = "us-east-1"
}

variable "project_name" {
  description = "Short name used as a prefix for all resources"
  type        = string
  default     = "frs"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.42.0.0/16"
}

variable "ssh_key_name" {
  description = "Name of an existing EC2 key pair for SSH access"
  type        = string
}

variable "my_ip_cidr" {
  description = "Your IP in CIDR form (e.g. 203.0.113.5/32) — restricts SSH and direct control-API access"
  type        = string
}

variable "gpu_instance_type" {
  description = "EC2 instance type for the GPU worker (g4dn.xlarge is the cheapest with enough VRAM)"
  type        = string
  default     = "g4dn.xlarge"
}

variable "control_instance_type" {
  description = "EC2 instance type for the always-on lightweight control API"
  type        = string
  default     = "t3.micro"
}

variable "api_key" {
  description = "Shared-secret API key for the single-user control API"
  type        = string
  sensitive   = true
}

variable "hf_token" {
  description = "HuggingFace access token (needed to download Stable Diffusion inpainting weights)"
  type        = string
  sensitive   = true
  default     = ""
}

variable "idle_minutes" {
  description = "Minutes of inactivity before the GPU instance is automatically stopped"
  type        = number
  default     = 15
}

variable "shutdown_check_schedule" {
  description = "EventBridge schedule expression for the idle-shutdown Lambda"
  type        = string
  default     = "rate(5 minutes)"
}
