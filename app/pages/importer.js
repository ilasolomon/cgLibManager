// The importer: downloads on the left, the form of the chosen one on the right. It is drawn again from what the program says after every change.
import { stand, standing } from './actions.js'
import { $, call, esc, KINDS, pick, say, state } from './app.js'

const MAKE = { both: ['USD with both materials', 'MaterialX and USD Preview Surface'], mtlx: ['USD with MaterialX', ''], usdps: ['USD with USD Preview Surface', 'With small preview textures'],
  geo: ['USD geometry, no materials', 'The geometry keeps its sampled colors'], copy: ['Copy only, no USD', 'Sorted, tagged, with a picture'] }
const makeText = (k, kind) => kind == 'hdri' && k == 'both' ? ['USD dome light', 'For full 360 degree pictures'] : MAKE[k]
const STATUS = { new: 'New', looking: 'Looking…', ready: 'Ready', queued: 'Waiting', importing: 'Importing…', done: 'Done', problem: 'Problem' }
const len = m => m >= 1000 ? +(m / 1000).toPrecision(3) + ' km' : m >= 1 ? +m.toPrecision(3) + ' m' : m >= .01 ? +(m * 100).toPrecision(3) + ' cm' : +(m * 1000).toPrecision(3) + ' mm'
const round = n => n ? +n.toPrecision(4) : ''
const plural = (n, t) => `${n} ${t}${n == 1 ? '' : 's'}`

let S = null, F = null            // what the program said about the list, and about the chosen download
let lib = '', chosen = new Set(), last = '', rows = new Set(), folded = false, batch = { group: '', ground: '', turn: '' }
let timer = 0, turn = 0

function role(k, kind) {
  const f = state.settings.folders
  const t = { model: [kind == 'hdri' ? 'HDRI' : kind == 'models' ? 'Model' : kind == 'textures' ? 'Material or scene' : 'Material', f.source], texture: ['Texture', f.textures], made: ['Renderer copy', f.converted], plate: ['Background photo', f.backplates],
    work: ['Working file', f.work], info: ['Information', 'asset folder'], skip: ['Leave out', ''] }[k]
  return t[0] + (t[1] ? ` (${t[1]})` : '')
}

export async function importer(el) {
  el.innerHTML = '<p class="dim" style="padding:20px">Looking at the libraries…</p>'
  S = await call('importer.state', { lib })
  if (!S || !el.isConnected) return
  if (!S.libraries.length) return none(el)
  lib = S.lib
  el.innerHTML = `<div class="filters"><label for="il" class="dim">Library</label><select id="il"></select><button id="if">Add files…</button><button id="id">Add folder…</button><button id="ir">Refresh</button><button id="ib">Open downloads folder</button></div>
  <section class="downs" aria-label="Downloads"><div id="ilist" role="listbox" aria-multiselectable="true" aria-label="Downloads"></div></section><section class="form" id="form"></section>
  <footer class="work"><div id="iw" role="status"></div><button id="is">Stop</button><button id="ia">Import all</button><button id="ig" class="go">Import</button></footer>`
  $('il').onchange = async e => { lib = e.target.value; chosen.clear(); F = null; batch = { group: '', ground: '', turn: '' }; await scan(); form() }
  $('ir').onclick = () => scan(true); $('ib').onclick = () => call('importer.inbox', { lib })
  $('if').onclick = () => add('files'); $('id').onclick = () => add('folder')
  $('is').onclick = async () => { await call('importer.stop'); refresh() }
  $('ig').onclick = () => start([...chosen], true)
  $('ia').onclick = () => start(S.items.filter(can).map(i => i.id))
  $('ilist').onclick = e => { const b = e.target.closest('[data-i]'); if (b) choose(b.dataset.i, e) }
  $('ilist').onkeydown = keys
  await scan(); form(); again()
}

function none(el) {
  el.innerHTML = `<div class="plain"><h1>Import</h1><div class="empty"><b>No organized library yet</b><p class="dim">The importer files new assets into an organized library: a folder with categories, such as Props / Furniture / chair. Choose an existing one, or an empty folder to start with.</p>
  <div class="bar"><select id="nk" aria-label="Contents">${Object.entries(KINDS).filter(([k]) => k != 'any').map(([k, t]) => `<option value="${k}">${esc(t)}</option>`).join('')}</select><button class="go" id="nf">Choose folder…</button></div></div>
  <p class="dim">Libraries that are listed already but not ticked are on the Libraries page.</p></div>`
  $('nf').onclick = async () => { const p = await pick('folder', 'Choose a folder for the library'); if (p && await call('add', { libraries: [{ path: p, kind: $('nk').value }] })) importer(el) }
}

