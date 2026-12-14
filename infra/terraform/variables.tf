variable "project_id" {
  type        = string
  description = "GCP project ID hosting NTHU Data API resources."
  default     = "nthusa-data-api"
}

variable "region" {
  type        = string
  description = "GCP region for Artifact Registry and Cloud Run."
  default     = "asia-east1"
}

variable "service_name" {
  type        = string
  description = "Cloud Run service name."
  default     = "nthu-data-api"
}

variable "artifact_registry_repository" {
  type        = string
  description = "Artifact Registry Docker repository ID."
  default     = "cloud-run-source-deploy"
}

variable "runtime_service_account_id" {
  type        = string
  description = "Service account ID used by the Cloud Run runtime."
  default     = "nthu-data-api-runtime"
}

variable "deployer_service_account_id" {
  type        = string
  description = "Service account ID used by Cloud Build deployments."
  default     = "nthu-data-api-deployer"
}

variable "tdx_enabled" {
  type        = bool
  description = "Whether the Cloud Build trigger enables TDX off-campus transport."
  default     = false
}

variable "tdx_client_id_secret_id" {
  type        = string
  description = "Secret Manager secret ID storing TDX_CLIENT_ID."
  default     = "tdx-client-id"
}

variable "tdx_client_secret_secret_id" {
  type        = string
  description = "Secret Manager secret ID storing TDX_CLIENT_SECRET."
  default     = "tdx-client-secret"
}

variable "bootstrap_image" {
  type        = string
  description = "Initial placeholder image used only when Terraform creates Cloud Run from scratch."
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "allow_unauthenticated" {
  type        = bool
  description = "Whether to grant roles/run.invoker to allUsers for the public API."
  default     = true
}

variable "deletion_protection" {
  type        = bool
  description = "Whether Terraform enables Cloud Run deletion protection."
  default     = true
}

variable "manage_cloudbuild_trigger" {
  type        = bool
  description = "Set true once the GitHub Cloud Build app connection exists in the GCP project."
  default     = false
}

variable "cloudbuild_trigger_location" {
  type        = string
  description = "Cloud Build trigger location."
  default     = "global"
}

variable "github_owner" {
  type        = string
  description = "GitHub repository owner for the Cloud Build trigger."
  default     = "NTHU-SA"
}

variable "github_repo" {
  type        = string
  description = "GitHub repository name for the Cloud Build trigger."
  default     = "NTHU-Data-API"
}
