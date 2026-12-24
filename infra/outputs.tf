output "url" {
  value = "https://${azurerm_container_app.main.ingress[0].fqdn}"
}

output "storage_account" {
  value = azurerm_storage_account.main.name
}