const here = () => document.body.classList.contains('importer') && $('ilist')
const can = i => ['new', 'looking', 'ready'].includes(i.status) && !i.auto
async function scan(fresh) { const r = await call('importer.scan', { lib, fresh: fresh === true }); if (r && here()) { S = r; list() } }
/** while something is going on, ask often */
function again() { clearTimeout(timer); if (here()) timer = setTimeout(async () => { await refresh(); again() }, S.work ? 500 : 2500) }
async function refresh() {
  const choice = x => JSON.stringify([x.make, x.rename, x.pattern, x.recycle, x.need]), old = choice(S), was = JSON.stringify(S.items), r = await call('importer.state', { lib }); if (!r || !here()) return
  S = r; if (JSON.stringify(S.items) != was) list(); else foot()
  if (choice(S) != old && chosen.size) { if (one()) load(); else keepPlace(form) }       // changed in another window
  const i = one(); if (i && F && (F.id != i.id || (F.status == 'queued' ? !['queued', 'importing'].includes(i.status) : F.status != i.status))) load()
}
addEventListener('focus', () => { if (here()) scan() })

function list() {
  $('il').innerHTML = S.libraries.map(l => `<option value="${esc(l.id)}"${l.id == lib ? ' selected' : ''}>${esc(l.name)}</option>`).join('')
  const ids = new Set(S.items.map(i => i.id)), f = document.activeElement?.dataset?.i, was = chosen.size; chosen = new Set([...chosen].filter(i => ids.has(i)))
  if (chosen.size != was) { F = null; form(); load() }       // what was chosen is gone, for example split into several
  $('ilist').innerHTML = S.away ? `<p class="warn">${esc(S.away)}</p>` : S.items.map((i, n) => `<div role="option" data-i="${i.id}" tabindex="${i.id == last || !ids.has(last) && !n ? 0 : -1}" aria-selected="${chosen.has(i.id)}" title="${esc(i.path)}"><b>${esc(i.name)}</b><span class="${i.check || i.status == 'problem' ? 'warn' : 'dim'}">${i.check && i.status == 'ready' ? 'Please check' : STATUS[i.status]}${i.group ? ' · ' + esc(i.group.split('/').slice(1).join(' / ') || i.group) : ''}</span></div>`).join('')
    || `<p class="dim">No downloads are waiting.</p><p class="dim">Put new downloads into ${esc(S.inbox)}, packed or unpacked, or add files and folders from anywhere.</p>`
  if (f) $('ilist').querySelector(`[data-i="${f}"]`)?.focus()
  foot()
}
function foot() {
  const L = S.items.filter(i => chosen.has(i.id)), n = L.filter(can).length, all = S.items.filter(can).length, w = S.work
  $('ig').textContent = L.length > 1 ? `Import ${n} selected` : 'Import'; $('ig').disabled = L.length > 1 ? !n : L[0]?.status != 'ready'
  $('ia').textContent = all ? `Import all (${all})` : 'Import all'; $('ia').disabled = !all; $('is').disabled = !w && !S.busy
  $('iw').innerHTML = w ? `<progress max="${w.of || 1}"${w.of ? ` value="${w.step}"` : ''}></progress><span>${w.all > 1 ? `${w.number} of ${w.all}: ` : ''}${esc(w.name)}: ${esc(w.text)}</span>` : `<span class="dim">${esc(S.result || (S.items.length ? 'Choose a download, check the suggestions, then import it.' : ''))}</span>`
}

