output "control_api_public_ip" {
  description = "Public IP of the always-on control API instance"
  value       = module.compute.control_public_ip
}

output "control_api_url" {
  description = "Base URL for the control API"
  value       = "http://${module.compute.control_public_ip}:8000"
}

output "gpu_instance_id" {
  description = "Instance ID of the GPU worker (stopped by default — starts on demand)"
  value       = module.compute.gpu_instance_id
}

output "s3_bucket_name" {
  value = module.storage.bucket_name
}

output "jobs_table_name" {
  value = module.storage.jobs_table_name
}

output "frontend_bucket_name" {
  value = module.frontend.bucket_name
}

output "frontend_cloudfront_domain" {
  description = "CloudFront URL to access the web app"
  value       = module.frontend.cloudfront_domain
}

output "frontend_cloudfront_distribution_id" {
  description = "Used for cache invalidation after deploys"
  value       = module.frontend.distribution_id
}
