# 基礎設施與部署指南（GCP / Cloud Run / Terraform）

本目錄集中管理 `NTHU-Data-API` 的 GCP 基礎設施、Secret Manager 設定與 Cloud Build／Cloud Run 部署清單。

## 檔案與職責分工

| 檔案 | 職責 |
| --- | --- |
| [`cloudbuild.yaml`](cloudbuild.yaml) | 正式版本 tag（`vX.Y.Z`）觸發的 Production CI/CD：驗證 release tag、測試、檢查 OpenAPI/MCP 合約、建置推送映像、渲染並套用 `cloudrun.yaml` 至 `nthu-data-api` |
| [`cloudbuild.stage.yaml`](cloudbuild.stage.yaml) | 追蹤 `main` 分支的 Stage CI/CD：確認分支為 `main`、執行測試與合約檢查、建置推送 `:$COMMIT_SHA` 映像、渲染並套用 `cloudrun.yaml` 至 `nthu-data-api-stage` |
| [`cloudrun.yaml`](cloudrun.yaml) | 宣告式 Cloud Run（Knative `serving.knative.dev/v1`）服務範本，定義執行環境變數、健康檢查（`GET /`）、資源規格與 Secret Manager 掛載 |
| [`render_cloudrun.py`](render_cloudrun.py) | 在部署前替換映像、環境、記錄層級、標籤與執行身分，並在 `_TDX_ENABLED=false` 時自動移除未啟用的 Secret 參照 |
| [`terraform/`](terraform/) | IaC 佈建 GCP API、Artifact Registry、最小權限 Service Account、Secret Manager Secret 容器與 IAM、Prod／Stage Cloud Run 初始殼層及兩個 Cloud Build Trigger |

### Terraform 與 Cloud Build 的邊界（避免狀態漂移）

- **Terraform 管理基礎設施底座**：啟用 API、Artifact Registry、Service Account、Secret Manager Secret 容器與 `secretAccessor` 權限、Prod（`nthu-data-api`）與 Stage（`nthu-data-api-stage`）Cloud Run 初始殼層（含 `lifecycle.ignore_changes` 忽略 `template`、`labels`、`traffic` 等），以及 Production `vX.Y.Z` Tag Trigger 與 Stage `main` 分支 Trigger。
- **Secret 值永遠不進 Git 與 Terraform State**：`secrets.tf` 只建立空的 Secret 容器與存取權限；實際的 `TDX_CLIENT_ID` 與 `TDX_CLIENT_SECRET` 版本必須透過 `gcloud` 從本機標準輸入上傳。
- **Cloud Build 管理應用程式版本**：
  - 推送 `vX.Y.Z` tag 時，由 `infra/cloudbuild.yaml` 驗證版本並部署至 Production 服務 `nthu-data-api`（預設 `LOG_LEVEL=error`）。
  - 合併或推送到 `main` 分支時，由 `infra/cloudbuild.stage.yaml` 執行完整測試與合約檢查並部署至 Stage 服務 `nthu-data-api-stage`（預設 `LOG_LEVEL=info`）。
  - 兩條管線皆使用小寫 `_AR_IMAGE_REPO`（預設 `nthu-data-api`）組成 Artifact Registry 映像路徑，並以 `$TRIGGER_NAME` 作為 `gcb-trigger-id` 標籤的後備值。

---

## 1. 初始化與套用 Terraform

先複製範例變數檔並視需要調整：

```sh
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars
terraform init
```

### 若 `nthusa-data-api` 專案已有既有資源

`manage_cloudbuild_trigger` 預設為 `true`（須先在 GCP Console → Cloud Build → Repositories 連線 `NTHU-SA/NTHU-Data-API`）。若專案內已先透過 Console 建立 Artifact Registry、Cloud Run 服務或既有的 Release Trigger，請在 `terraform apply` 前先匯入既有資源（或暫時於 `terraform.tfvars` 設 `manage_cloudbuild_trigger = false`）：

```sh
terraform import google_artifact_registry_repository.docker projects/nthusa-data-api/locations/asia-east1/repositories/cloud-run-source-deploy
terraform import google_cloud_run_v2_service.api projects/nthusa-data-api/locations/asia-east1/services/nthu-data-api
terraform import 'google_cloudbuild_trigger.release[0]' projects/nthusa-data-api/locations/global/triggers/<EXISTING_RELEASE_TRIGGER_ID>
```

若要改由 Terraform 全權管理舊有 Console Trigger，也可在 `terraform apply` 前先刪除舊 Trigger，讓 Terraform 一併建立 `deploy-nthu-data-api`（`vX.Y.Z` tag）與 `deploy-nthu-data-api-stage`（`main` branch）。

