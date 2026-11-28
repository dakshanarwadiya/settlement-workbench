variables {
  target_dir = "/local-preview/terraform-plan-test"
}

run "isolated_loopback_targets" {
  command = plan

  assert {
    condition     = toset(keys(local_file.target)) == toset(["staging", "production"])
    error_message = "Both deployment environments must be provisioned."
  }
  assert {
    condition = alltrue([
      for name, port in { staging = 8764, production = 8765 } :
      jsondecode(local_file.target[name].content) == {
        schema = 1, environment = name, bind = "127.0.0.1", port = port
      } && endswith(output.targets[name].path, "/${name}/target.json")
    ])
    error_message = "The default target files must match the local runtime contract."
  }
}

run "custom_ports" {
  command = plan
  variables {
    ports = { staging = 1024, production = 65535 }
  }
  assert {
    condition     = output.targets.staging.url == "http://127.0.0.1:1024" && output.targets.production.url == "http://127.0.0.1:65535"
    error_message = "The reported URLs must use the selected ports."
  }
}

run "reject_relative_target" {
  command = plan
  variables {
    target_dir = "../release-targets"
  }
  expect_failures = [var.target_dir]
}

run "reject_overlapping_ports" {
  command = plan
  variables {
    ports = { staging = 8764, production = 8764 }
  }
  expect_failures = [var.ports]
}

run "reject_invalid_ports" {
  command = plan
  variables {
    ports = { staging = 1023, production = 65536 }
  }
  expect_failures = [var.ports]
}

run "reject_fractional_ports" {
  command = plan
  variables {
    ports = { staging = 8764.5, production = 8765 }
  }
  expect_failures = [var.ports]
}
