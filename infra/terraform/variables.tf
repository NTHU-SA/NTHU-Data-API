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

variable "log_level" {
  type        = string
  description = "Application log level for the production Cloud Run service."
  default     = "error"

  validation {
    condition     = contains(["critical", "error", "warning", "info", "debug", "trace"], var.log_level)
    error_message = "log_level must be one of critical, error, warning, info, debug, or trace."
  }
}

variable "release_tag_regex" {
  type        = string
  description = "RE2 regular expression matching release Git tags that trigger production builds."
  default     = "^v(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)$"
}

variable "enable_stage" {
  type        = bool
  description = "Whether to provision the stage Cloud Run service and main-branch Cloud Build trigger."
  default     = true
}

variable "stage_service_name" {
  type        = string
  description = "Cloud Run service name for the stage environment."
  default     = "nthu-data-api-stage"
}

variable "stage_branch" {
  type        = string
  description = "Git branch tracked by the stage Cloud Build trigger."
  default     = "main"

  validation {
    condition     = can(regex("^[A-Za-z0-9._/-]+$", var.stage_branch))
    error_message = "stage_branch must contain only letters, digits, dots, underscores, slashes, or hyphens."
  }
}

variable "stage_tdx_enabled" {
  type        = bool
  description = "Whether the stage Cloud Build trigger enables TDX off-campus transport."
  default     = false
}

variable "stage_log_level" {
  type        = string
  description = "Application log level for the stage Cloud Run service."
  default     = "info"

  validation {
    condition     = contains(["critical", "error", "warning", "info", "debug", "trace"], var.stage_log_level)
    error_message = "stage_log_level must be one of critical, error, warning, info, debug, or trace."
  }
}

variable "stage_allow_unauthenticated" {
  type        = bool
  description = "Whether to grant roles/run.invoker to allUsers for the stage Cloud Run service."
  default     = true
}

variable "stage_deletion_protection" {
  type        = bool
  description = "Whether Terraform enables Cloud Run deletion protection on the stage service."
  default     = false
}

variable "manage_cloudbuild_trigger" {
  type        = bool
  description = "Whether Terraform manages the production tag trigger and stage branch trigger (requires the GitHub Cloud Build app connection in the GCP project)."
  default     = true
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
