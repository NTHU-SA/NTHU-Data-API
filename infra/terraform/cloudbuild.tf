resource "google_cloudbuild_trigger" "release" {
  count = var.manage_cloudbuild_trigger ? 1 : 0

  name            = "deploy-${var.service_name}"
  location        = var.cloudbuild_trigger_location
  description     = "Validate, build, and deploy ${var.service_name} on stable vX.Y.Z tags"
  service_account = google_service_account.deployer.id
  filename        = "infra/cloudbuild.yaml"

  github {
    owner = var.github_owner
    name  = var.github_repo

    push {
      tag          = "^v(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)$"
      invert_regex = false
    }
  }

  substitutions = {
    _AR_HOSTNAME              = "${var.region}-docker.pkg.dev"
    _AR_REPOSITORY            = var.artifact_registry_repository
    _AR_PROJECT_ID            = var.project_id
    _PLATFORM                 = "managed"
    _SERVICE_NAME             = var.service_name
    _DEPLOY_REGION            = var.region
    _RUNTIME_SA               = google_service_account.runtime.email
    _TDX_ENABLED              = tostring(var.tdx_enabled)
    _TDX_CLIENT_ID_SECRET     = var.tdx_client_id_secret_id
    _TDX_CLIENT_SECRET_SECRET = var.tdx_client_secret_secret_id
  }

  depends_on = [
    google_project_service.api,
    google_service_account_iam_member.deployer_acts_as_runtime,
  ]
}
