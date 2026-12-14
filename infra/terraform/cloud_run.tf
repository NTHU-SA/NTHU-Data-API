# Bootstrap Cloud Run service shell. Application revisions, environment variables, probes, and
# Secret Manager mounts are managed declaratively by infra/cloudrun.yaml via infra/cloudbuild.yaml.
resource "google_cloud_run_v2_service" "api" {
  name                = var.service_name
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = var.deletion_protection

  template {
    service_account = google_service_account.runtime.email

    containers {
      image = var.bootstrap_image

      ports {
        name           = "http1"
        container_port = 5000
      }
    }
  }

  lifecycle {
    ignore_changes = [
      annotations,
      client,
      client_version,
      labels,
      scaling,
      template,
      traffic,
    ]
  }

  depends_on = [google_project_service.api]
}

resource "google_cloud_run_v2_service_iam_member" "public_invoker" {
  count = var.allow_unauthenticated ? 1 : 0

  project  = google_cloud_run_v2_service.api.project
  location = google_cloud_run_v2_service.api.location
  name     = google_cloud_run_v2_service.api.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_cloud_run_v2_service_iam_member" "deployer" {
  project  = google_cloud_run_v2_service.api.project
  location = google_cloud_run_v2_service.api.location
  name     = google_cloud_run_v2_service.api.name
  role     = google_project_iam_custom_role.cloud_run_deployer.id
  member   = google_service_account.deployer.member
}

resource "google_cloud_run_v2_service" "stage" {
  count = var.enable_stage ? 1 : 0

  name                = var.stage_service_name
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = var.stage_deletion_protection

  template {
    service_account = google_service_account.runtime.email

    containers {
      image = var.bootstrap_image

      ports {
        name           = "http1"
        container_port = 5000
      }
    }
  }

  lifecycle {
    ignore_changes = [
      annotations,
      client,
      client_version,
      labels,
      scaling,
      template,
      traffic,
    ]
  }

  depends_on = [google_project_service.api]
}

resource "google_cloud_run_v2_service_iam_member" "stage_public_invoker" {
  count = var.enable_stage && var.stage_allow_unauthenticated ? 1 : 0

  project  = google_cloud_run_v2_service.stage[0].project
  location = google_cloud_run_v2_service.stage[0].location
  name     = google_cloud_run_v2_service.stage[0].name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_cloud_run_v2_service_iam_member" "stage_deployer" {
  count = var.enable_stage ? 1 : 0

  project  = google_cloud_run_v2_service.stage[0].project
  location = google_cloud_run_v2_service.stage[0].location
  name     = google_cloud_run_v2_service.stage[0].name
  role     = google_project_iam_custom_role.cloud_run_deployer.id
  member   = google_service_account.deployer.member
}
