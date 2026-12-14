output "service_url" {
  description = "Public URL of the Cloud Run service."
  value       = google_cloud_run_v2_service.api.uri
}

output "stage_service_url" {
  description = "Public URL of the stage Cloud Run service when enable_stage is true."
  value       = try(google_cloud_run_v2_service.stage[0].uri, null)
}

output "runtime_service_account_email" {
  description = "Email of the Cloud Run runtime service account."
  value       = google_service_account.runtime.email
}

output "deployer_service_account_email" {
  description = "Email of the Cloud Build deployer service account."
  value       = google_service_account.deployer.email
}

output "tdx_secret_ids" {
  description = "Resource names of the Secret Manager secret containers for TDX credentials."
  value       = { for key, secret in google_secret_manager_secret.tdx : key => secret.name }
}

output "artifact_registry_repository" {
  description = "Full Artifact Registry repository resource name."
  value       = google_artifact_registry_repository.docker.id
}

output "cloudbuild_trigger_id" {
  description = "Cloud Build release trigger ID when manage_cloudbuild_trigger is true."
  value       = try(google_cloudbuild_trigger.release[0].trigger_id, null)
}

output "stage_cloudbuild_trigger_id" {
  description = "Cloud Build stage trigger ID when manage_cloudbuild_trigger and enable_stage are true."
  value       = try(google_cloudbuild_trigger.stage[0].trigger_id, null)
}
