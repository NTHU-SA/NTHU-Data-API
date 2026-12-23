import type { tools } from './replies'

const run = document.querySelector<HTMLButtonElement>('#try-mcp')!
const copyQuestion = document.querySelector<HTMLButtonElement>('#copy-question')!
const reply = document.querySelector<HTMLElement>('#reply')!
const answer = document.querySelector<HTMLElement>('#answer')!
const source = document.querySelector<HTMLElement>('#source')!
const copyAnswer = document.querySelector<HTMLButtonElement>('[data-copy="answer"]')!
const clock = new Intl.DateTimeFormat('zh-TW', {
  timeZone: 'Asia/Taipei', timeStyle: 'medium', hour12: false,
})
let active: AbortController | undefined

function selectedQuestion() {
  return document.querySelector<HTMLInputElement>('[name="question"]:checked')!.value as keyof typeof tools
}

function reset() {
  active?.abort()
  active = undefined
  run.disabled = false
  reply.hidden = true
  copyAnswer.hidden = true
  answer.removeAttribute('aria-busy')
  source.textContent = ''
  copyQuestion.dataset.copy = selectedQuestion()
}

document.querySelector('.prompts')!.addEventListener('change', reset)
reset()

function typeReply(text: string, signal: AbortSignal) {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    answer.textContent = text
    return Promise.resolve()
  }
  const characters = Array.from(text)
  const duration = Math.min(2400, characters.length * 30)
  const start = performance.now()
  return new Promise<void>(resolve => {
    function frame(now: number) {
      if (signal.aborted) return resolve()
      const progress = Math.min(1, Math.max(0, now - start) / duration)
      answer.textContent = characters.slice(0, Math.ceil(progress * characters.length)).join('')
      if (progress === 1) resolve()
      else requestAnimationFrame(frame)
    }
    requestAnimationFrame(frame)
  })
}

run.addEventListener('click', async () => {
  reset()
  const question = selectedQuestion()
  const request = new AbortController()
  active = request
  const signal = AbortSignal.any([request.signal, AbortSignal.timeout(15000)])
  run.disabled = true
  reply.hidden = false
  answer.textContent = '正在透過 MCP 查詢校園資料…'
  if (reply.getBoundingClientRect().bottom + 180 > window.innerHeight) {
    run.scrollIntoView({ block: 'center' })
  }
  try {
    // Load the SDK only when the visitor tries MCP.
    const { query } = await import('./query')
    signal.throwIfAborted()
    const result = await query(question, signal)
    signal.throwIfAborted()
    source.textContent = `${result.tool} · 台灣時間 ${clock.format(new Date())} 查詢`
    answer.setAttribute('aria-busy', 'true')
    await typeReply(result.text, request.signal)
    if (request.signal.aborted) return
    answer.removeAttribute('aria-busy')
    copyAnswer.hidden = false
  } catch {
    if (request.signal.aborted) return
    const reason = signal.aborted ? '查詢逾時' : '目前無法取得校園資料'
    answer.textContent = `${reason}，請稍後再按「試用 MCP」重試。`
  } finally {
    if (!request.signal.aborted) {
      active = undefined
      run.disabled = false
    }
  }
})
