import '@fontsource-variable/inter'
import '@fontsource-variable/noto-sans-tc'
import './style.css'
import './trial'
import {
  ArrowUpRight, Copy, LoaderCircle, Menu, Play, Sparkles, SquareTerminal, X,
  createElement, createIcons, type IconNode,
} from 'lucide'
import { siFacebook, siGithub, siInstagram, siModelcontextprotocol } from 'simple-icons'
import { examples, selectExample } from './demo'
import { clients, selectClient } from './mcp'

createIcons({
  icons: { ArrowUpRight, Copy, LoaderCircle, Menu, Play, Sparkles, SquareTerminal, X },
  attrs: { 'aria-hidden': 'true' },
})
const brands = { facebook: siFacebook, github: siGithub, instagram: siInstagram, mcp: siModelcontextprotocol }
document.querySelectorAll<HTMLElement>('[data-brand]').forEach(el => {
  const icon = brands[el.dataset.brand as keyof typeof brands]
  el.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true" fill="currentColor"><path d="${icon.path}"/></svg>`
})

function choices<T extends { label: string, icon?: IconNode }>(
  selector: string, items: T[], select: (item: T) => void,
) {
  const container = document.querySelector(selector)!
  const dropdown = document.querySelector<HTMLSelectElement>(selector + '-select')!
  function choose(index: number) {
    dropdown.selectedIndex = index
    buttons.forEach((button, i) => button.setAttribute('aria-pressed', String(i === index)))
    select(items[index])
  }
  const buttons = items.map((item, index) => {
    dropdown.add(new Option(item.label))
    const button = document.createElement('button')
    if (item.icon) button.append(createElement(item.icon, { 'aria-hidden': 'true' }))
    button.append(item.label)
    button.addEventListener('click', () => choose(index))
    container.append(button)
    return button
  })
  dropdown.addEventListener('change', () => choose(dropdown.selectedIndex))
  choose(0)
}
choices('#examples', examples, selectExample)
choices('#clients', clients, selectClient)

const toast = document.querySelector<HTMLElement>('#toast')!
let dismiss: number
document.querySelectorAll<HTMLButtonElement>('[data-copy]').forEach(button => {
  button.addEventListener('click', async () => {
    const source = document.getElementById(button.dataset.copy!)!
    try {
      await navigator.clipboard.writeText(source.textContent!)
      toast.textContent = button.title ? button.title.replace('複製', '已複製') : '已複製提問'
    } catch {
      window.getSelection()?.selectAllChildren(source)
      toast.textContent = '無法存取剪貼簿，請手動複製選取的文字。'
    }
    clearTimeout(dismiss)
    dismiss = window.setTimeout(() => { toast.textContent = '' }, 2400)
  })
})

const toggle = document.querySelector<HTMLButtonElement>('#toggle')!
const nav = document.querySelector('nav')!
function menu(open: boolean) {
  toggle.setAttribute('aria-expanded', String(open))
  nav.classList.toggle('open', open)
}
toggle.addEventListener('click', () => {
  const open = !nav.classList.contains('open')
  menu(open)
  if (open) nav.querySelector('a')?.focus()
})
document.addEventListener('click', event => {
  if (!toggle.contains(event.target as Node)) menu(false)
})
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && nav.classList.contains('open')) {
    menu(false)
    toggle.focus()
  }
})
document.addEventListener('focusin', event => {
  if (!(event.target as Element).closest('header')) menu(false)
})

const links = nav.querySelectorAll<HTMLAnchorElement>('a[href^="#"]')
const sections = document.querySelectorAll('main section')
function updateNav() {
  const atBottom = window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 1
  const current = atBottom ? sections[sections.length - 1]
    : [...sections].reverse().find(section => section.getBoundingClientRect().top <= 120)
  for (const link of links) {
    if (link.hash === '#' + current?.id) link.setAttribute('aria-current', 'location')
    else link.removeAttribute('aria-current')
  }
}
window.addEventListener('scroll', updateNav, { passive: true })
window.addEventListener('resize', updateNav)
updateNav()
