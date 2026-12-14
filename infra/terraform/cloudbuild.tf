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
      tag          = var.release_tag_regex
      invert_regex = false
    }
  }

  substitutions = {
    _AR_HOSTNAME              = "${var.region}-docker.pkg.dev"
    _AR_REPOSITORY            = var.artifact_registry_repository
    _AR_PROJECT_ID            = var.project_id
    _AR_IMAGE_REPO            = lower(var.github_repo)
    _PLATFORM                 = "managed"
    _SERVICE_NAME             = var.service_name
    _DEPLOY_REGION            = var.region
    _ENVIRONMENT              = "prod"
    _LOG_LEVEL                = var.log_level
    _RUNTIME_SA               = google_service_account.runtime.email
    _TDX_ENABLED              = tostring(var.tdx_enabled)
    _TDX_CLIENT_ID_SECRET     = var.tdx_client_id_secret_id
    _TDX_CLIENT_SECRET_SECRET = var.tdx_client_secret_secret_id
  }

  depends_on = [
    google_project_service.api,
    google_service_account_iam_member.deployer_acts_as_runtime,
    google_cloud_run_v2_service_iam_member.deployer,
  ]
}

resource "google_cloudbuild_trigger" "stage" {
  count = var.manage_cloudbuild_trigger && var.enable_stage ? 1 : 0

  name            = "deploy-${var.stage_service_name}"
  location        = var.cloudbuild_trigger_location
  description     = "Validate, build, and deploy ${var.stage_service_name} on pushes to ${var.stage_branch}"
  service_account = google_service_account.deployer.id
  filename        = "infra/cloudbuild.stage.yaml"

  github {
    owner = var.github_owner
    name  = var.github_repo

    push {
      branch       = "^${replace(var.stage_branch, ".", "\\.")}$"
      invert_regex = false
    }
  }

  substitutions = {
    _AR_HOSTNAME              = "${var.region}-docker.pkg.dev"
    _AR_REPOSITORY            = var.artifact_registry_repository
    _AR_PROJECT_ID            = var.project_id
    _AR_IMAGE_REPO            = lower(var.github_repo)
    _PLATFORM                 = "managed"
    _SERVICE_NAME             = var.stage_service_name
    _DEPLOY_REGION            = var.region
    _ENVIRONMENT              = "stage"
    _EXPECTED_BRANCH          = var.stage_branch
    _LOG_LEVEL                = var.stage_log_level
    _RUNTIME_SA               = google_service_account.runtime.email
    _TDX_ENABLED              = tostring(var.stage_tdx_enabled)
    _TDX_CLIENT_ID_SECRET     = var.tdx_client_id_secret_id
    _TDX_CLIENT_SECRET_SECRET = var.tdx_client_secret_secret_id
  }

  depends_on = [
    google_project_service.api,
    google_service_account_iam_member.deployer_acts_as_runtime,
    google_cloud_run_v2_service_iam_member.stage_deployer,
  ]
}
