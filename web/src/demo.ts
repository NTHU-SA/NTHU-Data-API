import { BookOpen, Bus, GraduationCap, MapPin, Megaphone, Utensils } from 'lucide'
import samples from './samples.json'

export const examples = [
  {
    label: '校園公車', icon: Bus,
    path: '/buses/schedule?stop=台積館&day=weekday&limit=3',
    description: '查詢平日行經台積館的前三班校車。time 是發車時間，arrive_time 是預計到站時間。',
    sample: samples.schedule,
  },
  {
    label: '課程查詢', icon: GraduationCap,
    path: '/courses?chinese_title=資料結構',
    description: '依中文課名查詢「資料結構」課程，取得課號、學分、授課教師與上課時間。',
    sample: samples.courses,
  },
  {
    label: '校園餐飲', icon: Utensils,
    path: '/dining?building_name=小吃部',
    description: '查詢小吃部的店家與每週營業時段。假日或臨時店休請以店家公告為準。',
    sample: samples.dining,
  },
  {
    label: '圖書館', icon: BookOpen,
    path: '/libraries/spaces',
    description: '查詢圖書館各樓層的空間使用情況。count 代表該區目前可用的空間數量。',
    sample: samples.spaces,
  },
  {
    label: '校園地點', icon: MapPin,
    path: '/locations?name=台積館',
    description: '搜尋台積館與名稱相近的校園地點，取得經緯度以標示在地圖上。',
    sample: samples.locations,
  },
  {
    label: '校園公告', icon: Megaphone,
    path: '/announcements?title=選課',
    description: '搜尋標題包含「選課」的校園公告，依發布單位列出文章標題、日期與原文連結。',
    sample: samples.announcements,
  },
]

const url = document.querySelector<HTMLElement>('#url')!
const run = document.querySelector<HTMLButtonElement>('#run')!
const status = document.querySelector<HTMLElement>('#status')!
const output = document.querySelector<HTMLElement>('#json')!
const copy = document.querySelector<HTMLButtonElement>('[data-copy="json"]')!
let pending: AbortController | undefined

// Insert response values as text only, including any markup from upstream feeds.
function showJSON(data: unknown) {
  const json = JSON.stringify(data, null, 2)
  const tokens = json.split(/("(?:[^"\\]|\\.)*":?|true|false|null|-?\d+(?:\.\d+)?(?:e[+-]?\d+)?)/gi)
  const fragment = document.createDocumentFragment()
  tokens.forEach((token, index) => {
    if (index % 2 === 0) {
      fragment.append(token)
    } else {
      const span = document.createElement('span')
      span.className = token.endsWith(':') ? 'key' : token.startsWith('"') ? 'string' : 'literal'
      span.textContent = token
      fragment.append(span)
    }
  })
  output.replaceChildren(fragment)
  output.scrollTo(0, 0)
  copy.hidden = false
}

export function selectExample(example: typeof examples[number]) {
  pending?.abort()
  pending = undefined
  run.disabled = false
  url.replaceChildren('https://api.nthusa.tw', document.createElement('wbr'), example.path)
  document.querySelector('#description')!.textContent = example.description
  status.className = ''
  status.textContent = '範例回應（節錄）'
  showJSON(example.sample)
}

run.addEventListener('click', async () => {
  const request = new AbortController()
  pending = request
  run.disabled = true
  status.className = ''
  status.textContent = '查詢中…'
  copy.hidden = true
  output.textContent = ''
  const start = performance.now()
  try {
    const response = await fetch(url.textContent!, {
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(15000)]),
    })
    const data = await response.json()
    if (request.signal.aborted) return
    const ms = Math.round(performance.now() - start)
    status.className = response.ok ? 'success' : 'error'
    status.textContent = `${response.status} ${response.ok ? 'OK' : '請求失敗'} · ${ms} ms`
    showJSON(data)
    if (Array.isArray(data) && !data.length) status.textContent += ' · 查無資料'
  } catch (error) {
    if (request.signal.aborted) return
    status.className = 'error'
    status.textContent = error instanceof DOMException && error.name === 'TimeoutError'
      ? '請求逾時' : '無法取得回應'
    output.textContent = '請檢查網路連線，稍後再按「執行請求」重試。'
  } finally {
    if (!request.signal.aborted) {
      run.disabled = false
      pending = undefined
    }
  }
})