const one = () => chosen.size == 1 ? S.items.find(i => chosen.has(i.id)) : null
function choose(id, e = {}) {
  const ids = S.items.map(i => i.id)
  if (e.shiftKey && ids.includes(last)) { const [a, b] = [ids.indexOf(last), ids.indexOf(id)].sort((x, y) => x - y); if (!e.ctrlKey && !e.metaKey) chosen.clear(); ids.slice(a, b + 1).forEach(i => chosen.add(i)) }
  else if (e.ctrlKey || e.metaKey) { chosen.has(id) ? chosen.delete(id) : chosen.add(id); last = id } else { chosen = new Set([id]); last = id }
  F = null; rows.clear(); list(); form(); load()
}
function keys(e) {
  const ids = S.items.map(i => i.id), n = ids.indexOf(e.target.dataset?.i)
  if ((e.ctrlKey || e.metaKey) && e.key == 'a') { e.preventDefault(); chosen = new Set(ids); F = null; list(); form() }
  if (n < 0) return
  if (e.key == 'Enter' || e.key == ' ') { e.preventDefault(); choose(ids[n], e) }
  const m = { ArrowDown: n + 1, ArrowUp: n - 1 }[e.key]
  if (m != null && ids[m]) { e.preventDefault(); choose(ids[m], { shiftKey: false }); $('ilist').querySelector(`[data-i="${ids[m]}"]`)?.focus() }
}
/** the form of the chosen download */
async function load() {
  const i = one(); if (!i) return
  const t = ++turn, r = await call('importer.item', { id: i.id }); if (!r || t != turn || !here()) return
  const other = F?.id != r.id || F?.status != r.status; F = r; if (other) { rows.clear(); form() } else keepPlace(form); refreshList(r)
}
function refreshList(r) { const i = S.items.find(x => x.id == r.id); if (i && i.status != r.status && !(i.status == 'importing' && r.status == 'queued')) { i.status = r.status; list() } }

/** one change after the other, and an import only after the last of them: a name that was just typed must not come too late */
let line = Promise.resolve(true)
function edit(change) { const id = F?.form && F.id; if (id) line = line.then(() => send(id, change)) }
async function send(id, change) {
  const r = await call('importer.edit', { id, change }); if (!here() || F?.id != id) return !!r
  if (r) { F = r; say('') }
  keepPlace(form); if (r) refresh(); return !!r
}
function keepPlace(f) {
  // what is being typed at this moment is not in the answer yet: it stays, with the cursor
  const e = document.activeElement, a = e?.id, s = $('form').scrollTop, p = $('form').querySelector('.plan')?.scrollTop
  const typed = /^(INPUT|TEXTAREA)$/.test(e?.tagName) && e.type != 'checkbox' && e.value != e.defaultValue && [e.value, e.selectionStart, e.selectionEnd]
  if ($('form').contains(e)) e.onchange = e.onblur = null
  f(); const n = a && $(a)
  if (n && n != e) { n.focus({ preventScroll: true }); if (typed) { n.value = typed[0]; n.setSelectionRange(typed[1], typed[2]) } }
  $('form').scrollTop = s; const q = $('form').querySelector('.plan'); if (q) q.scrollTop = p || 0
}

