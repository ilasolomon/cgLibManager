// Moving, renaming and removing assets: the questions before it and the progress after it. Used by the pages of the catalog and the organizer.
import { $, call, esc, say } from './app.js'

export const plural = (n, one, more = one + 's') => n.toLocaleString() + ' ' + (n == 1 ? one : more)
const wait = ms => new Promise(r => setTimeout(r, ms))

/** a question in the dialog. set(dialog, answer) fills it; answer(value) closes it */
export function ask(html, set, kind = '') {
  return new Promise(done => {
    const d = $('ask'); let v = null
    d.className = 'question ' + kind; d.innerHTML = html
    d.onclick = d.onkeydown = d.onchange = null
    d.onclose = () => {
      if (d.open) return            // this tells of the window that was here before; the browser says it late
      d.onclose = d.onclick = d.oninput = d.onchange = null; d.innerHTML = ''; d.className = ''; done(v)
    }
    const answer = x => { v = x; d.close() }
    d.showModal(); set(d, answer)
    d.querySelectorAll('[data-no]').forEach(b => b.onclick = () => answer(null))
  })
}

/** follow the work that was just started until it is over, then say what came of it. Returns the result */
export async function follow(s, quiet) {
  if (!s) return null
  const job = s.job, d = $('ask')
  let shown = false, n = 0
  while (s && s.busy && s.job == job) {
    if (++n == 3 && !d.open) {
      shown = true; d.className = 'question'
      d.innerHTML = `<h1 id="ft"></h1><p id="fw" class="path"></p><progress id="fp" style="width:100%"></progress><div class="bar"><button class="far" id="fs">Stop</button></div>`
      d.onclose = null; d.oncancel = e => e.preventDefault(); d.showModal()
      $('fs').onclick = e => { e.target.disabled = true; call('organizer.stop') }
    }
    if (shown && $('ft')) { $('ft').textContent = s.busy; $('fw').textContent = s.text; if (s.n) { $('fp').max = s.n; $('fp').value = s.i } }
    await wait(n < 6 ? 120 : 400)
    s = await call('organizer.state')
  }
  if (shown) { d.oncancel = null; d.close(); d.innerHTML = ''; d.className = '' }
  if (!s) return null
  const r = s.result || { text: '', problems: [] }
  if (!quiet) tell(r)
  return r
}

export function tell(r) {
  const undo = r.op ? ['Undo', async () => { say(''); await follow(await call('organizer.undo', { op: r.op })); dispatchEvent(new Event('organized')) }] : null
  if (!r.problems.length) return say(r.text, true, undo)
  const L = r.problems
  if (L.length == 1 && L[0].length < 300) return say([r.text, L[0]].filter(Boolean).join('. '), false, undo)
  ask(`<h1>${esc(r.text || 'Not everything worked')}</h1><div class="list">${L.map(x => `<p class="path">${esc(x)}</p>`).join('')}</div><div class="bar"><button class="go far" data-no>Close</button></div>`, () => { })
}

/** the two menus for a category; returns { get, set } */
export function category(el, groups, now = '') {
  const id = 'c' + Math.random().toString(36).slice(2)
  el.innerHTML = `<div class="two"><input list="${id}" aria-label="Category" placeholder="Category / Subcategory" value="${esc(now)}"><datalist id="${id}"></datalist></div>`
  const i = el.querySelector('input'), l = el.querySelector('datalist')
  const set = G => { l.innerHTML = G.map(g => `<option value="${esc(g)}">`).join('') }
  set(groups)
  return { get: () => i.value.split(/[\\/]/).map(x => x.trim()).filter(Boolean).join('/'), set, field: i }
}

const names = L => L.length < 4 ? L.map(x => x.split('/').at(-1)).join(', ') : plural(L.length, 'asset')

