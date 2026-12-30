// The cataloger: a wall of pictures, 5 x 5 or as the person likes, filters, and the details of one entry with its tags and note.
import { topic } from './help.js'
import { $, call, esc, say, show, state } from './app.js'
import { move, remove, rename, standing, turn as stand } from './actions.js'

const MOST = 12, NORMAL = 5         // columns or rows; the program checks the same limit
let cols = NORMAL, rows = NORMAL, saving = 0
const size = () => cols * rows
let D = null                       // what the program knows: { version, key, libraries, entries }
let A = [], L = [], G = {}         // entries of the chosen library; those that match; numbers per group
const V = { lib: '', q: '', format: '', textures: '', motion: '', shading: '', res: '', sort: 'group', group: '', open: [], page: 0 }
const SAVED = 'cglib-manager-view'
try { Object.assign(V, JSON.parse(sessionStorage.getItem(SAVED))) } catch { }
const chosen = new Set()           // ids of the entries that are marked for tagging
let last = -1, current = null, poll = 0

const TEXTURES = { textured: 'Textured', partly: 'Partly textured', colours: 'Plain colours only', plain: 'No textures', 'textures only': 'Textures only, no model', unknown: 'Not checked' }
const TYPE = { hdri: 'HDRI', 'texture set': 'Texture set', image: 'Single image', sequence: 'Image sequence', collection: 'Collection', materialx: 'MaterialX', substance: 'Substance', unreal: 'Unreal' }
const SPACE = { lin_rec709: 'Linear Rec.709 (sRGB)', acescg: 'ACEScg', 'aces2065-1': 'ACES2065-1' }
const MOVES = { skeleton: 'skeleton', parts: 'moving parts', shapes: 'shape changes', materials: 'materials', physics: 'simulation', cache: 'baked mesh animation' }
const lib = a => D.libraries.find(l => l.id == a.library), model = a => lib(a).kind == 'models', words = t => t.replace(/_/g, ' ')
const motion = { '': () => true, animated: a => a.tags.includes('animated'), rigged: a => a.tags.includes('rigged') && !motion.animated(a), still: a => !motion.animated(a) }
const complex = a => a.tags.includes('complex_shading')
const plural = (n, one, more) => n.toLocaleString() + ' ' + (n == 1 ? one : more)
const length = m => m < 1e-4 ? 'flat' : m >= 1000 ? (m / 1000).toFixed(2) + ' km' : m >= 1 ? m.toFixed(2) + ' m' : m >= .01 ? (m * 100).toFixed(1) + ' cm' : (m * 1000).toFixed(1) + ' mm'
const address = (a, what) => `/picture/${D.key}/${what}/${a.id.split('/').map(encodeURIComponent).join('/')}?${what == 'turn' ? a.turn : a.v || 0}`
const save = () => sessionStorage.setItem(SAVED, JSON.stringify(V))
const MX = '<div class="mx"><svg viewBox="0 60 316 191" role="img" aria-label="MaterialX" stroke="#cfeef6" stroke-width="6" stroke-linejoin="round"><path stroke="#17181a" stroke-opacity=".55" stroke-width="16" fill="none" d="M10 98 60 70V241L10 213zM60 70 258 185V241L60 127zM60 185 258 70V127L60 241zM258 70 306 98V213L258 241z"/><path fill="#dc5c85" d="M10 98 60 70V241L10 213z"/><path fill="#c4436f" d="M60 70 258 185V241L60 127z"/><path fill="#2b8aa0" d="M60 185 258 70V127L60 241z"/><path fill="#3eb5cd" d="M258 70 306 98V213L258 241z"/></svg></div>'

function count(key, B) { const c = {}; for (const a of B) for (const v of [].concat(a[key])) c[v] = (c[v] || 0) + 1; return Object.entries(c).sort((a, b) => b[1] - a[1]) }

