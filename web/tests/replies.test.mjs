import assert from 'node:assert/strict'
import test from 'node:test'
import { tools } from '../src/replies.ts'

const room = (zone, available) => ({ zone, type: '討論室', available })

test('counts main library rooms and excludes other locations', () => {
  const reply = tools.library.reply({
    spaces: [room('2F-討論室', 2), room('3F-討論室', 1), room('科管院3F-討論室', 7)],
  })
  assert.match(reply, /3 間討論室/)
  assert.match(reply, /2F 有 2 間、3F 有 1 間/)
})

test('missing availability differs from zero availability', () => {
  assert.match(tools.library.reply({ spaces: [] }), /查不到/)
  assert.match(tools.library.reply({ spaces: [room('2F-討論室', 0)] }), /額滿/)
})

test('chooses earliest arrival instead of earliest departure and includes service notes', () => {
  const bus = { line: 'main_green', dep_stop: '校門', description: '' }
  const reply = tools.bus.reply({ buses: [
    { ...bus, arrive_time: '10:25' },
    { ...bus, arrive_time: '10:22', description: '週五停駛' },
  ] })
  assert.match(reply, /綠線.*10:22/)
  assert.match(reply, /週五停駛/)
  assert.match(tools.bus.reply({ buses: [] }), /查不到/)
})

test('uses published semester and excludes cancelled courses', () => {
  const course = {
    id: '11520CS 101', chinese_title: '資料結構', semester_code: '11520',
    lecturers: [{ name_zh: '陳老師' }], is_cancelled: false,
  }
  const cancelled = { ...course, id: '11520CS 102', is_cancelled: true }
  const reply = tools.course.reply({ courses: [cancelled, course] })
  assert.match(reply, /學期代碼 11520/)
  assert.match(reply, /資料結構.*101.*陳老師/)
  assert.doesNotMatch(reply, /102/)
  assert.match(tools.course.reply({ courses: [cancelled] }), /查不到/)
})

test('rejects invalid data instead of inventing availability', () => {
  for (const tool of Object.values(tools)) assert.throws(() => tool.reply({}))
  assert.throws(() => tools.library.reply({ spaces: [room('2F-討論室', -1)] }))
})
