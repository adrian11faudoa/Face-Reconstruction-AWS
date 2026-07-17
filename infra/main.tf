terraform {
  required_version = ">= 1.5.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.4"
    }
  }
}

provider "aws" {
  region = var.aws_region
}

# ─── Network ──────────────────────────────────────────────────────────────

module "network" {
  source = "./modules/network"

  project_name = var.project_name
  vpc_cidr     = var.vpc_cidr
}

# ─── Storage (S3 + DynamoDB) ──────────────────────────────────────────────

module "storage" {
  source = "./modules/storage"

  project_name = var.project_name
}

# ─── Compute (Control EC2 + GPU EC2) ──────────────────────────────────────

module "compute" {
  source = "./modules/compute"

  project_name        = var.project_name
  vpc_id              = module.network.vpc_id
  public_subnet_id    = module.network.public_subnet_id
  ssh_key_name        = var.ssh_key_name
  my_ip_cidr          = var.my_ip_cidr
  gpu_instance_type   = var.gpu_instance_type
  control_instance_type = var.control_instance_type
  s3_bucket_name      = module.storage.bucket_name
  jobs_table_name     = module.storage.jobs_table_name
  api_key             = var.api_key
  hf_token            = var.hf_token
}

# ─── Lambda (idle shutdown) ───────────────────────────────────────────────

module "lambda" {
  source = "./modules/lambda"

  project_name      = var.project_name
  gpu_instance_id   = module.compute.gpu_instance_id
  jobs_table_name   = module.storage.jobs_table_name
  jobs_table_arn    = module.storage.jobs_table_arn
  idle_minutes      = var.idle_minutes
  schedule_expression = var.shutdown_check_schedule
}

# ─── Frontend (S3 + CloudFront) ──────────────────────────────────────────

module "frontend" {
  source = "./modules/frontend"

  project_name = var.project_name
}
