// The organizer: a list of the assets to move, rename or remove; problems and their fixes; a loose folder that becomes assets; what was done, to take it back.
import { $, call, esc, pick, say, show, state } from './app.js'
import { ask, follow, move, plural, remove, rename, turn as stand } from './actions.js'

const VIEWS = { assets: 'Assets', problems: 'Problems', sort: 'Sort a folder', history: 'History' }
const O = { view: 'assets', q: '', lib: '', group: '', most: 200 }
const SAVED = 'cglib-manager-organizer'
try { Object.assign(O, JSON.parse(sessionStorage.getItem(SAVED))) } catch { }
const save = () => sessionStorage.setItem(SAVED, JSON.stringify(O))
let D = null, L = [], last = -1, turn = 0
const marked = new Set()
const slash = p => p.replace(/\\/g, '/')

export async function organizer(el) {
  el.innerHTML = `<nav class="views" aria-label="Organize">${Object.entries(VIEWS).map(([k, t]) => `<button data-v="${k}"${k == O.view ? ' aria-current="true"' : ''}>${t}</button>`).join('')}</nav><section id="o"></section>`
  el.querySelector('nav').onclick = e => { const v = e.target.dataset.v; if (v) { O.view = v; save(); say(''); organizer(el) } }
  const t = ++turn, s = await call('organizer.state'); if (!s || t != turn) return
  if (s.busy) { $('o').innerHTML = '<p class="dim" role="status">Something is still going on…</p>'; await follow(s); if (t != turn || !$('o')) return }       // started in another window, or before this page was loaded again
  $('o').innerHTML = '<p class="dim" role="status">Reading…</p>'
  ;({ assets, problems, sort, history })[O.view]($('o'))
}
addEventListener('organized', () => { if ($('o')) show('organizer') })

