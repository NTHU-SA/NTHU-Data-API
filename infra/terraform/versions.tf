terraform {
  required_version = ">= 1.6.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }

  # Optional remote state (create the bucket first, then uncomment and run terraform init -migrate-state):
  # backend "gcs" {
  #   bucket = "nthusa-data-api-tfstate"
  #   prefix = "nthu-data-api/infra"
  # }
}