export async function catalog(el) {
  el.innerHTML = `<div class="filters"><select id="lib" aria-label="Library"></select><input id="q" type="search" placeholder="Search by name, group, tag or note  ( / )" aria-label="Search">
  <select id="format" aria-label="Format"></select><select id="textures" aria-label="Textures"></select><select id="motion" aria-label="Animation"></select><select id="shading" aria-label="Materials"></select><select id="res" aria-label="Resolution"></select>
  <select id="sort" aria-label="Sort"><option value="group">Sort: group</option><option value="name">Sort: name</option><option value="polygons">Sort: most polygons</option><option value="size">Sort: largest on disk</option><option value="res">Sort: highest resolution</option></select>
  <button id="refresh" title="Read the library folders again">Refresh</button><span id="n" aria-live="polite"></span></div>
  <nav id="groups" aria-label="Groups"></nav><section class="wall"><div id="grid"></div>
  <div class="mark" id="mark" hidden></div>
  <footer><button id="prev">Previous</button><label>Page <input id="page_" size="3"> of <span id="pages"></span></label><button id="next_">Next</button><small class="hint">Ctrl-click or Shift-click marks several</small>
  <div class="size" role="group" aria-label="Grid size"><button id="fewer" title="Larger pictures (Ctrl + mouse wheel)" aria-label="Larger pictures">+</button><button id="more" title="Smaller pictures (Ctrl + mouse wheel)" aria-label="Smaller pictures">−</button><input id="cols" type="number" min="1" max="${MOST}" aria-label="Columns" title="Columns"><span>×</span><input id="rows" type="number" min="1" max="${MOST}" aria-label="Rows" title="Rows"><button id="normal" title="Back to ${NORMAL} × ${NORMAL}">Reset</button></div></footer></section><datalist id="tags"></datalist>`
  ;[cols, rows] = state.settings.grid || [NORMAL, NORMAL]
  bind(); fit()
  if (!D) $('grid').innerHTML = '<p class="dim" role="status">Opening the catalog…</p>'
  else all()
  await load(); watch()
}

async function load() {
  const d = await call('catalog.list')
  if (!d) return
  D = d
  const ids = new Set(D.entries.map(a => a.id)); for (const i of [...chosen]) if (!ids.has(i)) chosen.delete(i)
  if (current) current = D.entries.find(a => a.id == current.id) || null
  if ($('grid')) all()
}

addEventListener('organized', () => { if ($('grid')) load() })          // something was undone

/** follow the reading of the folders: new entries appear library by library */
async function watch() {
  clearTimeout(poll)
  if (!$('grid')) return
  const s = await call('catalog.state')
  if (!s || !$('grid')) return
  if (s.version != D.version) await load()
  D.busy = s.busy; D.at = s.at; number()
  poll = setTimeout(watch, s.busy ? 700 : 5000)
}

function all() {
  if (!D.libraries.some(l => l.id == V.lib)) V.lib = ''
  $('lib').innerHTML = `<option value="">All libraries</option>` + D.libraries.map(l => `<option value="${esc(l.id)}">${esc(l.name)} (${D.entries.filter(a => a.library == l.id).length})</option>`).join('')
  $('lib').value = V.lib; $('q').value = V.q; $('sort').value = V.sort
  $('tags').innerHTML = count('tags', D.entries).slice(0, 3000).map(([t]) => `<option value="${esc(words(t))}">`).join('')
  menus(); side(); run(true)
}

/** the menus follow the chosen library, and those that say nothing about it are hidden */
function menus() {
  A = V.lib ? D.entries.filter(a => a.library == V.lib) : D.entries
  const fill = (id, first, C, name = k => k) => { $(id).innerHTML = `<option value="">${first}</option>` + C.map(([k, n]) => `<option value="${esc(k)}">${esc(name(k))} (${n})</option>`).join('') }
  const M = A.filter(model), R = A.filter(a => a.resolution_k)
  fill('format', 'All formats', count('formats', A)); fill('textures', 'Any textures', count('textures', M.filter(a => a.textures)), k => TEXTURES[k] || k)
  fill('res', 'Any resolution', count('resolution_k', R).sort((a, b) => b[0] - a[0]), k => k + 'K')
  fill('motion', 'Animated or not', ['animated', 'rigged', 'still'].map(k => [k, M.filter(motion[k]).length]), k => ({ animated: 'Animated', rigged: 'Rigged, not animated', still: 'Not animated' })[k])
  const C = M.filter(complex).length; $('shading').innerHTML = `<option value="">Any materials</option><option value="complex">Complex shading (${C})</option><option value="simple">Without complex shading (${M.length - C})</option>`; $('shading').hidden = !C
  $('textures').hidden = $('motion').hidden = !M.length; $('res').hidden = !R.length
  $('sort').querySelector('[value=polygons]').hidden = !M.length; $('sort').querySelector('[value=res]').hidden = !R.length
  if ($('sort').selectedOptions[0]?.hidden) $('sort').value = V.sort = 'group'
  for (const k of ['format', 'textures', 'motion', 'shading', 'res']) { $(k).value = V[k]; if ($(k).selectedIndex < 0 || $(k).hidden) $(k).value = V[k] = '' }
  G = {}
  for (const a of A) { const s = a.group.split('/'); for (let i = 1; i <= s.length; i++) { const k = s.slice(0, i).join('/'); G[k] = (G[k] || 0) + 1 } }
  if (!G[V.group]) V.group = ''
}

