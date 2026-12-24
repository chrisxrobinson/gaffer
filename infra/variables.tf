variable "subscription_id" {
  type = string
}

variable "password_hash" {
  description = "GAFFER_PASSWORD_HASH from .env"
  type        = string
  sensitive   = true
}

variable "anthropic_api_key" {
  description = "ANTHROPIC_API_KEY from .env"
  type        = string
  sensitive   = true
}

variable "image" {
  type = string
}

variable "location" {
  type    = string
  default = "northeurope"
}

variable "cpu" {
  description = "Processors, with 2 GiB of memory for each"
  type        = number
  default     = 2
}

variable "daily_usd" {
  description = "The most Claude may cost in a day, for everyone together"
  type        = number
  default     = 2
}

variable "monthly_budget" {
  description = "In the currency of the subscription. Azure emails you at half of it"
  type        = number
  default     = 10
}
