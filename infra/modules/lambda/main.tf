variable "project_name" {
  type = string
}

variable "gpu_instance_id" {
  type = string
}

variable "jobs_table_name" {
  type = string
}

variable "jobs_table_arn" {
  type = string
}

variable "idle_minutes" {
  type = number
}

variable "schedule_expression" {
  type = string
}

data "aws_caller_identity" "current" {}

# ─── Package the Lambda source ─────────────────────────────────────────────

data "archive_file" "idle_shutdown" {
  type        = "zip"
  source_file = "${path.module}/../../../backend/lambda_idle_shutdown/handler.py"
  output_path = "${path.module}/build/idle_shutdown.zip"
}

# ─── IAM ────────────────────────────────────────────────────────────────────

data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "idle_shutdown" {
  name               = "${var.project_name}-idle-shutdown-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

data "aws_iam_policy_document" "idle_shutdown_permissions" {
  statement {
    sid       = "EC2Lifecycle"
    actions   = ["ec2:StopInstances"]
    resources = ["arn:aws:ec2:*:${data.aws_caller_identity.current.account_id}:instance/${var.gpu_instance_id}"]
  }

  statement {
    sid       = "EC2Describe"
    actions   = ["ec2:DescribeInstances"]
    resources = ["*"]
  }

  statement {
    sid       = "DynamoDBRead"
    actions   = ["dynamodb:Scan"]
    resources = [var.jobs_table_arn]
  }

  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["arn:aws:logs:*:${data.aws_caller_identity.current.account_id}:*"]
  }
}

resource "aws_iam_role_policy" "idle_shutdown" {
  name   = "${var.project_name}-idle-shutdown-policy"
  role   = aws_iam_role.idle_shutdown.id
  policy = data.aws_iam_policy_document.idle_shutdown_permissions.json
}

# ─── Lambda Function ────────────────────────────────────────────────────────

resource "aws_lambda_function" "idle_shutdown" {
  function_name    = "${var.project_name}-idle-shutdown"
  role              = aws_iam_role.idle_shutdown.arn
  handler           = "handler.handler"
  runtime           = "python3.12"
  timeout           = 30
  filename          = data.archive_file.idle_shutdown.output_path
  source_code_hash  = data.archive_file.idle_shutdown.output_base64sha256

  environment {
    variables = {
      GPU_INSTANCE_ID = var.gpu_instance_id
      JOBS_TABLE      = var.jobs_table_name
      IDLE_MINUTES    = tostring(var.idle_minutes)
    }
  }

  tags = { Name = "${var.project_name}-idle-shutdown" }
}

# ─── EventBridge Schedule ───────────────────────────────────────────────────

resource "aws_cloudwatch_event_rule" "idle_check" {
  name                = "${var.project_name}-idle-check"
  description         = "Periodically checks if the GPU instance should be stopped"
  schedule_expression = var.schedule_expression
}

resource "aws_cloudwatch_event_target" "idle_check" {
  rule      = aws_cloudwatch_event_rule.idle_check.name
  target_id = "${var.project_name}-idle-shutdown-lambda"
  arn       = aws_lambda_function.idle_shutdown.arn
}

resource "aws_lambda_permission" "allow_eventbridge" {
  statement_id  = "AllowExecutionFromEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.idle_shutdown.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.idle_check.arn
}

output "lambda_function_name" {
  value = aws_lambda_function.idle_shutdown.function_name
}