function side() {
  const shown = Object.keys(G).sort((a, b) => a.localeCompare(b)).filter(k => { const s = k.split('/'); return s.every((_, i) => !i || V.open.includes(s.slice(0, i).join('/'))) })
  $('groups').innerHTML = `<button data-g=""${V.group ? '' : ' class="on"'}>Everything<small>${A.length}</small></button>` + shown.map(k => `<button data-g="${esc(k)}" class="l${Math.min(3, k.split('/').length - 1)}${k == V.group ? ' on' : ''}">${esc(words(k.split('/').at(-1)))}<small>${G[k]}</small></button>`).join('')
}

function run(keep) {
  const q = V.q.toLowerCase().split(/[\s_]+/).filter(Boolean), M = motion[V.motion] || motion['']
  L = A.filter(a => M(a) && (!V.motion || model(a)) && (!V.shading || model(a) && complex(a) == (V.shading == 'complex')) && (!V.group || a.group == V.group || a.group.startsWith(V.group + '/')) && (!V.format || a.formats.includes(V.format)) && (!V.textures || model(a) && a.textures == V.textures)
    && (!V.res || a.resolution_k == V.res) && (!q.length || (t => q.every(w => t.includes(w)))((a.group + '/' + a.name + ' ' + a.tags.join(' ') + ' ' + a.note).toLowerCase())))
  const by = { name: (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }), polygons: (a, b) => (b.polygons || 0) - (a.polygons || 0), size: (a, b) => b.size_mb - a.size_mb, res: (a, b) => (b.resolution_k || 0) - (a.resolution_k || 0) }[V.sort]
  if (by) L.sort(by)
  if (!keep) { V.page = 0; last = -1 }
  draw()
}

const blank = a => lib(a).kind == 'any' ? `<div class="no"><div><b>${esc(a.main ? '.' + a.main : a.loose ? 'file' : 'folder')}</b>${a.loose ? '' : plural(a.files, 'file', 'files')}</div></div>` : `<div class="no">${esc(a.warn || 'No picture')}</div>`
const marksOf = a => motion.animated(a) || complex(a) ? `<i>${complex(a) ? '<u title="Complex shading">◈</u>' : ''}${motion.animated(a) ? '<u title="Animated">▶</u>' : ''}</i>` : ''
const picture = a => (a.pic ? `<img alt="" src="${address(a, 'pic')}" data-id="${esc(a.id)}">` : blank(a)) + (a.type == 'materialx' ? MX : '')

function draw() {
  off()
  const m = Math.max(1, Math.ceil(L.length / size())); V.page = Math.min(Math.max(V.page, 0), m - 1)
  $('grid').innerHTML = L.slice(V.page * size(), (V.page + 1) * size()).map((a, i) => `<button class="t${chosen.has(a.id) ? ' marked' : ''}" data-i="${V.page * size() + i}" title="${esc(a.id)}">${picture(a)}${marksOf(a)}<span>${esc(a.name)}</span></button>`).join('')
    || `<p class="none">${D.entries.length ? 'Nothing matches. Clear the search or pick another group.' : D.busy ? 'Reading your folders for the first time…' : D.libraries.length ? 'The chosen libraries are empty.' : 'No library is ticked yet. <button id="tolibs">Go to Libraries</button>'}</p>`
  if ($('tolibs')) $('tolibs').onclick = () => show('libraries')
  $('page_').value = V.page + 1; $('pages').textContent = m; $('prev').disabled = !V.page; $('next_').disabled = V.page >= m - 1
  number(); marks(); save(); fit()
}
/** the grid as large as it was chosen; names go when a tile is too low for them */
function fit() {
  const g = $('grid'); if (!g) return
  g.style.setProperty('--cols', cols); g.style.setProperty('--rows', rows)
  g.classList.toggle('tiny', g.clientHeight / rows < 80 && innerWidth > 760); g.classList.toggle('narrow', g.clientWidth / cols < 110)
  $('cols').value = cols; $('rows').value = rows; $('normal').disabled = cols == NORMAL && rows == NORMAL
  $('fewer').disabled = cols == 1 && rows == 1; $('more').disabled = cols == MOST && rows == MOST
}
function resize(c, r) {
  const limit = (n, old) => Math.min(MOST, Math.max(1, Math.round(n) || old)), first = V.page * size()
  c = limit(c, cols); r = limit(r, rows)
  if (c != cols || r != rows) {
    cols = c; rows = r; V.page = Math.floor(first / size())         // the first picture stays on the page
    clearTimeout(saving); saving = setTimeout(() => call('settings', { change: { grid: [cols, rows] } }), 500)
    draw()
  }
  fit()
}
addEventListener('resize', fit)
function number() { if ($('n')) { $('n').textContent = plural(L.length, 'entry', 'entries') + (D.busy ? ', reading ' + D.busy + '…' : ''); $('refresh').disabled = !!D.busy } }

