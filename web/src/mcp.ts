export const url = 'https://api.nthusa.tw/mcp'

export const clients = [
  {
    label: 'Claude Code',
    instructions: '在專案目錄開啟終端機，執行以下指令加入遠端 MCP 伺服器。',
    config: 'claude mcp add --transport http nthu-data ' + url,
    verify: '開啟 Claude Code，輸入 /mcp 確認 nthu-data 已連線。',
  },
  {
    label: 'Cursor',
    instructions: '在專案的 .cursor/mcp.json 加入以下設定。若已有其他伺服器，只需將 nthu-data 加到 mcpServers 內。',
    config: JSON.stringify({ mcpServers: { 'nthu-data': { url } } }, null, 2),
    verify: '前往 Cursor Settings 的 MCP 工具清單，確認 nthu-data 已啟用。',
  },
  {
    label: 'VS Code',
    instructions: '在專案的 .vscode/mcp.json 加入以下設定。若已有其他伺服器，只需將 nthu-data 加到 servers 內。',
    config: JSON.stringify({ servers: { 'nthu-data': { type: 'http', url } } }, null, 2),
    verify: '在命令選擇區執行 MCP: List Servers，選擇 nthu-data 並啟動伺服器。',
  },
  {
    label: 'Codex',
    instructions: '在已安裝 Codex CLI 的終端機執行以下指令。',
    config: 'codex mcp add nthu-data --url ' + url,
    verify: '執行 codex mcp list 確認清單中有 nthu-data，再開啟新的 Codex 對話。',
  },
  {
    label: '其他用戶端',
    instructions: '在支援 Streamable HTTP 的用戶端新增遠端 MCP 伺服器，名稱填入 nthu-data，網址填入下方連結。',
    config: url,
    verify: '儲存並啟用連線，在工具清單中確認可以使用 search_courses 等工具。',
  },
]

export function selectClient(client: typeof clients[number]) {
  document.querySelector('#instructions')!.textContent = client.instructions
  document.querySelector('#config')!.textContent = client.config
  document.querySelector('#verify')!.textContent = client.verify
}