// ---- assets
async function assets(el, fresh) {
  if (!D) el.innerHTML = '<p class="dim" role="status">Reading the libraries…</p>'
  const t = turn, d = await call('organizer.list', { fresh: !!fresh }); if (!d || t != turn || !el.isConnected) return
  D = d; const ids = new Set(D.assets.map(a => a.id)); for (const i of [...marked]) if (!ids.has(i)) marked.delete(i)
  if (!D.libraries.length) { el.innerHTML = `<h1>Assets</h1><div class="empty"><b>No organized library yet</b><p class="dim">The organizer works on folders with categories, such as Props / Furniture / chair. A folder that is shown as it is stays as it is.</p><button class="go" id="tl">Go to Libraries</button></div>`; $('tl').onclick = () => show('libraries'); return }
  if (!D.libraries.some(l => l.id == O.lib)) O.lib = ''
  el.innerHTML = `<div class="bar first"><select id="ol" aria-label="Library"><option value="">All libraries</option>${D.libraries.map(l => `<option value="${esc(l.id)}">${esc(l.name)}</option>`).join('')}</select><select id="og" aria-label="Category"></select>
    <input id="oq" type="search" placeholder="Search by name or category" aria-label="Search"><button id="or">Refresh</button><span id="on" class="dim"></span></div>${D.away.length ? `<p class="warn">Not reachable now: ${esc(D.away.join(', '))}</p>` : ''}
    <div class="bar"><button data-a="move">Move…</button><button data-a="rename">Rename…</button><button data-a="turn" title="Models that lie on their back or side">Turn…</button><button data-a="remove">Remove…</button><button data-a="folder">Open folder</button><button data-a="group" class="far">Rename category…</button></div>
    <div id="ot" class="rows" tabindex="0" role="listbox" aria-multiselectable="true" aria-label="Assets"></div>`
  $('ol').value = O.lib; $('oq').value = O.q
  $('ol').onchange = e => { O.lib = e.target.value; O.group = ''; groups(); list(true) }; $('og').onchange = e => { O.group = e.target.value; list(true) }; $('oq').oninput = e => { O.q = e.target.value; list(true) }
  $('or').onclick = async e => { e.target.disabled = true; await assets(el, true) }
  el.querySelectorAll('[data-a]').forEach(b => b.onclick = () => act(b.dataset.a, el))
  $('ot').onclick = e => {
    if (e.target.id == 'omore') { O.most += 500; return list() }
    const r = e.target.closest('[data-i]'); if (!r) return
    const i = +r.dataset.i, id = L[i].id
    if (e.shiftKey && last >= 0) for (let j = Math.min(last, i); j <= Math.max(last, i); j++) marked.add(L[j].id)
    else if (e.ctrlKey || e.metaKey || e.target.matches('input')) { marked.has(id) ? marked.delete(id) : marked.add(id); last = i } else { marked.clear(); marked.add(id); last = i }
    list()
  }
  $('ot').onkeydown = e => { if ((e.ctrlKey || e.metaKey) && e.key == 'a') { e.preventDefault(); L.forEach(a => marked.add(a.id)); list() } if (e.key == 'Escape') { marked.clear(); list() } }
  groups(); list()
}
function groups() {
  const G = new Set(); for (const a of D.assets) if (!O.lib || a.library == O.lib) { const p = a.group.split('/'); for (let i = 1; i <= p.length; i++) G.add(p.slice(0, i).join('/')) }
  $('og').innerHTML = '<option value="">All categories</option>' + [...G].filter(Boolean).sort((a, b) => a.localeCompare(b)).map(g => `<option value="${esc(g)}">${esc(g)}</option>`).join('')
  $('og').value = O.group; if ($('og').selectedIndex < 0) $('og').value = O.group = ''
}
function list(again) {
  if (again) { O.most = 200; last = -1 }
  save()
  const q = O.q.toLowerCase().split(/[\s_/]+/).filter(Boolean), name = i => D.libraries.find(l => l.id == i)?.name
  L = D.assets.filter(a => (!O.lib || a.library == O.lib) && (!O.group || a.group == O.group || a.group.startsWith(O.group + '/')) && q.every(w => (a.group + '/' + a.name).toLowerCase().includes(w)))
  const seen = new Set(L.map(a => a.id)); for (const i of [...marked]) if (!seen.has(i)) marked.delete(i)          // nothing happens to what cannot be seen
  $('on').textContent = plural(L.length, 'asset') + (marked.size ? `, ${marked.size} chosen` : '')
  const top = $('ot').scrollTop
  $('ot').innerHTML = L.slice(0, O.most).map((a, i) => `<div data-i="${i}" role="option" aria-selected="${marked.has(a.id)}"><input type="checkbox" tabindex="-1" aria-label="${esc(a.name)}"${marked.has(a.id) ? ' checked' : ''}><span class="im">${a.v ? `<img alt="" loading="lazy" src="/picture/${D.key}/asset/${a.id.split('/').map(encodeURIComponent).join('/')}?${a.v}">` : ''}</span><b>${esc(a.name)}</b><span class="dim">${esc(a.group || 'no category')}</span><span class="dim">${esc(name(a.library))}</span></div>`).join('')
    + (L.length > O.most ? `<button id="omore">Show more</button>` : '') || '<p class="dim">Nothing matches.</p>'
  $('ot').querySelectorAll('img').forEach(i => i.onerror = () => i.remove()); if (!again) $('ot').scrollTop = top
  const n = marked.size; for (const b of document.querySelectorAll('[data-a]')) b.disabled = { rename: n != 1, folder: n != 1, group: !O.group || !O.lib, turn: !n || [...marked].some(i => D.libraries.find(l => l.id == i.split('/')[0])?.kind != 'models') }[b.dataset.a] ?? !n
  document.querySelector('[data-a=group]').title = O.group && O.lib ? '' : 'Choose a library and a category first'
}
async function act(what, el) {
  const I = [...marked]; let r
  if (what == 'folder') return call('organizer.folder', { id: I[0] })
  if (what == 'group') r = await regroup()
  else r = await ({ move, rename: () => rename(I[0]), remove, turn: stand })[what](I)
  if (r) await assets(el)
}
async function regroup() {
  const old = O.group, n = D.assets.filter(a => a.library == O.lib && (a.group == old || a.group.startsWith(old + '/'))).length
  const to = await ask(`<h1>Rename category</h1><p>${esc(old)}, with ${plural(n, 'asset')}. The name of a category that exists joins the two.</p><input id="gn" value="${esc(old)}" aria-label="New name"><div class="bar"><button class="far" data-no>Cancel</button><button class="go" id="gg">Rename</button></div>`,
    (d, answer) => { $('gn').select(); $('gn').onkeydown = e => { if (e.key == 'Enter') $('gg').click() }; $('gg').onclick = () => answer($('gn').value.trim()) })
  return to && to != old ? follow(await call('organizer.group', { lib: O.lib, old, new: to })) : null
}

