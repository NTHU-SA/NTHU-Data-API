resource "google_service_account" "runtime" {
  account_id   = var.runtime_service_account_id
  display_name = "NTHU Data API Cloud Run Runtime"
  description  = "Runtime identity for ${var.service_name} with secret access limited to TDX credentials."

  depends_on = [google_project_service.api]
}

resource "google_service_account" "deployer" {
  account_id   = var.deployer_service_account_id
  display_name = "NTHU Data API Cloud Build Deployer"
  description  = "CI/CD deployment identity for ${var.service_name}."

  depends_on = [google_project_service.api]
}

resource "google_artifact_registry_repository_iam_member" "deployer_writer" {
  project    = google_artifact_registry_repository.docker.project
  location   = google_artifact_registry_repository.docker.location
  repository = google_artifact_registry_repository.docker.name
  role       = "roles/artifactregistry.writer"
  member     = google_service_account.deployer.member
}

resource "google_project_iam_member" "deployer_log_writer" {
  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = google_service_account.deployer.member
}

resource "google_project_iam_custom_role" "cloud_run_deployer" {
  project     = var.project_id
  role_id     = "nthuDataApiCloudRunDeployer"
  title       = "NTHU Data API Cloud Run Deployer"
  description = "Deploy revisions for the NTHU Data API Cloud Run service."

  permissions = [
    "run.operations.get",
    "run.services.create",
    "run.services.get",
    "run.services.update",
  ]
}

resource "google_service_account_iam_member" "deployer_acts_as_runtime" {
  service_account_id = google_service_account.runtime.name
  role               = "roles/iam.serviceAccountUser"
  member             = google_service_account.deployer.member
}
