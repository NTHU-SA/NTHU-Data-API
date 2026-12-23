# NTHU Data API 網站

以 Vite 和 TypeScript 建置的繁體中文單頁網站，依照 [NTHUSA DESIGN.md](https://github.com/NTHU-SA/design.md/blob/main/DESIGN.md) 製作。開發與部署皆不需要在本機啟動 Python API。

## 本機開發

使用 Node.js 22.12+ 與 npm，在儲存庫根目錄執行以下指令。

```sh
cd web
npm ci
npm run dev
```

## 建置與預覽

在 `web/` 下執行以下指令。

```sh
npm run build
npm run preview
```

建置會先用 TypeScript 檢查型別，再將靜態檔案輸出至 `dist/`。資源採用相對路徑，可部署於網站根目錄或子目錄。若主機有 Content Security Policy，請在 `connect-src` 允許 `https://api.nthusa.tw`。

## 試用 MCP

選擇總圖討論室、主校區校車或課程問題，按「試用 MCP」。瀏覽器會在首次試用時載入官方 MCP SDK，透過 Streamable HTTP 連線至 `https://api.nthusa.tw/mcp`。每次點擊都會重新呼叫對應的唯讀工具。顯示時間是瀏覽器收到結果的台灣時間，資料更新頻率由各來源決定。

`src/replies.ts` 驗證工具回傳的結構化資料，再以固定模板組成回覆。網站不呼叫語言模型，不需要 API 金鑰。切換問題會中止上次的回覆，查詢失敗時可重試。執行 `npm test` 可離線測試回覆邏輯。

## 更新內容

- `src/demo.ts` 定義六組查詢。初始畫面顯示 `src/samples.json` 的公開回應節錄，點選「執行請求」才會從瀏覽器向正式站送出 GET 請求。更換查詢時一併更新範例，並檢查手機版網址換行。
- `src/mcp.ts` 提供遠端 MCP 的用戶端設定。更新時請對照 [API guide](../docs/api-guide.md#discovery-and-mcp)，並檢查各頁籤的複製結果。
- 寬度 768px 以下採單欄布局，使用學生會[小標誌](https://github.com/NTHU-SA/static/tree/main/public/brand/logos)與全寬下拉選單。較寬的畫面使用[橫式標誌](https://github.com/NTHU-SA/static/tree/main/public/brand/banners)和頁籤。兩種標誌皆依系統明暗模式切換。