// ---- problems
let want = null
async function problems(el) {
  const t = turn, d = await call('organizer.checks'); if (!d || t != turn || !el.isConnected) return
  want ||= { libs: d.checked?.libs || d.libraries.filter(l => l.there).map(l => l.id), checks: d.checked?.checks || d.checks.filter(c => !c.slow).map(c => c.id) }
  const F = d.found, by = {}; for (const f of F) (by[f.check] ||= []).push(f)
  const tick = new Set(F.filter(f => f.sure).map(f => f.id)), name = i => d.libraries.find(l => l.id == i)?.name || i
  el.innerHTML = `<h1>Problems</h1><p class="dim">Looking changes nothing. A fix is done only for what you tick, and can be undone under History.</p>
    <details${d.checked ? '' : ' open'}><summary>What to look for, and where</summary><h2>Libraries</h2><div class="ticks">${d.libraries.map(l => `<label class="tick"><input type="checkbox" data-l="${esc(l.id)}"${want.libs.includes(l.id) && l.there ? ' checked' : ''}${l.there ? '' : ' disabled'}> ${esc(l.name)}${l.there ? '' : ' (not reachable)'}</label>`).join('')}</div>
    <h2>Checks</h2><div class="ticks">${d.checks.map(c => `<label class="tick" title="${esc(c.about)}"><input type="checkbox" data-c="${c.id}"${want.checks.includes(c.id) ? ' checked' : ''}> ${esc(c.title)}${c.slow ? ' <span class="dim">(slow)</span>' : ''}</label>`).join('')}</div></details>
    <div class="bar"><button class="${F.length ? '' : 'go'}" id="pl">Look for problems</button><span class="dim">${d.checked ? `${F.length ? plural(F.length, 'thing') + ' found' : 'Nothing found'}, ${esc(d.checked.at)}` : ''}</span></div>
    ${Object.entries(by).map(([k, B]) => { const c = d.checks.find(c => c.id == k), can = B.filter(f => f.fix).length, off = ['nopicture', 'nousd', 'shading'].includes(k) && !d.blender; return `<details class="found" open><summary><b>${esc(c.title)}</b> <span class="dim">${B.length.toLocaleString()}</span></summary><p class="dim">${esc(c.about)}${off ? ' Blender was not found; choose it in Settings.' : ''}</p>
      ${can > 1 ? `<label class="tick"><input type="checkbox" data-all="${k}"> All ${can.toLocaleString()} that can be fixed</label>` : ''}<table><tbody>${B.slice(0, 300).map(f => row(f, off, name)).join('')}</tbody></table>${B.length > 300 ? `<p class="dim">and ${(B.length - 300).toLocaleString()} more. "All" covers them, too.</p>` : ''}</details>` }).join('')}
    ${F.some(f => f.fix) ? `<div class="bar stick"><span id="pn" class="dim"></span><button class="go far" id="pf">Fix…</button></div>` : ''}`
  function row(f, off, name) {
    return `<tr data-f="${f.id}"><td style="width:28px">${f.fix ? `<input type="checkbox" data-t="${f.id}" aria-label="Fix ${esc(f.path)}"${off ? ' disabled' : ''}>` : ''}</td><td><b>${esc(f.path || name(f.lib))}</b> <span class="dim">${esc(name(f.lib))}</span><div class="dim path">${esc(f.text)}</div>${f.does ? `<div class="path">${esc(f.does)}</div>` : ''}
      ${f.act == 'keep' ? `<div class="bar">${f.ids.map(i => `<button data-k="${esc(i)}">Keep only ${esc(name(i.split('/')[0]) + ' / ' + i.split('/').slice(1).join('/'))}</button>`).join('')}</div>` : ''}</td>
      <td style="width:1px"><div class="bar">${{ move: '<button data-do="move">Move…</button>', rename: '<button data-do="rename">Rename…</button>', sort: '<button data-do="sort">Sort…</button>', group: '<button data-do="group">Rename…</button>' }[f.act] || ''}<button data-do="open">Open folder</button></div></td></tr>`
  }
  const draw = () => {
    el.querySelectorAll('[data-t]').forEach(i => i.checked = tick.has(i.dataset.t))
    el.querySelectorAll('[data-all]').forEach(i => { const B = by[i.dataset.all].filter(f => f.fix), n = B.filter(f => tick.has(f.id)).length; i.checked = n == B.length; i.indeterminate = n > 0 && n < B.length })
    if ($('pf')) { $('pf').disabled = !tick.size; $('pn').textContent = tick.size ? `${tick.size.toLocaleString()} chosen` : 'Nothing chosen' }
  }
  draw()
  el.onchange = e => {
    const { l, c, t, all } = e.target.dataset, on = e.target.checked, put = (A, x) => on ? A.push(x) : A.splice(A.indexOf(x), 1)
    if (l) put(want.libs, l); if (c) put(want.checks, c); if (t) on ? tick.add(t) : tick.delete(t)
    if (all) by[all].filter(f => f.fix).forEach(f => on ? tick.add(f.id) : tick.delete(f.id))
    draw()
  }
  const again = () => { const m = document.querySelector('main').scrollTop; return problems(el).then(() => document.querySelector('main').scrollTop = m) }
  $('pl').onclick = async () => { const r = await follow(await call('organizer.check', { libs: want.libs.filter(i => d.libraries.some(l => l.id == i && l.there)), want: want.checks })); if (r) await again() }
  if ($('pf')) $('pf').onclick = async () => {
    const X = F.filter(f => tick.has(f.id)), slow = new Set(X.filter(f => ['nopicture', 'nousd'].includes(f.check)).map(f => f.lib + f.path)).size
    const ok = await ask(`<h1>Fix ${plural(X.length, 'problem')}?</h1><div class="list path">${X.slice(0, 200).map(f => `<div><b>${esc(f.path || name(f.lib))}</b>: ${esc(f.does)}</div>`).join('')}${X.length > 200 ? `<div>and ${(X.length - 200).toLocaleString()} more</div>` : ''}</div>${slow ? `<p class="dim">Blender works on ${plural(slow, 'asset')}. That can take a minute or more for each; you can stop at any time.</p>` : ''}
      <div class="bar"><button class="far" data-no>Cancel</button><button class="go" id="fy">Fix</button></div>`, (q, answer) => { $('fy').onclick = () => answer(true) })
    if (ok && await follow(await call('organizer.fix', { ids: X.map(f => f.id) }))) await again()
  }
  el.onclick = async e => {
    const f = F.find(f => f.id == e.target.closest('[data-f]')?.dataset.f), { k, do: w } = e.target.dataset; if (!f || !k && !w) return
    if (k) { if (await remove(f.ids.filter(i => i != k), () => call('organizer.keep', { id: f.id, keep: k }))) await again(); return }
    if (w == 'open') return call('organizer.folder', { id: `${f.lib}/${f.path}` })
    if (w == 'sort') { const l = d.libraries.find(l => l.id == f.lib); S.lib = f.lib; S.folder = ''; S.at = f; O.view = 'sort'; save(); return show('organizer') }
    if (w == 'group') { O.view = 'assets'; O.lib = f.lib; O.group = f.path; O.q = ''; save(); return show('organizer') }
    if (await (w == 'move' ? move(f.ids) : rename(f.ids[0]))) { say('Look again to bring this list up to date', true); await again() }
  }
}