/** what can be done with the marked entries */
function marks() {
  const n = chosen.size, el = $('mark'); el.hidden = !n
  if (!n) { el.innerHTML = ''; return }
  if (!el.firstChild) {
    el.innerHTML = `<b></b><button data-m="all"></button><input list="tags" id="mt" placeholder="Tag" aria-label="Tag for the marked entries"><button data-m="add">Add tag</button><button data-m="remove">Remove tag</button>${state.settings.tools.organizer ? '<button data-m="move">Move…</button><button data-m="turn">Turn…</button><button data-m="bin">Remove…</button>' : ''}<button data-m="none" class="far">Unmark all</button>`
    const act = async w => {
      if (w == 'turn') {
        const I = D.entries.filter(a => chosen.has(a.id) && lib(a).kind == 'models').map(a => a.id)
        if (I.length < chosen.size) say(I.length ? `${chosen.size - I.length} marked entries are not organized models. Those stay.` : 'Only models in an organized library can be turned.')
        if (I.length && await stand(I)) await load()
      } else if (w == 'move' || w == 'bin') {
        const M = D.entries.filter(a => chosen.has(a.id) && lib(a).kind != 'any'), I = M.map(a => a.id)
        if (I.length < chosen.size) say(I.length ? `${chosen.size - I.length} marked entries are in folders that are shown as they are. Those stay.` : 'These are in folders that are shown as they are, so they stay as they are.')
        if (I.length && await (w == 'move' ? move : remove)(I)) { chosen.clear(); await load() }
      } else if (w == 'none') { chosen.clear(); draw() } else if (w == 'all') { L.forEach(a => chosen.add(a.id)); draw() } else {
        const t = $('mt').value.trim(); if (!t) { $('mt').focus(); return }
        const r = await edit('catalog.tags', { ids: [...chosen], [w]: [w == 'remove' ? t.toLowerCase().replace(/\s+/g, '_') : t] })
        if (r && !r.problem) { say(`${w == 'add' ? 'Added to' : 'Removed from'} ${plural(r.entries.length, 'entry', 'entries')}`, true); $('mt').value = '' }
      }
    }
    el.onclick = e => { const w = e.target.dataset.m; if (w) act(w) }; $('mt').onkeydown = e => { if (e.key == 'Enter') act('add') }
  }
  el.firstChild.textContent = n + ' marked'; el.children[1].textContent = `Mark all ${L.length.toLocaleString()}`; el.children[1].hidden = L.every(a => chosen.has(a.id))
}

/** ask for a change and put the answer into the lists */
async function edit(what, q) {
  const r = await call(what, q); if (!r) return null
  if (r.version == D.version + 1) D.version = r.version         // nothing else happened in between
  for (const x of r.entries) { const o = D.entries.find(a => a.id == x.id); if (o) { for (const k in o) delete o[k]; Object.assign(o, x) } }
  $('tags').innerHTML = count('tags', D.entries).slice(0, 3000).map(([t]) => `<option value="${esc(words(t))}">`).join('')
  menus(); side(); run(true)
  if (r.problem) say(r.problem)
  return r
}

