terraform {
  required_version = ">= 1.6.0, < 2.0.0"

  backend "local" {}

  required_providers {
    local = {
      source  = "hashicorp/local"
      version = "2.9.1"
    }
  }
}

variable "target_dir" {
  type        = string
  nullable    = false
  description = "Absolute path to the local directory that will contain staging and production."

  validation {
    condition = (
      var.target_dir == trimspace(var.target_dir) &&
      can(regex("^([A-Za-z]:/|/)[^/]", replace(var.target_dir, "\\", "/"))) &&
      !contains(split("/", replace(var.target_dir, "\\", "/")), "..") &&
      !contains(split("/", replace(var.target_dir, "\\", "/")), ".")
    )
    error_message = "Choose an absolute local directory below the filesystem root, without . or .. path segments."
  }
}

variable "ports" {
  type        = object({ staging = number, production = number })
  default     = { staging = 8764, production = 8765 }
  nullable    = false
  description = "Distinct loopback ports for the two local environments."

  validation {
    condition = (
      alltrue([for port in values(var.ports) : try(port >= 1024 && port <= 65535 && port == floor(port), false)]) &&
      var.ports.staging != var.ports.production
    )
    error_message = "Use two different integer ports from 1024 through 65535."
  }
}

locals {
  target_dir = replace(abspath(var.target_dir), "\\", "/")
}

resource "local_file" "target" {
  for_each = var.ports

  filename = "${local.target_dir}/${each.key}/target.json"
  content = "${jsonencode({
    schema      = 1
    environment = each.key
    bind        = "127.0.0.1"
    port        = each.value
  })}\n"
  file_permission      = "0644"
  directory_permission = "0755"
}

output "targets" {
  description = "Configuration path and loopback URL of each provisioned environment."
  value = {
    for name, target in local_file.target : name => {
      path = target.filename
      url  = "http://127.0.0.1:${var.ports[name]}"
    }
  }
}