// ---- a loose folder
const S = { lib: '', folder: '', copy: false, relink: true, at: null }
async function sort(el) {
  const t = turn, d = await call('organizer.sorting'); if (!d || t != turn || !el.isConnected) return
  if (!d.libraries.length) { O.view = 'assets'; return assets(el) }
  const x = d.sorting
  if (S.at) { const l = d.libraries.find(l => l.id == S.at.lib); S.folder = l ? l.path : ''; S.at = null } else if (x && !S.folder) { S.folder = x.folder; S.lib = x.lib; S.copy = x.copy }
  if (!d.libraries.some(l => l.id == S.lib)) S.lib = d.libraries[0].id
  const I = d.items.filter(i => !i.done), done = d.items.length - I.length, off = new Set(I.filter(i => !i.sure).map(i => i.id))
  el.innerHTML = `<h1>Sort a folder</h1><p class="dim">Makes assets out of a loose folder: each model or texture set gets a folder of its own, with its files in order. Nothing is unpacked and no pictures are made; for downloads use Import.</p>
    <div class="set"><label for="sf">Folder</label><div><input id="sf" value="${esc(S.folder)}" placeholder="The folder to sort"></div><div class="bar" style="margin:0"><button id="sp">Choose…</button></div>
    <label for="sl">Into library</label><div><select id="sl">${d.libraries.map(l => `<option value="${esc(l.id)}"${l.id == S.lib ? ' selected' : ''}>${esc(l.name)}</option>`).join('')}</select><div class="n dim">To put a library itself in order, choose its own folder above</div></div><span></span>
    <label for="sc">Files</label><div><select id="sc"><option value="">Move them</option><option value="1"${S.copy ? ' selected' : ''}>Copy them, the folder stays as it is</option></select></div><span></span></div>
    <div class="bar"><button class="${I.length ? '' : 'go'}" id="so">Look at the folder</button><span class="dim">Looking changes nothing</span></div>
    ${x ? `<h2>${I.length ? plural(I.length, 'asset') + ' found' : done ? 'All done' : 'No assets found here'}</h2>${done ? `<p>${plural(done, 'asset')} sorted. ${done == 1 ? 'It has' : 'They have'} no picture yet: look under Problems.</p>` : ''}` : ''}
    ${I.length ? `<p class="dim">Those with a likely category are ticked. Check the others before you tick them.</p><table class="sorting"><thead><tr><th style="width:28px"><input type="checkbox" id="sa" aria-label="All"></th><th>Found</th><th style="width:26%">Name</th><th style="width:32%">Category</th><th style="width:1px"></th></tr></thead><tbody>${I.slice(0, 500).map(i => `<tr data-s="${i.id}"><td><input type="checkbox" data-w="on" aria-label="Sort ${esc(i.name)}"${off.has(i.id) ? '' : ' checked'}></td>
      <td class="path">${esc(slash(i.place))}<div class="dim">${plural(i.files, 'file')}, ${i.mb < .1 ? 'under 0.1' : i.mb.toLocaleString()} MB${i.note ? '. ' + esc(i.note) : ''}</div></td><td><input data-w="name" aria-label="Name" value="${esc(i.name)}"></td><td><input data-w="group" list="sgl" aria-label="Category" value="${esc(i.group)}"></td><td><button data-w="files">Files…</button></td></tr>`).join('')}</tbody></table>${I.length > 500 ? `<p class="dim">and ${I.length - 500} more, shown when these are done</p>` : ''}<datalist id="sgl">${d.groups.map(g => `<option value="${esc(g)}">`).join('')}</datalist>
      <label class="tick"><input type="checkbox" id="sr"${S.relink && d.blender ? ' checked' : ''}${d.blender ? '' : ' disabled'}> Afterwards, correct lost picture links in Blender and USD files${d.blender ? '' : ' (Blender was not found)'}</label><div class="bar stick"><span id="sn" class="dim"></span><button class="go far" id="sg">${x.copy ? 'Copy' : 'Move'} into the library…</button></div>` : ''}
    ${d.left.length ? `<details><summary>${plural(d.left.length, 'item')} would stay where ${d.left.length == 1 ? 'it is' : 'they are'}</summary><div class="list path">${d.left.map(([p, w]) => `<div>${esc(slash(p))} <span class="dim">${esc(w)}</span></div>`).join('')}</div></details>` : ''}`
  $('sf').onchange = e => S.folder = e.target.value; $('sl').onchange = e => S.lib = e.target.value; $('sc').onchange = e => S.copy = !!e.target.value
  $('sp').onclick = async () => { const p = await pick('folder', 'Choose the folder to sort', S.folder); if (p) $('sf').value = S.folder = p }
  $('so').onclick = async () => { S.folder = $('sf').value; if (!S.folder.trim()) return $('sf').focus(); if (await follow(await call('organizer.look', { folder: S.folder, lib: S.lib, copy: S.copy }), true)) { const s = await call('organizer.state'); if (s?.result?.problems.length) say(s.result.problems[0]); await sort(el) } }
  if (!I.length) return
  const rows = [...el.querySelectorAll('[data-s]')], at = (r, w) => r.querySelector(`[data-w=${w}]`), on = () => rows.filter(r => at(r, 'on').checked)
  const n = () => { const k = on().length; $('sn').textContent = plural(k, 'asset') + ' chosen'; $('sg').disabled = !k; $('sa').checked = k == rows.length; $('sa').indeterminate = k > 0 && k < rows.length }
  n(); $('sa').onchange = e => { rows.forEach(r => at(r, 'on').checked = e.target.checked); n() }; $('sr').onchange = e => S.relink = e.target.checked
  el.onchange = e => { const r = e.target.closest('[data-s]'); if (r && e.target.dataset.w != 'on') at(r, 'on').checked = true; if (r) n() }
  el.onclick = async e => {
    if (e.target.dataset.w != 'files') return
    const r = e.target.closest('[data-s]'), a = await call('organizer.where', { id: r.dataset.s, name: at(r, 'name').value, group: at(r, 'group').value }); if (!a) return
    ask(`<h1>${esc(at(r, 'name').value)}</h1>${a.whole ? '<p>The folder is moved as it is.</p>' : `<div class="list"><table><tbody>${a.files.map(f => `<tr><td class="path">${esc(slash(f.file))}</td><td class="path">${f.to ? esc(f.to) : `<span class="dim">${x.copy ? 'left out' : 'to the ' + esc(d.trash)}: ${esc(f.why)}</span>`}</td></tr>`).join('')}</tbody></table></div>`}<div class="bar"><button class="go far" data-no>Close</button></div>`, () => { })
  }
  $('sg').onclick = async () => {
    const X = on().map(r => ({ id: r.dataset.s, name: at(r, 'name').value, group: at(r, 'group').value.trim() }))
    const ok = await ask(`<h1>${x.copy ? 'Copy' : 'Move'} ${plural(X.length, 'asset')}?</h1><div class="list path">${X.slice(0, 300).map(i => `<div>${esc(slash(d.items.find(y => y.id == i.id).place))} → ${esc(i.group + '/' + i.name)}</div>`).join('')}</div><p class="dim">${x.copy ? 'The folder stays as it is.' : 'Scenes that use these files look for them at the old place afterwards.'} You can undo this under History.</p><div class="bar"><button class="far" data-no>Cancel</button><button class="go" id="sy">${x.copy ? 'Copy' : 'Move'}</button></div>`, (q, answer) => { $('sy').onclick = () => answer(true) })
    if (ok && await follow(await call('organizer.sort', { items: X, relink: S.relink }))) await sort(el)
  }
}