/** tell once what was entered: when it is confirmed, or when the field is left after the form was drawn anew around it */
function typedIn(x, send) {
  if (x.tagName == 'SELECT') { x.onchange = () => send(x.value); return }
  x.onchange = x.onblur = () => { const v = x.value; if (v != x.defaultValue) { if (x.tagName == 'INPUT') x.defaultValue = v; else x.defaultValue = x.value = v; send(v) } }
}
const subs = c => S.groups.filter(g => g.split('/')[0] == c).map(g => g.split('/').slice(1).join('/'))
function category(g, empty) {
  const [c, ...r] = g.split('/'), b = r.join('/'), C = [...new Set(S.groups.map(x => x.split('/')[0]))], B = c ? subs(c) : []
  if (c && !C.includes(c)) C.push(c); if (b && !B.includes(b)) B.push(b)
  const direct = c && B.includes('')              // this library keeps assets directly in the category
  const o = (L, v, t) => (v ? '' : `<option value="">${t}</option>`) + L.map(x => `<option${x == v ? ' selected' : ''}>${esc(x)}</option>`).join('')
  return `<div class="two"><select id="fc" aria-label="Category">${o(C, c, empty || 'Category…')}</select><select id="fb" aria-label="Subcategory"${c ? '' : ' disabled'}>${direct ? `<option value="."${b ? '' : ' selected'}>Directly in ${esc(c)}</option>` : ''}${o(B.filter(x => x), b || (direct ? '.' : ''), 'Subcategory…')}</select><button id="fn">New…</button></div>`
}
function bindCategory(g, set, best = []) {
  $('fc').onchange = e => { const c = e.target.value, B = subs(c), s = best.find(x => x.startsWith(c + '/')); set(s || (B.length == 1 && B[0] ? c + '/' + B[0] : c)) }
  $('fb').onchange = e => set($('fc').value + (e.target.value == '.' ? '' : '/' + e.target.value))
  $('fn').onclick = () => {
    const d = $('ask')
    d.innerHTML = `<h1>New category</h1><div class="set"><label for="nc">Category</label><input id="nc" list="ncl" value="${esc(g.split('/')[0])}"><span></span><label for="nb">Subcategory</label><input id="nb"><span></span></div><datalist id="ncl">${[...new Set(S.groups.map(x => x.split('/')[0]))].map(x => `<option value="${esc(x)}">`).join('')}</datalist>
    <p class="dim" style="margin-top:12px">Use a category that exists or type a new one. A / in the subcategory adds a level, for example Furniture/Beds.</p><div class="bar"><button class="far" id="nx">Cancel</button><button class="go" id="ny">Create</button></div>`
    const ok = async () => { const r = await call('importer.category', { lib, group: $('nc').value.replace(/[\\/]/g, ' ') + '/' + $('nb').value }); if (!r) return; d.close(); if (!S.groups.includes(r.group)) S.groups = [...S.groups, r.group].sort((a, b) => a.localeCompare(b)); set(r.group) }
    $('nx').onclick = () => d.close(); $('ny').onclick = ok; d.onkeydown = e => { if (e.key == 'Enter' && e.target.tagName == 'INPUT') ok() }
    d.onclose = () => { d.onkeydown = d.onclose = null }; d.showModal(); $('nb').focus()
  }
}

/** what is made, and the names of the textures; the same for all downloads */
function choices() {
  const t = S.kind == 'hdri' ? '' : `<label class="tick" for="fr"><input type="checkbox" id="fr"${S.rename ? ' checked' : ''}> Rename textures to</label><div><input id="fp" list="fpl" aria-label="Pattern for texture names" value="${esc(S.pattern)}"${S.rename ? '' : ' disabled'}><datalist id="fpl">${S.patterns.map(p => `<option value="${esc(p)}">`).join('')}</datalist>${S.rename ? '<div class="n dim">A &lt;part&gt; that does not apply is left out. Known: map, UDIM, set, asset, res, name</div>' : ''}</div><span></span>`
  return `<label for="fm">Make</label><div><select id="fm">${S.makes.map(k => `<option value="${k}"${k == S.make ? ' selected' : ''}${S.need && k != 'copy' ? ' disabled' : ''}>${makeText(k, S.kind)[0]}</option>`).join('')}</select><div class="n ${S.need ? 'warn' : 'dim'}">${S.need ? esc(S.need) + '. See Settings.' : makeText(S.make, S.kind)[1]}</div></div><span></span>${t}`
}
function bindChoices() {
  const set = async q => { const r = await call('importer.choose', { lib, ...q }); if (!here()) return; if (r) { S = r; say('') } if (one() && F?.form) await load(); else keepPlace(form) }
  $('fm').onchange = e => set({ make: e.target.value }); if ($('fr')) { $('fr').onchange = e => set({ rename: e.target.checked }); typedIn($('fp'), v => set({ pattern: v })) }
  $('fd').onchange = e => set({ recycle: e.target.checked })
}
const recycle = () => `<label class="tick"><input type="checkbox" id="fd"${S.recycle ? ' checked' : ''}> Afterwards move the download to the ${esc(state.trash)}<span class="dim">Only when it lies in the downloads folder</span></label>`

