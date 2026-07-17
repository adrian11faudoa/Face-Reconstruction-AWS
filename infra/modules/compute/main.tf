# ─── AMIs ───────────────────────────────────────────────────────────────────

# Deep Learning AMI (Ubuntu 22.04) with NVIDIA drivers + CUDA preinstalled —
# saves significant setup time vs a bare Ubuntu AMI.
data "aws_ami" "deep_learning" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["Deep Learning Base OSS Nvidia Driver GPU AMI (Ubuntu 22.04)*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"] # Canonical

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd/ubuntu-22.04-amd64-server-*"]
  }
}

# ─── Security Groups ────────────────────────────────────────────────────────

resource "aws_security_group" "control" {
  name        = "${var.project_name}-control-sg"
  description = "Control API — public HTTP, restricted SSH"
  vpc_id      = var.vpc_id

  ingress {
    description = "Control API"
    from_port   = 8000
    to_port     = 8000
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"] # Put behind CloudFront/ALB + WAF for production hardening
  }

  ingress {
    description = "SSH"
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = [var.my_ip_cidr]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "${var.project_name}-control-sg" }
}

resource "aws_security_group" "gpu_worker" {
  name        = "${var.project_name}-gpu-worker-sg"
  description = "GPU worker — only reachable from the control instance + SSH from my IP"
  vpc_id      = var.vpc_id

  ingress {
    description     = "Worker API from control instance only"
    from_port       = 8001
    to_port         = 8001
    protocol        = "tcp"
    security_groups = [aws_security_group.control.id]
  }

  ingress {
    description = "SSH"
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = [var.my_ip_cidr]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "${var.project_name}-gpu-worker-sg" }
}

# ─── IAM ────────────────────────────────────────────────────────────────────

data "aws_caller_identity" "current" {}

# Shared trust policy for EC2
data "aws_iam_policy_document" "ec2_assume_role" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

# --- Control instance role: S3 read/write, DynamoDB read/write, EC2 start/stop/describe ---

resource "aws_iam_role" "control" {
  name               = "${var.project_name}-control-role"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume_role.json
}

data "aws_iam_policy_document" "control_permissions" {
  statement {
    sid       = "S3Access"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket"]
    resources = [
      "arn:aws:s3:::${var.s3_bucket_name}",
      "arn:aws:s3:::${var.s3_bucket_name}/*",
    ]
  }

  statement {
    sid       = "DynamoDBAccess"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem", "dynamodb:Scan", "dynamodb:Query"]
    resources = ["arn:aws:dynamodb:*:${data.aws_caller_identity.current.account_id}:table/${var.jobs_table_name}"]
  }

  statement {
    sid       = "EC2Lifecycle"
    actions   = ["ec2:StartInstances", "ec2:StopInstances"]
    resources = ["arn:aws:ec2:*:${data.aws_caller_identity.current.account_id}:instance/*"]

    condition {
      test     = "StringEquals"
      variable = "ec2:ResourceTag/Project"
      values   = [var.project_name]
    }
  }

  statement {
    sid       = "EC2Describe"
    actions   = ["ec2:DescribeInstances"]
    resources = ["*"] # DescribeInstances does not support resource-level permissions
  }
}

resource "aws_iam_role_policy" "control" {
  name   = "${var.project_name}-control-policy"
  role   = aws_iam_role.control.id
  policy = data.aws_iam_policy_document.control_permissions.json
}

resource "aws_iam_instance_profile" "control" {
  name = "${var.project_name}-control-profile"
  role = aws_iam_role.control.name
}

# --- GPU worker role: S3 read/write, DynamoDB write (job status updates) ---

resource "aws_iam_role" "gpu_worker" {
  name               = "${var.project_name}-gpu-worker-role"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume_role.json
}

data "aws_iam_policy_document" "gpu_worker_permissions" {
  statement {
    sid       = "S3Access"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket"]
    resources = [
      "arn:aws:s3:::${var.s3_bucket_name}",
      "arn:aws:s3:::${var.s3_bucket_name}/*",
    ]
  }

  statement {
    sid       = "DynamoDBAccess"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
    resources = ["arn:aws:dynamodb:*:${data.aws_caller_identity.current.account_id}:table/${var.jobs_table_name}"]
  }
}

resource "aws_iam_role_policy" "gpu_worker" {
  name   = "${var.project_name}-gpu-worker-policy"
  role   = aws_iam_role.gpu_worker.id
  policy = data.aws_iam_policy_document.gpu_worker_permissions.json
}

resource "aws_iam_instance_profile" "gpu_worker" {
  name = "${var.project_name}-gpu-worker-profile"
  role = aws_iam_role.gpu_worker.name
}

# ─── Control Instance (always-on, lightweight) ────────────────────────────

data "aws_region" "current" {}

resource "aws_instance" "control" {
  ami                    = data.aws_ami.ubuntu.id
  instance_type          = var.control_instance_type
  subnet_id              = var.public_subnet_id
  vpc_security_group_ids = [aws_security_group.control.id]
  iam_instance_profile   = aws_iam_instance_profile.control.name
  key_name               = var.ssh_key_name

  user_data = templatefile("${path.module}/templates/control_userdata.sh.tftpl", {
    s3_bucket       = var.s3_bucket_name
    jobs_table      = var.jobs_table_name
    api_key         = var.api_key
    aws_region      = data.aws_region.current.name
    gpu_instance_id = aws_instance.gpu_worker.id
  })

  tags = { Name = "${var.project_name}-control" }
}

# ─── GPU Worker Instance (stopped by default — started on demand) ────────

resource "aws_instance" "gpu_worker" {
  ami                    = data.aws_ami.deep_learning.id
  instance_type          = var.gpu_instance_type
  subnet_id              = var.public_subnet_id
  vpc_security_group_ids = [aws_security_group.gpu_worker.id]
  iam_instance_profile   = aws_iam_instance_profile.gpu_worker.name
  key_name               = var.ssh_key_name

  # 100GB to comfortably hold CUDA, PyTorch, SD weights, InsightFace models, etc.
  root_block_device {
    volume_size = 100
    volume_type = "gp3"
  }

  user_data = templatefile("${path.module}/templates/gpu_worker_userdata.sh.tftpl", {
    s3_bucket  = var.s3_bucket_name
    jobs_table = var.jobs_table_name
    aws_region = data.aws_region.current.name
    hf_token   = var.hf_token
  })

  # Terraform creates the instance in "running" state initially (first boot
  # downloads ~15-20GB of model weights — expect this to take 10-20 minutes
  # the very first time). After that, stop it manually or let the idle
  # Lambda stop it; subsequent starts skip the model download.
  tags = {
    Name    = "${var.project_name}-gpu-worker"
    Project = var.project_name
  }

  lifecycle {
    ignore_changes = [ami] # avoid forced replacement if AWS publishes a newer DLAMI
  }
}

output "control_instance_id" {
  value = aws_instance.control.id
}

output "control_public_ip" {
  value = aws_instance.control.public_ip
}

output "gpu_instance_id" {
  value = aws_instance.gpu_worker.id
}

output "gpu_security_group_id" {
  value = aws_security_group.gpu_worker.id
}
