# Secret containers only. Secret versions are populated out-of-band via `gcloud secrets versions add`
# so TDX credentials are never stored in Terraform state or Git.
locals {
  tdx_secret_ids = toset([
    var.tdx_client_id_secret_id,
    var.tdx_client_secret_secret_id,
  ])
}

resource "google_secret_manager_secret" "tdx" {
  for_each = local.tdx_secret_ids

  secret_id = each.value

  replication {
    auto {}
  }

  depends_on = [google_project_service.api]
}

resource "google_secret_manager_secret_iam_member" "runtime_accessor" {
  for_each = local.tdx_secret_ids

  project   = var.project_id
  secret_id = google_secret_manager_secret.tdx[each.key].secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.runtime.member
}