// ---- details of one entry
const ROWS = [
  ['Library', a => lib(a).name], ['Group', a => a.group], ['Formats', a => a.formats.join(', ') || 'none'], ['Polygons', a => a.polygons?.toLocaleString()],
  ['Type', a => a.type && !model(a) && (TYPE[a.type] || a.type) + (a.frames ? ', ' + a.frames + ' frames' : '') + (a.pictures ? ', ' + a.pictures + ' pictures' : '')],
  ['Resolution', a => a.resolution?.map(n => n.toLocaleString()).join(' × ')], ['Maps', a => a.maps?.join(', ')], ['Range', a => a.projection == 'latlong' && a.stops != null && a.peak != null && `${a.stops} stops, brightest value ${a.peak.toLocaleString()}`],
  ['Colour space', a => a.colour_space && (SPACE[a.colour_space] || a.colour_space)], ['Size on disk', a => (a.size_mb ? a.size_mb.toLocaleString() : 'under 0.1') + ' MB, ' + plural(a.files, 'file', 'files')], ['Textures', a => model(a) && a.textures && (TEXTURES[a.textures] || a.textures)],
  ['Real size', a => a.width_m != null && a.height_m != null && a.depth_m != null && [a.width_m, a.height_m, a.depth_m].map(length).join(' × ') + ' (wide × high × deep)'],
  ['Standing', a => standing(a.turned) && standing(a.turned) + ', compared with the source file'], ['Materials', shading],
  ['Animation', a => a.animation ? moves(a.animation) : motion.animated(a) && 'yes, details not recorded'], ['Author', a => a.author], ['Licence', a => a.license], ['Problem', a => a.warn],
]
function shading(a) {
  const s = a.shading; if (!s) return complex(a) && 'complex shading'
  return s.complex ? `${s.complex} of ${s.of} complex: ${(s.why || []).join(', ')}${s.materials?.length ? ` (${s.materials.slice(0, 6).join(', ')}${s.complex > 6 ? ' …' : ''})` : ''}${s.renderers?.length ? '. Made for ' + s.renderers.join(', ') : ''}` : ''
}
function moves(m) {
  const c = m.clips || [], n = m.clip_count || c.length
  return [(m.kinds || []).map(k => MOVES[k] || k).join(', '), n > 1 ? n + ' clips' : '', m.seconds ? (n > 1 ? 'longest ' : '') + m.seconds + ' s' : ''].filter(Boolean).join(' · ') + (c.length > 1 ? ': ' + c.join(', ') + (n > 12 ? ' …' : '') : '') + (m.file ? ` (in ${m.file})` : '')
}
const full = a => { const l = lib(a); return l.path.replace(/[\\/]$/, '') + D.sep + a.path.split('/').join(D.sep) }

