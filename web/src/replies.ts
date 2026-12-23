import { z } from 'zod'

const library = z.object({
  spaces: z.array(z.object({
    zone: z.string(),
    type: z.string(),
    available: z.number().int().nonnegative(),
  })),
})

function libraryReply(data: unknown) {
  // The same tool also returns rooms in 科管院 and branch libraries.
  const rooms = library.parse(data).spaces.filter(space =>
    space.type === '討論室' && /^\d+F-討論室$/.test(space.zone))
  if (!rooms.length) return '目前查不到總圖討論室的資料，請稍後再查一次。'

  const free = rooms.filter(room => room.available > 0)
  if (!free.length) return '目前總圖各樓層的討論室都已額滿。你可以過一會兒再查詢，看看有沒有人釋出空間。'

  const total = free.reduce((sum, room) => sum + room.available, 0)
  const floors = free.map(room => room.zone.split('-')[0] + ' 有 ' + room.available + ' 間')
  return `有，總圖目前還有 ${total} 間討論室可用。\n${floors.join('、')}。\n空間狀態隨時會變動，出發前可以再確認一次。`
}

const schedule = z.object({
  buses: z.array(z.object({
    arrive_time: z.string().regex(/^(?:[01]\d|2[0-3]):[0-5]\d$/),
    dep_stop: z.string(),
    line: z.string(),
    description: z.string(),
  })),
})

function busReply(data: unknown) {
  // The service filters by arrival but orders by departure.
  const { buses } = schedule.parse(data)
  const [next] = buses.sort((a, b) => a.arrive_time.localeCompare(b.arrive_time))
  if (!next) return '今天的時刻表裡，已經查不到接下來會經過台積館的主校區校車。'

  const line = next.line === 'main_red' ? '紅線' : next.line === 'main_green' ? '綠線' : '主校區'
  const note = next.description ? '班次備註：' + next.description + '。' : ''
  return `依照今天的時刻表，下一班${line}校車從${next.dep_stop}發車，預計 ${next.arrive_time} 到台積館。\n${note}實際到站時間可能受路況影響。`
}

const catalog = z.object({
  courses: z.array(z.object({
    id: z.string(),
    chinese_title: z.string(),
    semester_code: z.string(),
    lecturers: z.array(z.object({ name_zh: z.string().nullish(), name_en: z.string().nullish() })),
    is_cancelled: z.boolean(),
  })),
})

function courseReply(data: unknown) {
  const courses = catalog.parse(data).courses.filter(course => !course.is_cancelled)
  if (!courses.length) return '最新公布的課表裡，查不到課名含「資料結構」且未停開的課程。'

  const list = courses.slice(0, 5).map(course => {
    const teachers = course.lecturers.map(t => t.name_zh || t.name_en).filter(Boolean)
    return `• ${course.chinese_title}（${course.id.trim()}）${teachers.join('、')}`
  })
  const summary = courses.length > 5 ? '先列出 5 門課' : `找到 ${list.length} 門課`
  return `我查了最新公布的課表（學期代碼 ${courses[0].semester_code}），${summary}。\n${list.join('\n')}`
}

export const tools = {
  library: { name: 'get_library_info', args: { info_type: 'space' }, reply: libraryReply },
  bus: {
    name: 'get_bus_schedule',
    args: { route: 'main', stop: '台積館', day: 'current', details: false, limit: 100 },
    reply: busReply,
  },
  course: { name: 'search_courses', args: { keyword: '資料結構', limit: 100 }, reply: courseReply },
}
