terraform {
  required_version = ">= 1.9"
  # The state holds the password hash and the API key, so make keeps it in ~/.config/gaffer.
  backend "local" {}
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
  }
}

provider "azurerm" {
  features {}
  subscription_id                 = var.subscription_id
  resource_provider_registrations = "none"
  storage_use_azuread             = true
}

data "azurerm_client_config" "me" {}

resource "random_string" "suffix" {
  length  = 6
  upper   = false
  special = false
}

resource "azurerm_resource_group" "main" {
  name     = "gaffer"
  location = var.location
}

# Private, and only reachable with an identity. There are no account keys to leak.
resource "azurerm_storage_account" "main" {
  name                            = "gaffer${random_string.suffix.result}"
  resource_group_name             = azurerm_resource_group.main.name
  location                        = azurerm_resource_group.main.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  shared_access_key_enabled       = false
  allow_nested_items_to_be_public = false

  blob_properties {
    delete_retention_policy {
      days = 14
    }
  }
}

resource "azurerm_storage_container" "data" {
  name               = "data"
  storage_account_id = azurerm_storage_account.main.id
}

resource "azurerm_user_assigned_identity" "app" {
  name                = "gaffer"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
}

resource "azurerm_role_assignment" "app_writes" {
  scope                = azurerm_storage_container.data.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.app.principal_id
}

# You, for make backup and make restore
resource "azurerm_role_assignment" "me_writes" {
  scope                = azurerm_storage_container.data.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = data.azurerm_client_config.me.object_id
}

# Without a log workspace, which would cost extra, make logs still shows recent output.
resource "azurerm_container_app_environment" "main" {
  name                = "gaffer"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location

  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }

  lifecycle {
    ignore_changes = [infrastructure_resource_group_name]
  }
}

resource "azurerm_container_app" "main" {
  name                         = "gaffer"
  resource_group_name          = azurerm_resource_group.main.name
  container_app_environment_id = azurerm_container_app_environment.main.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  depends_on                   = [azurerm_role_assignment.app_writes]

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.app.id]
  }

  secret {
    name  = "password-hash"
    value = var.password_hash
  }

  secret {
    name  = "anthropic-api-key"
    value = var.anthropic_api_key
  }

  ingress {
    external_enabled = true
    target_port      = 8080

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 0
    # Running sessions, the spending limit and the count of wrong passwords are in memory, so there must never be two.
    max_replicas = 1

    container {
      name   = "gaffer"
      image  = var.image
      cpu    = var.cpu
      memory = "${var.cpu * 2}Gi"

      env {
        name        = "GAFFER_PASSWORD_HASH"
        secret_name = "password-hash"
      }
      env {
        name        = "ANTHROPIC_API_KEY"
        secret_name = "anthropic-api-key"
      }
      env {
        name  = "GAFFER_STORAGE_URL"
        value = "${azurerm_storage_account.main.primary_blob_endpoint}${azurerm_storage_container.data.name}"
      }
      env {
        name  = "GAFFER_WORKERS"
        value = var.cpu
      }
      env {
        name  = "GAFFER_DAILY_USD"
        value = var.daily_usd
      }
      env {
        name  = "AZURE_CLIENT_ID"
        value = azurerm_user_assigned_identity.app.client_id
      }
    }
  }
}

# Sends an email. It does not stop anything.
resource "azurerm_consumption_budget_resource_group" "main" {
  name              = "gaffer"
  resource_group_id = azurerm_resource_group.main.id
  amount            = var.monthly_budget
  time_grain        = "Monthly"

  time_period {
    start_date = formatdate("YYYY-MM-01'T'00:00:00Z", plantimestamp())
  }

  dynamic "notification" {
    for_each = { Actual = 50, Forecasted = 100 }
    content {
      operator       = "GreaterThan"
      threshold      = notification.value
      threshold_type = notification.key
      contact_roles  = ["Owner"]
    }
  }

  lifecycle {
    ignore_changes = [time_period]
  }
}
