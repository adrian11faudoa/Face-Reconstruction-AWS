variable "project_name" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "public_subnet_id" {
  type = string
}

variable "ssh_key_name" {
  type = string
}

variable "my_ip_cidr" {
  type = string
}

variable "gpu_instance_type" {
  type = string
}

variable "control_instance_type" {
  type = string
}

variable "s3_bucket_name" {
  type = string
}

variable "jobs_table_name" {
  type = string
}

variable "api_key" {
  type      = string
  sensitive = true
}

variable "hf_token" {
  type      = string
  sensitive = true
  default   = ""
}
