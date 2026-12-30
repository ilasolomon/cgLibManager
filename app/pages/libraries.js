import { $, call, esc, follow, kinds, pick, say, state } from './app.js'

const entries = l => l.state == 'looking' ? 'counting…' : l.state == 'missing' ? '<span class="warn">folder not found</span>' : l.entries.toLocaleString() + (l.entries == 1 ? ' entry' : ' entries')

export function libraries(el) {
  const L = state.libraries
  el.innerHTML = `<h1>Libraries</h1><p class="dim">Folders this program works with, on any drive. Untick one to leave it out of the catalog. Nothing on this page changes the folders themselves.</p>
  <div class="bar"><button class="go" id="add">Add folder…</button><button id="again">Count again</button><span class="dim far">${L.filter(l => l.on).length} of ${L.length} used</span></div>` + table(L)
  bind(el, () => libraries(el))
  $('again').onclick = async () => { if (await call('count')) libraries(el) }
}

/** also used by the first-time setup */
export function table(L) {
  if (!L.length) return `<div class="empty"><b>No libraries yet</b><p class="dim">Add the folder where you keep your 3D models, textures, HDRIs or scenes. It can be tidy or not: nothing in it is changed.</p></div>`
  return `<table><thead><tr><th style="width:34px"></th><th style="width:21%">Name</th><th style="width:230px">Contents</th><th>Folder</th><th style="width:120px"></th><th style="width:1px"></th></tr></thead><tbody>${L.map(l => `<tr data-id="${esc(l.id)}" class="${l.on ? '' : 'off'}">
  <td><input type="checkbox" data-w="on" aria-label="Use ${esc(l.name)}"${l.on ? ' checked' : ''}></td><td><input data-w="name" aria-label="Name" value="${esc(l.name)}"></td><td><select data-w="kind" aria-label="Contents of ${esc(l.name)}">${kinds(l.kind)}</select></td>
  <td class="path">${esc(l.path)}</td><td class="n">${entries(l)}</td><td><div class="bar">${l.state == 'missing' ? '<button data-w="find">Locate…</button>' : '<button data-w="open">Open</button>'}<button data-w="forget" title="The folder and its files stay as they are">Take off list</button></div></td></tr>`).join('')}</tbody></table>`
}

export function bind(el, again) {
  $('add').onclick = async e => { const b = e.currentTarget; b.disabled = true; const p = await pick('folder', 'Choose a folder with assets'); b.disabled = false; if (p && await choose(p)) again() }
  const t = el.querySelector('table'); follow(refresh)
  function refresh() {        // only the counts, so a name that is being typed is left alone
    if (!t?.isConnected) return
    for (const l of state.libraries) { const r = t.querySelector(`tr[data-id="${CSS.escape(l.id)}"]`); if (r) r.children[4].innerHTML = entries(l) }
    if (state.libraries.some(l => l.state == 'missing' && !t.querySelector(`tr[data-id="${CSS.escape(l.id)}"] [data-w=find]`)) && !t.contains(document.activeElement)) again(); else follow(refresh)
  }
  if (!t) return
  t.onchange = async e => {
    const w = e.target.dataset.w, id = e.target.closest('tr').dataset.id
    const r = await call('change', { id, ...(w == 'on' ? { off: !e.target.checked } : { [w]: e.target.value }) })
    if (r) say(''); again()
  }
  t.onclick = async e => {
    const w = e.target.dataset.w, id = e.target.closest('tr')?.dataset.id, l = state.libraries.find(l => l.id == id)
    if (w == 'open') call('open', { id })
    if (w == 'find') { const path = await pick('folder', 'Where is ' + l.name + ' now?'); if (path && await call('change', { id, path })) { say(''); again() } }
    if (w == 'forget' && confirm(`Take ${l.name} off the list?\n\nIts folder and files stay as they are:\n${l.path}`) && await call('forget', { id })) again()
  }
}

/** a chosen folder: one library, or several inside it */
async function choose(path) {
  say('Looking into ' + path + '…', true); const a = await call('look', { path }); if (!a) return false; say('')
  const free = a.inside.filter(x => !x.why), several = free.length > 0
  if (a.me.why && !several) { say(a.me.why); return false }
  const D = $('ask'), row = (x, on) => `<tr><td style="width:34px"><input type="checkbox" aria-label="${esc(x.folder)}"${x.why ? ' disabled' : ''}${on && !x.why ? ' checked' : ''}></td><td>${esc(x.folder)}${x.why ? `<div class="dim">${esc(x.why)}</div>` : ''}</td><td style="width:34%"><input aria-label="Name" value="${esc(x.name)}"${x.why ? ' disabled' : ''}></td><td style="width:1px"><select aria-label="Contents"${x.why ? ' disabled' : ''}>${kinds(x.kind)}</select></td></tr>`
  // folders called something_lib, or organized ones, are most likely libraries of their own
  let one = !a.me.why && !free.some(x => x.kind != 'any' || /lib(rary)?$/i.test(x.folder))
  const draw = () => {
    const X = one ? [a.me] : a.inside
    D.innerHTML = `<h1>Add ${esc(path)}</h1>${several && !a.me.why ? `<div class="bar" role="radiogroup"><label class="tick"><input type="radio" name="how" value="1"${one ? ' checked' : ''}> This folder is one library</label><label class="tick"><input type="radio" name="how" value=""${one ? '' : ' checked'}> Each folder inside is its own library</label></div>` : ''}
    ${one ? '' : `<div class="bar"><button id="all">Tick all</button><button id="none">Tick none</button></div>`}<div class="list"><table>${X.map(x => row(x, one || x.kind != 'any' || /lib(rary)?$/i.test(x.folder))).join('')}</table></div>
    <p class="dim">“Any folder, shown as it is” lists each folder and file directly inside, and is never changed. “Organized” is for libraries sorted as Category / Subcategory / asset.</p><p class="bad" id="err" role="alert"></p>
    <div class="bar"><button class="go far" id="ok">Add</button><button id="no">Cancel</button></div>`
    D.querySelectorAll('[name=how]').forEach(r => r.onchange = () => { one = !!r.value; draw() })
    for (const [i, v] of [['all', true], ['none', false]]) if ($(i)) $(i).onclick = () => { D.querySelectorAll('.list [type=checkbox]:not(:disabled)').forEach(c => c.checked = v); count() }
    const R = [...D.querySelectorAll('.list tr')], chosen = () => X.map((x, i) => [x, R[i]]).filter(([, r]) => r.querySelector('[type=checkbox]').checked).map(([x, r]) => ({ path: x.path, name: r.querySelector('input[aria-label=Name]').value, kind: r.querySelector('select').value }))
    const count = () => { const n = chosen().length; $('ok').disabled = !n; $('ok').textContent = n > 1 ? `Add ${n} libraries` : 'Add library' }
    D.querySelector('.list').onchange = count; count(); $('no').onclick = () => D.close('')
    $('ok').onclick = async () => { $('ok').disabled = true; const r = await call('add', { libraries: chosen() }); if (r) D.close('added'); else { $('err').textContent = $('say').firstChild.textContent; say(''); count() } }
  }
  draw(); D.returnValue = ''; D.showModal()
  return new Promise(ok => D.addEventListener('close', () => ok(D.returnValue == 'added'), { once: true }))
}