function form() {
  const el = $('form'), i = one(); if (!el) return
  if (!chosen.size) { el.innerHTML = `<div class="hello dim"><p>${S.items.length ? 'Choose a download on the left. It is unpacked into a copy and looked at; the library does not change before you click Import.' : 'Downloads can be archives, folders or single files. Archives inside archives are opened too.'}</p>${S.items.length > 1 ? '<p>Ctrl-click or Shift-click marks several.</p>' : ''}</div>`; return }
  if (!i) return many(el)
  if (!F || !F.form) {
    const s = F?.status || i.status, busy = ['new', 'looking', 'queued'].includes(s)
    el.innerHTML = `<div class="top"><div class="pc">${F?.pic ? `<img alt="" src="/picture/${S.key}/done/${F.id}">` : `<div class="no">${busy ? s == 'queued' ? 'Waiting to be imported, or being imported' : 'Unpacking and looking…' : s == 'problem' ? 'Could not be opened' : 'No picture'}</div>`}</div><div><h1>${esc(i.name)}</h1><p class="dim path">${esc(i.path)}</p>${F?.text ? `<p class="${s == 'problem' ? 'warn' : ''} lines">${esc(F.text)}</p>` : ''}
    <div class="bar">${F?.done ? '<button id="fo">Open folder</button>' : ''}${s == 'problem' ? '<button id="ft">Try again</button>' : ''}${!busy && (i.hand || F?.done) ? '<button id="fx">Take off the list</button>' : ''}</div></div></div>`
    if ($('fo')) $('fo').onclick = () => call('importer.folder', { id: i.id })
    if ($('ft')) $('ft').onclick = async () => { const r = await call('importer.add', { lib, paths: [i.path], answer: 'no' }); if (r) { S = r; F = null; list(); load() } }
    if ($('fx')) $('fx').onclick = () => drop([i.id]); return
  }
  const f = F.form, m = S.kind == 'models', geo = S.make != 'copy'
  const low = f.low, scale = f.now && f.size ? (Math.abs(f.size / f.now - 1) < .002 ? 1 : f.size / (f.real || f.now)) : 1
  const ground = f.ground ? 'The lowest point sits at height 0' : low == null || !f.now ? 'Height 0 of the file is kept' : low < -1e-4 * f.now ? `Height 0 of the file is kept: ${len(-low * scale)} of the model is below it` : low > 1e-4 * f.now ? `Height 0 of the file is kept: the model floats ${len(low * scale)} above it` : 'Height 0 of the file is kept: this model already stands on it'
  const text = (k, t, area) => `<label for="f_${k}">${t}</label>${area ? `<textarea id="f_${k}" data-k="${k}" rows="2">${esc(f[k])}</textarea>` : `<input id="f_${k}" data-k="${k}" value="${esc(f[k])}">`}<span></span>`
  el.innerHTML = `${F.text ? `<p class="warn lines">${esc(F.text)}</p>` : ''}<div class="top"><div class="pc">${f.pic ? `<img alt="" src="/picture/${S.key}/preview/${F.id}?${f.pic}">` : '<div class="no">No picture</div>'}</div>
  <div class="set">${text('name', 'Name')}<span>Category</span><div>${category(f.group)}${f.groups.length > 1 ? `<div class="n sug"><span class="dim">Suggestions:</span>${f.groups.map(g => `<button data-g="${esc(g)}"${g == f.group ? ' aria-current="true"' : ''}>${esc(g.split('/').slice(1).join(' / ') || g)}</button>`).join('')}</div>` : ''}</div><span></span>
  <label for="nt">Tags</label><div class="chips">${f.tags.map((t, n) => `<span><b>${esc(t)}</b><button data-x="${n}" aria-label="Remove ${esc(t)}">×</button></span>`).join('')}<input id="nt" placeholder="Add a tag"></div><span></span>
  ${m && f.mains.length > 1 ? `<label for="f_main">Main model</label><select id="f_main" data-k="main">${f.mains.map(x => `<option${x == f.main ? ' selected' : ''}>${esc(x)}</option>`).join('')}</select><span></span>` : ''}
  ${m && f.now ? `<label for="f_size">Largest side</label><div><div class="two"><input id="f_size" data-k="size" value="${round(f.size)}" style="width:110px" inputmode="decimal"><span class="dim">m. ${len(f.now)} in the file; ${esc(f.size_why)}</span></div></div><span></span>` : ''}
  ${m && f.pic ? `<label for="fturn">Standing</label><div><div class="two"><button id="fturn">Turn…</button><span class="${f.unsure ? '' : 'dim'}">${f.turn ? esc(standing(f.turn)) : f.unsure ? 'This kind of file does not say which side is up. Does the picture stand right?' : 'As the file says'}</span></div></div><span></span>` : ''}
  ${text('author', 'Author')}${text('url', 'Web page')}${text('license', 'License')}${text('note', 'Notes', 1)}</div></div>
  ${f.notes.length || f.fact ? `<div class="notes">${f.fact ? `<p class="dim">${esc(f.fact)}</p>` : ''}${f.notes.map(n => `<p class="warn">${esc(n)}</p>`).join('')}</div>` : ''}
  <p class="${f.taken ? 'warn' : 'dim'} path">${f.to ? (f.taken ? 'Already in the library: ' : 'Will be filed as ') + esc(f.to) + (f.group.includes('/') && !S.groups.some(g => g.toLowerCase() == f.group.toLowerCase()) ? ' (new category)' : '') : 'Give it a name and a category'}</p>
  <div class="set">${choices()}</div>
  ${m && geo ? `<label class="tick"><input type="checkbox" id="fg"${f.ground ? ' checked' : ''}> Put model on ground level<span class="dim">${ground}</span></label>` : ''}
  ${m && geo && f.others.length ? `<label class="tick"><input type="checkbox" id="fe"${f.extra_models ? ' checked' : ''}> Also make USD files of the ${plural(f.others.length, 'other model')} in this download<span class="dim">${esc(f.others.slice(0, 4).join(', '))}${f.others.length > 4 ? '…' : ''}</span></label>` : ''}
  ${recycle()}
  <details${folded ? '' : ' open'} id="fs"><summary>Files (${f.plan.length})</summary><div class="bar" style="margin:8px 0"><label for="fk" class="dim">Selected files are:</label><select id="fk" ${rows.size ? '' : 'disabled'}><option value="">${rows.size ? plural(rows.size, 'file') + ' selected' : 'Select files below'}</option>${S.roles.map(k => `<option value="${k}">${esc(role(k, S.kind))}</option>`).join('')}</select><span class="dim">Shift-click selects a range</span></div>
  <div class="plan"><table><thead><tr><th>In the download</th><th>In the asset folder</th></tr></thead><tbody>${f.plan.slice(0, 2000).map((p, n) => `<tr data-r="${n}" tabindex="0" aria-selected="${rows.has(p.file)}"><td>${esc(p.file)}</td><td>${p.to ? esc(p.to) + (p.why.startsWith('main') ? ` <span class="warn">${p.why}</span>` : '') : `<span class="dim">${esc(p.why == 'left out' ? 'left out' : 'left out: ' + p.why)}</span>`}</td></tr>`).join('')}</tbody></table>${f.plan.length > 2000 ? `<p class="dim">and ${f.plan.length - 2000} more</p>` : ''}</div></details>
  ${i.hand ? '<div class="bar"><button id="fx">Take off the list</button></div>' : ''}`
  el.querySelectorAll('[data-k]').forEach(x => typedIn(x, v => edit({ [x.dataset.k]: v })))
  el.querySelectorAll('[data-g]').forEach(x => x.onclick = () => edit({ group: x.dataset.g }))
  el.querySelectorAll('[data-x]').forEach(x => x.onclick = () => edit({ tags: f.tags.filter((_, n) => n != x.dataset.x) }))
  typedIn($('nt'), v => { if (v.trim()) { $('nt').value = ''; edit({ tags: [...f.tags, ...v.trim().split(/\s*,\s*/)] }) } })
  if ($('fg')) $('fg').onchange = e => edit({ ground: e.target.checked }); if ($('fe')) $('fe').onchange = e => edit({ extra_models: e.target.checked })
  if ($('fturn')) $('fturn').onclick = async () => { const a = await stand('Turn ' + f.name, 'importer', i.id, '', 'As in the file'); if (a && here() && F?.id == i.id) edit({ turn: a.turn }) }
  if ($('fx')) $('fx').onclick = () => drop([i.id])
  bindCategory(f.group, g => edit({ group: g }), f.groups); bindChoices()
  $('fs').ontoggle = e => folded = !e.target.open
  let from = null; const T = el.querySelector('.plan tbody'), mark = (tr, e) => {
    const n = +tr.dataset.r, name = f.plan[n].file
    if (e.shiftKey && from != null) for (let k = Math.min(from, n); k <= Math.max(from, n); k++) rows.add(f.plan[k].file)
    else { rows.has(name) ? rows.delete(name) : rows.add(name); from = n }
    T.querySelectorAll('tr').forEach(r => r.setAttribute('aria-selected', rows.has(f.plan[r.dataset.r].file))); $('fk').disabled = !rows.size; $('fk').options[0].textContent = rows.size ? plural(rows.size, 'file') + ' selected' : 'Select files below'
  }
  T.onmousedown = e => e.shiftKey && e.preventDefault()
  T.onclick = e => { const tr = e.target.closest('tr'); if (tr) mark(tr, e) }
  T.onkeydown = e => { if (e.key == ' ' || e.key == 'Enter') { e.preventDefault(); mark(e.target.closest('tr'), e) } }
  $('fk').onchange = e => { if (e.target.value) edit({ roles: Object.fromEntries([...rows].map(r => [r, e.target.value])) }) }
}