export async function move(ids) {
  const g = await call('organizer.groups', { ids }); if (!g) return null
  if (!g.libraries.length) { say('These assets are of different kinds, so they cannot go to one place together.'); return null }
  const a = await ask(`<h1>Move ${esc(names(ids))}</h1><div class="set"><label for="ml">Library</label><div><select id="ml">${g.libraries.map(l => `<option value="${esc(l.id)}"${l.id == g.now ? ' selected' : ''}>${esc(l.name)}</option>`).join('')}</select></div><span></span>
    <label>Category</label><div><div id="mc"></div><div class="n dim">Type a new name to make a new category</div></div><span></span></div>
    <label class="tick"><input type="checkbox" id="mt" checked> Replace the tags of the old category with those of the new one</label><div id="mp" class="list path" hidden></div>
    <div class="bar"><button class="far" data-no>Cancel</button><button class="go" id="mg" disabled>Move</button></div>`, (d, answer) => {
    const G = () => g.libraries.find(l => l.id == $('ml').value).groups, c = category($('mc'), G())
    let n = 0
    // what will happen is shown before it does
    const look = async () => {
      const k = ++n; $('mg').disabled = true
      if (!c.get()) { $('mp').hidden = true; return }
      await wait(250); if (k != n || !$('mp')) return
      const p = await call('organizer.plan', { ids, lib: $('ml').value, group: c.get() })
      if (k != n || !$('mp')) return
      $('mp').hidden = !p; if (!p) return
      say('')
      const ok = p.items.filter(x => !x.problem)
      $('mp').innerHTML = (p.new ? `<p class="warn">New category: ${esc(p.group)}</p>` : '') + (p.items.some(x => x.far) ? '<p class="dim">To another drive: copied and compared first, then the original goes to the recycle bin.</p>' : '')
        + p.items.slice(0, 200).map(x => `<div>${esc(x.id.split('/').slice(1).join('/'))} → ${x.problem ? `<span class="warn">stays. ${esc(x.problem)}</span>` : esc(x.to)}</div>`).join('') + (p.items.length > 200 ? `<div>and ${p.items.length - 200} more</div>` : '')
      $('mg').disabled = !ok.length; $('mg').textContent = ok.length && ok.length < ids.length ? `Move ${ok.length}` : 'Move'
    }
    $('ml').onchange = () => { c.set(G()); look() }; c.field.oninput = look; c.field.focus()
    c.field.onkeydown = e => { if (e.key == 'Enter' && !$('mg').disabled) $('mg').click() }
    $('mg').onclick = () => answer({ lib: $('ml').value, group: c.get(), tags: $('mt').checked })
  })
  return a && follow(await call('organizer.move', { ids, ...a }))
}

export async function rename(id) {
  const old = id.split('/').at(-1)
  const a = await ask(`<h1>Rename ${esc(old)}</h1><input id="rn" value="${esc(old)}" aria-label="New name"><div class="n dim">Small letters, digits and _</div>
    <label class="tick" style="margin-top:12px"><input type="checkbox" id="rf" checked> Rename the files that carry the name of the asset, too</label><div id="rp" class="list path"></div>
    <p class="dim">Scenes of yours that use this asset look for it under the old name afterwards.</p><div class="bar"><button class="far" data-no>Cancel</button><button class="go" id="rg" disabled>Rename</button></div>`, (d, answer) => {
    let n = 0
    const look = async () => {
      const k = ++n; $('rg').disabled = true; await wait(250); if (k != n || !$('rp')) return
      if (!$('rn').value.trim() || $('rn').value == old) { $('rp').innerHTML = ''; return }
      const p = await call('organizer.plan', { ids: [id], name: $('rn').value, what: 'rename' }); if (!p || k != n || !$('rp')) return
      say(''); const x = p.items[0]
      $('rp').innerHTML = x.problem ? `<span class="warn">${esc(x.problem)}</span>` : `<div>${esc(old)} → ${esc(x.to.split('/').at(-1))}</div>` + ($('rf').checked ? x.files.map(([a, b]) => `<div>${esc(a)} → ${esc(b)}</div>`).join('') : '')
      $('rg').disabled = !!x.problem
    }
    $('rn').oninput = $('rf').onchange = look; $('rn').select(); $('rn').onkeydown = e => { if (e.key == 'Enter' && !$('rg').disabled) $('rg').click() }
    $('rg').onclick = () => answer({ name: $('rn').value, files: $('rf').checked })
  })
  return a && follow(await call('organizer.rename', { id, ...a }))
}

// ---- the right side up
const SIDE = { '': 'As it is', x90: 'Tipped forward', 'x-90': 'Tipped back', x180: 'Upside down', y90: 'On its right side', 'y-90': 'On its left side' }
const FRONT = { z90: 'a quarter to the right', z180: 'half round', z270: 'a quarter to the left' }
/** a turn such as "x90 z180" in words */
export const standing = t => (t || '').split(' ').map(w => SIDE[w] || (FRONT[w] ? 'Turned ' + FRONT[w] : '')).filter(x => x && t).join(', ')