// ---- what was done
async function history(el) {
  const t = turn, d = await call('organizer.history'); if (!d || t != turn || !el.isConnected) return
  el.innerHTML = `<h1>History</h1><p class="dim">What the organizer changed, newest first. Undo puts everything back where it was. Something removed can come back as long as it is in the ${esc(d.trash)}.</p>` + (d.changes.length ? `<table><tbody>${d.changes.map(c => `<tr class="${c.undone == c.count ? 'off' : ''}"><td class="n" style="width:150px">${esc(c.time)}</td><td><b>${esc(c.title)}</b>${c.undone ? ` <span class="dim">${c.undone == c.count ? 'undone' : c.undone + ' of ' + c.count + ' undone'}</span>` : ''}<details><summary class="dim">${plural(c.count, 'item')}</summary><div class="path">${c.names.map(esc).join('<br>')}${c.count > c.names.length ? `<br>and ${c.count - c.names.length} more` : ''}</div></details></td><td style="width:1px">${c.undone < c.count ? `<button data-u="${esc(c.op)}">Undo</button>` : ''}</td></tr>`).join('')}</tbody></table>` : '<div class="empty">Nothing was changed yet.</div>')
  el.onclick = async e => { const u = e.target.dataset.u; if (u) { e.target.disabled = true; await follow(await call('organizer.undo', { op: u })); await history(el) } }
}