/** several downloads at once */
function many(el) {
  const L = S.items.filter(i => chosen.has(i.id)), hand = L.filter(i => i.hand && !['looking', 'queued', 'importing'].includes(i.status))
  el.innerHTML = `<h1>${plural(L.length, 'download')} selected</h1><p class="dim">Each one gets the suggested name, tags and category. Where the category is only a guess, the download waits for your check.</p>
  <div class="set"><span>Category</span><div>${category(batch.group, 'Suggested for each')}${batch.group ? '<div class="n sug"><button id="fz">Use the suggestions again</button></div>' : ''}</div><span></span>${choices()}
  ${S.kind == 'models' && S.make != 'copy' ? `<label for="fg">Ground level</label><select id="fg"><option value="">As set for each one</option><option value="1">Put all models on ground level</option><option value="0">Keep height 0 of the files</option></select><span></span>` : ''}
  ${S.kind == 'models' ? `<label for="fu">Standing</label><div><select id="fu"><option value="-">As set for each one</option><option value="x90">Tip all forward (lying on their back)</option><option value="x-90">Tip all back (lying on their face)</option><option value="x180">Turn all upside down</option></select><div class="n dim">To see all sides, choose one download only</div></div><span></span>` : ''}</div>${recycle()}
  ${hand.length ? '<div class="bar"><button id="fx">Take off the list</button></div>' : ''}`
  if ($('fg')) { $('fg').value = batch.ground; $('fg').onchange = e => batch.ground = e.target.value }
  if ($('fu')) { $('fu').value = batch.turn || '-'; $('fu').onchange = e => batch.turn = e.target.value == '-' ? '' : e.target.value }
  if ($('fz')) $('fz').onclick = () => { batch.group = ''; form() }
  if ($('fx')) $('fx').onclick = () => drop(hand.map(i => i.id))
  bindCategory(batch.group, g => { batch.group = g; form() }); bindChoices()
}