檢視變更計畫並套用：

```sh
terraform plan
terraform apply
```

執行完成後可取得 Prod／Stage 服務網址、Service Account 與 Trigger ID：

```sh
terraform output
```

---

## 2. 上傳 TDX Secret Manager 憑證

**嚴禁將真實密鑰寫入 `.tfvars`、YAML 或指令歷史。** 使用 `read -s`
從終端安全讀取後，透過標準輸入寫入 Secret 版本：

```sh
read -r -s TDX_CLIENT_ID
printf '\n'
printf '%s' "$TDX_CLIENT_ID" | gcloud secrets versions add tdx-client-id \
  --project=nthusa-data-api \
  --data-file=-
unset TDX_CLIENT_ID

read -r -s TDX_CLIENT_SECRET
printf '\n'
printf '%s' "$TDX_CLIENT_SECRET" | gcloud secrets versions add tdx-client-secret \
  --project=nthusa-data-api \
  --data-file=-
unset TDX_CLIENT_SECRET
```

確認兩個 Secret 都已有 `ENABLED` 狀態的版本：

```sh
gcloud secrets versions list tdx-client-id --project=nthusa-data-api --filter="state:ENABLED"
gcloud secrets versions list tdx-client-secret --project=nthusa-data-api --filter="state:ENABLED"
```

---

## 3. Cloud Build Trigger 與啟用 TDX

Terraform 預設會管理兩個 Trigger（可用 `enable_stage = false` 或 `manage_cloudbuild_trigger = false` 調整）：

- **Production Trigger（`deploy-nthu-data-api`）**：
  - 事件：Push new tag，符合 `var.release_tag_regex`（預設 `^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$`）
  - 設定檔：`infra/cloudbuild.yaml`
  - TDX 開關：`var.tdx_enabled`（在 Secret 版本建立後設為 `true`）
- **Stage Trigger（`deploy-nthu-data-api-stage`）**：
  - 事件：Push to branch，符合 `^main$`（可由 `var.stage_branch` 調整）
  - 設定檔：`infra/cloudbuild.stage.yaml`
  - TDX 開關：`var.stage_tdx_enabled`（共用相同 TDX Secret 容器，可獨立切換）

未設定 TDX Secret 前保持預設 `tdx_enabled = false`／`stage_tdx_enabled = false` 仍可正常部署，僅 `/transport/*` 與對應 MCP 工具回傳 `503`／停用錯誤。

若手動變更 Trigger 執行的 Service Account，請同步確認該部署帳號具備 `terraform/iam.tf` 與 `terraform/cloud_run.tf` 中的最小權限（Artifact Registry Writer、Logs Writer、專用 Cloud Run 部署角色及 Runtime SA 的 Service Account User）。

---

## 4. 本機預覽渲染後的 Cloud Run YAML

`render_cloudrun.py` 會限制輸出路徑必須位於工作目錄內；於 repo 根目錄執行 dry-run（輸出到已 git-ignore 的 `temp/`，不會部署到 GCP）：

```sh
# Production + 停用 TDX 模式（自動省略 TDX Secret 掛載）
uv run --locked python infra/render_cloudrun.py \
  --output temp/cloudrun-prod-disabled.yaml \
  --service-name nthu-data-api \
  --environment prod \
  --image asia-east1-docker.pkg.dev/nthusa-data-api/cloud-run-source-deploy/nthu-data-api/nthu-data-api:latest \
  --commit-sha 0123456789abcdef \
  --build-id local-test \
  --trigger-name deploy-nthu-data-api \
  --release-tag v3.3.0 \
  --log-level error \
  --runtime-sa nthu-data-api-runtime@nthusa-data-api.iam.gserviceaccount.com \
  --tdx-enabled false

# Stage + 啟用 TDX 模式（掛載 tdx-client-id 與 tdx-client-secret）
uv run --locked python infra/render_cloudrun.py \
  --output temp/cloudrun-stage-enabled.yaml \
  --service-name nthu-data-api-stage \
  --environment stage \
  --image asia-east1-docker.pkg.dev/nthusa-data-api/cloud-run-source-deploy/nthu-data-api/nthu-data-api-stage:0123456789abcdef \
  --commit-sha 0123456789abcdef \
  --build-id local-test \
  --trigger-name deploy-nthu-data-api-stage \
  --release-tag stage-0123456 \
  --log-level info \
  --runtime-sa nthu-data-api-runtime@nthusa-data-api.iam.gserviceaccount.com \
  --tdx-enabled true
```
