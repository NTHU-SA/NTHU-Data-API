# 基礎設施與部署指南（GCP / Cloud Run / Terraform）

本目錄集中管理 `NTHU-Data-API` 的 GCP 基礎設施、Secret Manager 設定與 Cloud Build／Cloud Run 部署清單。

## 檔案與職責分工

| 檔案 | 職責 |
| --- | --- |
| [`cloudbuild.yaml`](cloudbuild.yaml) | 正式版本 tag（`vX.Y.Z`）觸發的 CI/CD：驗證程式、測試、檢查 OpenAPI/MCP 合約、建置推送映像、渲染並套用 `cloudrun.yaml` |
| [`cloudrun.yaml`](cloudrun.yaml) | 宣告式 Cloud Run（Knative `serving.knative.dev/v1`）服務範本，定義執行環境變數、健康檢查（`GET /`）、資源規格與 Secret Manager 掛載 |
| [`render_cloudrun.py`](render_cloudrun.py) | 在部署前替換映像、標籤與執行身分，並在 `_TDX_ENABLED=false` 時自動移除未啟用的 Secret 參照 |
| [`terraform/`](terraform/) | IaC 佈建 GCP API、Artifact Registry、最小權限 Service Account、Secret Manager Secret 容器與 IAM、Cloud Run 初始殼層及選用的 Cloud Build Trigger |

### Terraform 與 Cloud Build 的邊界（避免狀態漂移）

- **Terraform 管理基礎設施底座**：啟用 API、Artifact Registry、Service Account、Secret Manager Secret 容器與 `secretAccessor` 權限、Cloud Run 初始殼層（含 `lifecycle.ignore_changes` 忽略 `template`、`labels`、`traffic` 等），確保 Terraform 與日常部署互不覆寫。
- **Secret 值永遠不進 Git 與 Terraform State**：`secrets.tf` 只建立空的 Secret 容器與存取權限；實際的 `TDX_CLIENT_ID` 與 `TDX_CLIENT_SECRET` 版本必須透過 `gcloud` 從本機標準輸入上傳。
- **Cloud Build 管理應用程式版本**：每次推送 `vX.Y.Z` tag 時，由 `infra/cloudbuild.yaml` 呼叫 `infra/render_cloudrun.py` 產生最終清單並執行 `gcloud run services replace`。

---

## 1. 初始化與套用 Terraform

先複製範例變數檔並視需要調整：

```sh
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars
terraform init
```

### 若 `nthusa-data-api` 專案已有既有資源

若專案內已先透過 Console 建立 Artifact Registry 或 Cloud Run 服務，請在 `terraform apply` 前先匯入既有資源（否則會遇到資源已存在錯誤）：

```sh
terraform import google_artifact_registry_repository.docker projects/nthusa-data-api/locations/asia-east1/repositories/cloud-run-source-deploy
terraform import google_cloud_run_v2_service.api projects/nthusa-data-api/locations/asia-east1/services/nthu-data-api
```

檢視變更計畫並套用：

```sh
terraform plan
terraform apply
```

執行完成後可取得執行期與部署用 Service Account：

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

## 3. 設定 Cloud Build Trigger 與啟用 TDX

在 GCP Console → Cloud Build → Triggers 更新既有的版本發布 Trigger（或於確認 GitHub App 連線後在 Terraform 設定 `manage_cloudbuild_trigger = true`）：

- **Build configuration path**：改為 `infra/cloudbuild.yaml`
- **Substitutions**：
  - `_RUNTIME_SA`：`nthu-data-api-runtime@nthusa-data-api.iam.gserviceaccount.com`
  - `_TDX_ENABLED`：在 Secret 版本建立完成後設為 `"true"`；未設定 Secret 前保持預設 `"false"` 仍可正常部署，僅 `/transport/*` 與對應 MCP 工具回傳 `503`／停用錯誤。

若手動變更 Trigger 執行的 Service Account，請同步確認該部署帳號具備 `terraform/iam.tf` 與 `terraform/cloud_run.tf` 中的最小權限（Artifact Registry Writer、Logs Writer、專用 Cloud Run 部署角色及 Runtime SA 的 Service Account User）。

---

## 4. 本機預覽渲染後的 Cloud Run YAML

於 repo 根目錄執行 dry-run 驗證渲染結果（不會部署到 GCP）：

```sh
# 停用 TDX 模式（自動省略 TDX Secret 掛載）
uv run --locked python infra/render_cloudrun.py \
  --output /tmp/cloudrun-disabled.yaml \
  --service-name nthu-data-api \
  --image asia-east1-docker.pkg.dev/nthusa-data-api/cloud-run-source-deploy/nthu-data-api/nthu-data-api:latest \
  --commit-sha 0123456789abcdef \
  --build-id local-test \
  --trigger-id manual \
  --release-tag v3.2.0 \
  --runtime-sa nthu-data-api-runtime@nthusa-data-api.iam.gserviceaccount.com \
  --tdx-enabled false

# 啟用 TDX 模式（掛載 tdx-client-id 與 tdx-client-secret）
uv run --locked python infra/render_cloudrun.py \
  --output /tmp/cloudrun-enabled.yaml \
  --service-name nthu-data-api \
  --image asia-east1-docker.pkg.dev/nthusa-data-api/cloud-run-source-deploy/nthu-data-api/nthu-data-api:latest \
  --commit-sha 0123456789abcdef \
  --build-id local-test \
  --trigger-id manual \
  --release-tag v3.2.0 \
  --runtime-sa nthu-data-api-runtime@nthusa-data-api.iam.gserviceaccount.com \
  --tdx-enabled true
```
