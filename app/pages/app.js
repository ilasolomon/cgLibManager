// The pages of the window. A tool adds its page to PAGES; it only talks to the program through call().
import { about } from './about.js'
import { catalog } from './catalog.js'
import { help } from './help.js'
import { importer } from './importer.js'
import { libraries } from './libraries.js'
import { organizer } from './organizer.js'
import { settings } from './settings.js'
import { setup } from './setup.js'

// a page that belongs to a tool has its name third, and is hidden while the tool is switched off
const PAGES = { catalog: ['Catalog', catalog, 'catalog'], importer: ['Import', importer, 'importer'], organizer: ['Organize', organizer, 'organizer'], libraries: ['Libraries', libraries], settings: ['Settings', settings], help: ['Help', help], about: ['About', about] }
const KEY = 'cglib-manager-key', ME = Math.random().toString(36).slice(2)
export const $ = i => document.getElementById(i)
export const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))
export const KINDS = { any: 'Any folder, shown as it is', models: 'Organized models', hdri: 'Organized HDRIs', textures: 'Organized textures', materials: 'Organized materials' }
export const kinds = k => Object.entries(KINDS).map(([v, t]) => `<option value="${v}"${v == k ? ' selected' : ''}>${t}</option>`).join('')
export let state = null
let page = 'catalog', timer = 0
/** the page that was open before the one that is shown now */
export let before = ''
const usable = k => !PAGES[k][2] || state.settings.tools[PAGES[k][2]]

// this page gets the key for the ticket in its address, and keeps it when it is loaded again
let key = sessionStorage.getItem(KEY) || ''

const SAY = $('say')
/** the message at the bottom. While a window is open it belongs to that window, because nothing outside it can be clicked */
function place() {
  const d = document.querySelector('dialog[open]') || document.body
  if (SAY.parentNode != d) d.append(SAY)
  if (d != document.body) d.addEventListener('close', () => { if (!SAY.hidden) place() }, { once: true })
  if (SAY.showPopover) { if (SAY.matches(':popover-open')) SAY.hidePopover(); SAY.showPopover() }
}
/** more: [name of a button, what it does] */
export function say(text, ok, more) {
  SAY.hidden = !text; SAY.className = ok ? 'ok' : ''; SAY.firstChild.textContent = text || ''
  const b = SAY.children[1]; b.hidden = !more; if (more) { b.textContent = more[0]; b.onclick = more[1] }
  if (text) place()
  clearTimeout(say.t); if (ok) say.t = setTimeout(() => say(''), more ? 12000 : 3500)
}
SAY.lastChild.onclick = e => { e.stopPropagation(); say('') }

/** ask the program; shows what went wrong (kept in call.why) and returns null then */
export async function call(what, q = {}) {
  let r, a; if (what != 'ping') call.why = ''
  try {
    r = await fetch('/api/' + what, { method: 'POST', headers: { 'X-Key': key, 'X-Page': ME, 'Content-Type': 'application/json' }, body: JSON.stringify(q) })
    a = await r.json()
  } catch { if (what != 'ping') say('The program is no longer running. Close this page and start it again.'); return null }
  if (!r.ok) { say(call.why = a.error || 'Something went wrong'); return null }
  if (a.settings) { state = a; document.documentElement.dataset.theme = a.settings.theme; if (state.settings.ready) tabs() }
  return a
}

/** choose a folder or program with the system's own window; where there is none, type its path */
export async function pick(what, title, start) {
  const a = await call('pick', { what, title, start: start || '' })
  return a?.type ? (prompt(title + '\n\nType the full path:', start || '') || '').trim() : a?.path || ''
}

function tabs() {
  $('tabs').innerHTML = Object.entries(PAGES).filter(([k]) => usable(k)).map(([k, [t]]) => `<button data-p="${k}"${k == page ? ' aria-current="page"' : ''}>${t}</button>`).join('')
}
export function show(p) {
  if (p && p != page) before = page
  page = p || page; if (!usable(page)) page = 'libraries'
  clearTimeout(timer); document.body.className = state.settings.ready ? page : ''
   if (!state.settings.ready) { $('tabs').innerHTML = ''; setup($('page')) } else { tabs(); PAGES[page][1]($('page')) }
}
$('tabs').onclick = e => { const p = e.target.dataset.p; if (p) { say(''); show(p) } }

/** while folders are being counted, ask again */
export function follow(then) {
  clearTimeout(timer)
  if (state.libraries.some(l => l.state == 'looking')) timer = setTimeout(async () => { if (await call('state')) then() }, 700)
}

setInterval(() => call('ping'), 10000)
addEventListener('pagehide', () => navigator.sendBeacon('/api/bye', JSON.stringify({ key, page: ME })))
addEventListener('pageshow', e => e.persisted && call('ping'))
const ticket = location.hash.slice(1)
if (ticket) { history.replaceState(null, '', '/'); const a = await call('enter', { ticket }); if (a) sessionStorage.setItem(KEY, key = a.key) }
if (await call('state')) { $('name').textContent = document.title = state.name; show() }