async function drop(ids) { if (await call('importer.drop', { ids })) { ids.forEach(i => chosen.delete(i)); F = null; await scan(); form(); load() } }
async function start(ids, mine) {
  const several = mine && ids.length > 1
  document.activeElement?.blur()                  // a field that is still being typed in counts as finished
  if (!await line) { line = Promise.resolve(true); return }          // the last change was refused, and the page says why
  const r = await call('importer.start', { ids, group: several ? batch.group : '', ground: several && batch.ground ? batch.ground == '1' : null, turn: several && batch.turn ? batch.turn : null })
  if (r?.items) { S = r; say(''); list(); if (one()) load() }
}
async function add(what) {
  const r = await call('importer.pick', { lib, what }); let P = r?.paths || []
  if (r?.type) { const t = (prompt('Type the full path of the download:') || '').trim(); P = t ? [t] : [] }
  if (P.length) put(P)
}
async function put(paths, answer) {
  const r = await call('importer.add', { lib, paths, answer: answer || '' }); if (!r) return
  if (r.ask) {
    const d = $('ask'); d.innerHTML = `<p>${esc(r.ask)}</p><div class="bar"><button class="far" id="qc">Cancel</button><button id="qn">${esc(r.no)}</button><button class="go" id="qy">${esc(r.yes)}</button></div>`
    $('qc').onclick = () => d.close(); $('qy').onclick = () => { d.close(); put(r.paths, 'yes') }; $('qn').onclick = () => { d.close(); put(r.paths, 'no') }; d.showModal(); return
  }
  S = r; say(''); if (r.added.length) { chosen = new Set(r.added); last = r.added[0]; F = null } list(); form(); load()
}