function details(a) {
  current = a; const d = $('ask'), p = full(a), i = L.indexOf(a)
  d.className = 'entry'
  d.innerHTML = `<div class="pc">${picture(a)}</div><section><h1 tabindex="-1">${esc(a.name)}</h1><dl>${ROWS.map(([t, f]) => [t, f(a)]).filter(r => r[1]).map(([t, v]) => `<dt>${t}</dt><dd>${esc(v)}</dd>`).join('')}${/^https?:\/\//.test(a.url || '') ? `<dt>Web page</dt><dd><a href="${esc(a.url)}" target="_blank" rel="noopener noreferrer">${esc(a.url)}</a></dd>` : ''}</dl>
  ${complex(a) ? `<p class="warn">Complex shading: the simple materials made here show it only in part. <button data-b="tell">What can I do?</button></p>` : ''}
  <div><h2>Tags</h2><div class="chips">${a.tags.map(t => `<span><button data-t="${esc(t)}" title="Show everything with this tag">${esc(words(t))}</button><button data-r="${esc(t)}" aria-label="Remove tag ${esc(words(t))}" title="Remove">×</button></span>`).join('')}<input id="nt" list="tags" placeholder="Add a tag" aria-label="Add a tag"></div></div>
  <div><h2><label for="note">Note</label></h2><textarea id="note" rows="2" placeholder="Anything worth remembering">${esc(a.note)}</textarea></div>
  <div class="p">${esc(p)}</div><div class="bar"><button data-b="copy">Copy path</button><button data-b="folder">Open folder</button><button data-b="picture">Change picture…</button>${a.pic == 2 || a.hidden ? '<button data-b="auto">Automatic picture</button>' : ''}${a.pic ? '<button data-b="hide">Hide picture</button>' : ''}</div>
  ${state.settings.tools.organizer && lib(a).kind != 'any' ? `<div class="bar"><button data-b="move">Move…</button><button data-b="rename">Rename…</button>${lib(a).kind == 'models' ? '<button data-b="turn" title="When it lies on its back or side">Turn…</button>' : ''}<button data-b="remove">Remove…</button></div>` : ''}
  <div class="bar"><button data-b="back"${i > 0 ? '' : ' disabled'}>Previous</button><button data-b="on"${i >= 0 && i < L.length - 1 ? '' : ' disabled'}>Next</button><button data-b="close" class="far">Close</button></div></section><input type="file" id="file" accept=".jpg,.jpeg,.png,.webp" hidden>`
  const im = d.querySelector('.pc img'); if (im) im.onerror = () => { im.outerHTML = blank(a) }
  const again = async (what, q) => { const f = document.activeElement?.id; if (await edit(what, q) && current) { details(current); if (f) $(f)?.focus() } }
  const keep = async () => { const n = $('note'); if (n && n.value.trim() != a.note) await edit('catalog.note', { id: a.id, note: n.value }) }
  const go = async j => { await keep(); const b = L[j]; if (b) { const m = Math.floor(j / size()); if (m != V.page) { V.page = m; draw() } details(b) } }
  const act = async (f, x) => { await keep(); d.close(); if (await f(x)) await load() }
  const does = {
    move: () => act(move, [a.id]), rename: () => act(rename, a.id), remove: () => act(remove, [a.id]), turn: () => act(stand, [a.id]), tell: async () => { await keep(); d.close(); topic('shading'); show('help') },
    copy: async e => { try { await navigator.clipboard.writeText(p) } catch { const s = getSelection(); s.selectAllChildren(d.querySelector('.p')); document.execCommand('copy') } e.textContent = 'Copied' },
    folder: () => call('catalog.folder', { id: a.id }), picture: () => $('file').click(), auto: () => again('catalog.picture', { id: a.id }), hide: () => again('catalog.picture', { id: a.id, hide: true }),
    close: () => d.close(), back: () => go(L.indexOf(a) - 1), on: () => go(L.indexOf(a) + 1),
  }
  d.onclick = e => {
    if (e.target == d) return d.close()
    const { b, t, r } = e.target.dataset
    if (b) does[b](e.target)
    if (r) again('catalog.tags', { ids: [a.id], remove: [r] })
    if (t) { d.close(); V.q = words(t); V.group = ''; $('q').value = V.q; side(); run() }
  }
  $('nt').onkeydown = e => { if (e.key == 'Enter' && e.target.value.trim()) { e.preventDefault(); again('catalog.tags', { ids: [a.id], add: e.target.value.split(',') }) } }
  $('note').onchange = keep
  $('file').onchange = e => { const f = e.target.files[0]; if (!f) return; if (f.size > 40e6) return say('This picture is larger than 40 MB'); const r = new FileReader(); r.onload = () => again('catalog.picture', { id: a.id, picture: r.result.split(',')[1] }); r.readAsDataURL(f) }
  d.onkeydown = e => { if (e.target.matches('input,textarea') || e.ctrlKey || e.altKey) return; if (e.key == 'ArrowRight') does.on(); if (e.key == 'ArrowLeft') does.back() }
  d.onclose = () => { keep(); off(); current = null; d.className = ''; d.innerHTML = ''; d.onclick = d.onkeydown = d.onclose = null }
  if (!d.open) d.showModal(); if (!d.contains(document.activeElement) || document.activeElement == d) d.querySelector('h1').focus()
}

