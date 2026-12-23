import { Client, StreamableHTTPClientTransport } from '@modelcontextprotocol/client'
import { url } from './mcp'
import { tools } from './replies'

export async function query(question: keyof typeof tools, signal: AbortSignal) {
  const tool = tools[question]
  const client = new Client({ name: 'nthu-data-api-web', version: '1.0.0' })
  const transport = new StreamableHTTPClientTransport(new URL(url), {
    requestInit: { cache: 'no-store', credentials: 'omit' },
  })
  try {
    await client.connect(transport, { signal })
    const result = await client.callTool({ name: tool.name, arguments: tool.args }, { signal })
    if (result.isError) throw new Error('MCP tool failed')
    return { tool: tool.name, text: tool.reply(result.structuredContent) }
  } finally {
    await client.close()
  }
}