/** pictures of every way a model can stand; the person points at the right one. tool and id: who makes them, and of what. Returns the turn or null */
export function stand(title, tool, id, more = '', first = 'As it is now') {
  return ask(`<h1>${esc(title)}</h1><p class="dim" id="tw" role="status">Blender is making pictures of all sides. This takes about ten seconds; longer for a heavy model, or while the computer is busy with something else.</p><progress id="tp" style="width:100%"></progress><div id="tb" hidden>
    <div class="sides" id="ts" role="radiogroup" aria-label="Which side is up"></div><div class="bar"><span>Front</span><button id="tl" title="All pictures turn on the spot">Turn left</button><button id="tr" title="All pictures turn on the spot">Turn right</button><span class="dim" id="tn"></span></div></div>${more}
    <div class="bar"><button class="far" data-no>Cancel</button><button class="go" id="tg" disabled>Use this</button></div>`, async (d, answer) => {
    const mine = $('ts'), said = $('tw').textContent, window = Math.random().toString(36).slice(2); let r, busy = true        // another window may be open by the time the pictures come
    d.addEventListener('close', () => { if (busy) call(tool + '.enough', { window }) }, { once: true })
    for (;;) {
      r = await call(tool + '.sides', { id, window }); if (!mine.isConnected) return
      if (r?.wait == null) break
      $('tw').textContent = r.wait ? `This is finished first: ${r.wait}. Then the pictures follow by themselves.` : said
      await wait(600); if (!mine.isConnected) return
    }
    busy = false; $('tw').textContent = said
    if (!r?.sheet) { $('tp').hidden = true; $('tw').className = 'warn'; $('tw').textContent = r?.stopped ? 'Stopped, because the pictures of another model were asked for.' : call.why || 'No pictures could be made.'; say(''); return }
    const parts = (r.now || '').split(' '), old = [Math.max(0, r.ups.indexOf(parts.find(p => p && !p.startsWith('z')) || '')), Math.max(0, r.fronts.indexOf(parts.find(p => p.startsWith('z')) || ''))]
    let [up, front] = old
    $('tp').hidden = true; $('tb').hidden = false; $('tw').textContent = 'Which one stands right? Click it. Then turn its front to you if you like.'
    $('ts').innerHTML = r.ups.map((u, i) => `<button role="radio" data-u="${i}"><i></i><span>${u ? SIDE[u] : first}</span></button>`).join('')
    const draw = () => {
      $('ts').querySelectorAll('[data-u]').forEach((b, i) => {
        b.setAttribute('aria-checked', i == up); const s = b.firstChild.style
        s.backgroundImage = `url("${r.sheet}")`; s.backgroundSize = `${r.fronts.length * 100}% ${r.ups.length * 100}%`; s.backgroundPosition = `${front / (r.fronts.length - 1) * 100}% ${i / (r.ups.length - 1) * 100}%`
      })
      $('tn').textContent = front ? FRONT[r.fronts[front]] : ''; $('tg').disabled = up == old[0] && front == old[1]
    }
    const n = r.fronts.length, spin = k => { front = (front + k + n) % n; draw() }
    $('ts').onclick = e => { const b = e.target.closest('[data-u]'); if (b) { up = +b.dataset.u; draw() } }
    $('ts').ondblclick = e => { if (e.target.closest('[data-u]') && !$('tg').disabled) $('tg').click() }
    $('tl').onclick = () => spin(-1); $('tr').onclick = () => spin(1)
    $('tg').onclick = () => answer({ turn: (r.ups[up] + ' ' + r.fronts[front]).trim(), picture: $('tk')?.checked ?? true })
    draw(); $('ts').querySelector('[aria-checked=true]').focus()
  }, 'wide')
}

/** turn assets that are in a library already */
export async function turn(ids) {
  const a = await stand(ids.length > 1 ? `Turn ${plural(ids.length, 'model')}` : 'Turn ' + names(ids), 'organizer', ids[0],
    `${ids.length > 1 ? `<p>The pictures show ${esc(names([ids[0]]))}. All ${ids.length} are turned the same way.</p>` : ''}<label class="tick"><input type="checkbox" id="tk" checked> Make a new picture</label>
    <p class="dim">Turns the USD geometry and corrects the sizes. The source file stays as it is. Scenes of yours that use the model show it turned, too. It can be undone.</p>`)
  return a && follow(await call('organizer.turn', { ids, ...a }))
}

/** asks twice */
export async function remove(ids, run) {
  const p = await call('organizer.plan', { ids, what: 'remove' }); if (!p) return null
  const n = p.items.reduce((s, x) => s + x.files, 0), mb = p.items.reduce((s, x) => s + x.mb, 0)
  const where = p.bin ? `to the ${p.trash}` : 'into the folder _removed of the library, because this drive has no ' + p.trash
  const ok = await ask(`<h1>Remove ${esc(names(ids))}?</h1><p>${plural(n, 'file')}, ${mb.toLocaleString(undefined, { maximumFractionDigits: 1 })} MB. The whole folder${ids.length > 1 ? 's go' : ' goes'} ${esc(where)}.</p>
    <div class="list path">${p.items.slice(0, 200).map(x => `<div>${esc(x.place)}</div>`).join('')}${p.items.length > 200 ? `<div>and ${p.items.length - 200} more</div>` : ''}</div>
    <div class="bar"><button class="far" data-no id="xn">Cancel</button><button id="xy">Remove…</button></div>`, (d, answer) => { $('xn').focus(); $('xy').onclick = () => answer(true) })
  if (!ok) return null
  const sure = await ask(`<h1>Are you sure?</h1><p>${ids.length == 1 ? esc(names(ids)) + ' and all its files leave' : plural(ids.length, 'asset') + ' with all their files leave'} the library.</p>
    <div class="bar"><button class="far" data-no id="xn">No, keep ${ids.length == 1 ? 'it' : 'them'}</button><button class="danger" id="xy">Yes, remove</button></div>`, (d, answer) => { $('xn').focus(); $('xy').onclick = () => answer(true) }, 'small')
  return sure && follow(await (run ? run() : call('organizer.remove', { ids })))
}