function bind() {
  $('grid').onclick = e => {
    const t = e.target.closest('.t'); if (!t) return
    const i = +t.dataset.i, a = L[i]
    if (e.shiftKey && last >= 0) { for (let j = Math.min(last, i); j <= Math.max(last, i); j++) chosen.add(L[j].id); draw() }
    else if (e.ctrlKey || e.metaKey || e.shiftKey) { chosen.has(a.id) ? chosen.delete(a.id) : chosen.add(a.id); last = i; draw() }
    else details(a)
  }
  // a picture that could not be made or was deleted since: show the type of file instead
  $('grid').addEventListener('error', e => { const a = D.entries.find(x => x.id == e.target.dataset?.id); if (a) e.target.outerHTML = blank(a) }, true)
  $('groups').onclick = e => { const g = e.target.closest('button')?.dataset.g; if (g == null) return; if (g == V.group && V.open.includes(g)) V.open = V.open.filter(x => x != g); else if (g && !V.open.includes(g)) V.open.push(g); V.group = g; side(); run() }
  $('lib').onchange = e => { V.lib = e.target.value; menus(); side(); run() }
  $('q').oninput = e => { V.q = e.target.value; run() }
  for (const k of ['format', 'textures', 'motion', 'shading', 'res', 'sort']) $(k).onchange = e => { V[k] = e.target.value; run() }
  $('prev').onclick = () => { V.page--; draw() }; $('next_').onclick = () => { V.page++; draw() }; $('page_').onchange = e => { V.page = (parseInt(e.target.value) || 1) - 1; draw() }
  $('cols').onchange = e => resize(+e.target.value, rows); $('rows').onchange = e => resize(cols, +e.target.value)
  $('fewer').onclick = () => resize(cols - 1, rows - 1); $('more').onclick = () => resize(cols + 1, rows + 1); $('normal').onclick = () => resize(NORMAL, NORMAL)
  let turned = 0
  $('grid').addEventListener('wheel', e => {
    if (!e.ctrlKey) return
    e.preventDefault(); turned += e.deltaY * (e.deltaMode ? 33 : 1)           // a touchpad sends many small steps
    if (Math.abs(turned) >= 60) { const n = Math.sign(turned); turned = 0; resize(cols + n, rows + n) }
  }, { passive: false })
  $('refresh').onclick = async () => { $('refresh').disabled = true; if (await call('catalog.refresh')) watch() }
}
addEventListener('keydown', e => {
  if (!$('grid') || $('ask').open || !D) return
  const typing = e.target.matches('input,select,textarea')
  if (e.key == '/' && !typing) { e.preventDefault(); $('q').focus() }
  else if (e.key == 'Escape' && chosen.size && !typing) { chosen.clear(); draw() }
  else if (!typing && !e.ctrlKey && !e.altKey && (e.key == 'ArrowRight' || e.key == 'PageDown')) { e.preventDefault(); V.page++; draw() }
  else if (!typing && !e.ctrlKey && !e.altKey && (e.key == 'ArrowLeft' || e.key == 'PageUp')) { e.preventDefault(); V.page--; draw() }
})

// ---- moving the mouse across a picture turns the model, looks around an HDRI or goes through the maps of a texture
let on = null; const strips = new Map()
function off() { if (on) { on.v.remove(); on = null } }
document.addEventListener('pointermove', e => {
  if (e.pointerType == 'touch') return
  const h = D && e.target.closest?.('.t,.pc'), a = h && (h.matches('.t') ? L[h.dataset.i] : current)
  if (!a?.turn) return off()
  const u = address(a, 'turn')
  if (!strips.has(u)) { if (strips.size > 200) strips.delete(strips.keys().next().value); strips.set(u, Object.assign(new Image(), { src: u })) }
  const im = strips.get(u)
  if (!im.complete) { off(); im.onload = () => { if (h.matches(':hover')) turn(h, im, e.clientX) } } else if (im.naturalWidth) turn(h, im, e.clientX)
})
document.documentElement.addEventListener('mouseleave', off)
function turn(h, im, x) {
  const p = h.querySelector('img'); if (!p) return off()
  if (!on || on.h != h || !on.v.isConnected) { off(); const v = document.createElement('div'); v.className = 'turn'; v.style.backgroundImage = `url("${im.src}")`; p.after(v); on = { h, v } }
  const w = p.clientWidth, k = p.clientHeight, s = Math.min(w, k), r = p.getBoundingClientRect(), c = Math.max(2, Math.round(im.naturalWidth / im.naturalHeight)), f = Math.min(c - 1, Math.max(0, Math.floor((x - r.left) / r.width * c)))
  Object.assign(on.v.style, { width: s + 'px', height: s + 'px', left: p.offsetLeft + (w - s) / 2 + 'px', top: p.offsetTop + (k - s) / 2 + 'px', backgroundSize: c * 100 + '% 100%', backgroundPosition: f / (c - 1) * 100 + '% 0' })
}
