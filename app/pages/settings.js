import { $, call, esc, pick, say, state } from './app.js'

const P = {
  blender: ['Blender', 'Makes pictures and USD files. Without it, downloads can still be sorted and copied.'],
  blender_for_dae: ['Blender for .dae files', 'Only for Collada files, which Blender 5 no longer opens. Version 4.5 or older.'],
  seven_zip: ['7-Zip', 'Opens .rar and .7z downloads. Without it, some of those cannot be opened.'],
}
const F = { source: 'Models and originals', textures: 'Textures', geometry: 'USD geometry', material: 'USD materials', converted: 'Renderer copies', backplates: 'Background photos', work: 'Working files' }

const T = { light: 'Light', grey: 'Medium grey', dark: 'Dark' }

/** also used by the first-time setup */
export function programs(el, again) {
  const d = document.createElement('div'); d.className = 'set'; el.append(d)
  const draw = () => {
    if (!state.programs) { d.innerHTML = '<p class="dim" role="status">Looking for Blender and 7-Zip…</p>'; call('programs').then(r => { if (!d.isConnected) return; if (r) draw(); else d.innerHTML = '' }); return }
    d.innerHTML = Object.entries(P).map(([k, [t, why]]) => {
      const x = state.programs[k]
      return `<label for="p_${k}">${t}</label><div><input id="p_${k}" data-k="${k}" value="${esc(x.path)}" placeholder="Not found on this computer"><div class="n ${x.note ? 'warn' : 'dim'}">${esc(x.note || (x.path ? (x.version ? 'Version ' + x.version : 'Installed') + ', ' + (x.own ? 'chosen by you' : 'found automatically') : why))}</div></div>
      <div class="bar" style="margin:0"><button data-k="${k}" data-b="pick">Choose…</button>${x.own ? `<button data-k="${k}" data-b="auto">Find automatically</button>` : ''}</div>`
    }).join('')
    const k = state.packages
    if (k.missing.length) d.innerHTML += `<label for="p_cmd">Python packages</label><div><input id="p_cmd" readonly value="${esc(k.command)}"><div class="n warn" role="status">${esc(k.missing.join(' and '))} ${k.missing.length > 1 ? 'are' : 'is'} missing. Pictures and USD files of models need ${k.missing.length > 1 ? 'them' : 'it'}. Type this line in a terminal, then click Check again.</div></div>
      <div class="bar" style="margin:0"><button data-b="copy">Copy</button><button data-b="check">Check again</button></div>`
  }
  const set = async (k, v) => { if (await call('settings', { change: { [k]: v } })) say(''); draw(); again?.() }
  d.onchange = e => { const k = e.target.dataset.k; if (k) set(k, e.target.value) }
  d.onclick = async e => { const { k, b } = e.target.dataset; if (b == 'auto') set(k, ''); if (b == 'copy') { const i = $('p_cmd'); i.select(); try { await navigator.clipboard.writeText(i.value) } catch { document.execCommand('copy') } say('Copied', true) } if (b == 'check') { await call('programs', { again: true }); draw(); if (state.packages.missing.length) say('Still missing: ' + state.packages.missing.join(' and ')); else say('Installed', true) } if (b == 'pick') { const p = await pick('program', 'Choose ' + P[k][0], state.programs[k].path.replace(/[^\\/]*$/, '')); if (p) set(k, p) } }
  draw()
}

export function settings(el) {
  const s = state.settings
  el.innerHTML = `<h1>Settings</h1><p class="dim">Changes are kept at once.</p><h2>Colours</h2><div class="themes" role="radiogroup" aria-label="Colours">${Object.entries(T).map(([k, t]) => `<label data-theme="${k}"><input type="radio" name="theme" value="${k}"${s.theme == k ? ' checked' : ''}> ${t}</label>`).join('')}</div><h2>Tools</h2><label class="tick"><input type="checkbox" data-tool="catalog"${s.tools.catalog ? ' checked' : ''}> Catalog: browse, search and tag everything in your libraries</label><label class="tick"><input type="checkbox" data-tool="importer"${s.tools.importer ? ' checked' : ''}> Import: turn downloads into finished assets of an organized library</label><label class="tick"><input type="checkbox" data-tool="organizer"${s.tools.organizer ? ' checked' : ''}> Organize: move, rename and remove assets, find and fix problems, sort loose folders</label><h2>Programs</h2><div id="prog"></div>
  <h2>Importing</h2>
  <div class="set"><label for="thr">Threads left free</label><div><input id="thr" type="number" min="0" max="${state.threads - 1}" value="${s.threads_left_free}" style="width:90px"><div class="n dim">This computer has ${state.threads}. The rest are used while pictures and USD files are made.</div></div><span></span>
  <label for="inb">Downloads folder</label><div><input id="inb" value="${esc(s.inbox)}" style="max-width:320px"><div class="n dim">The folder inside a library where you put new downloads</div></div><span></span>
  <label for="rec">After importing</label><div style="padding-top:7px"><label class="tick"><input type="checkbox" id="rec"${s.recycle_download ? ' checked' : ''}> Move the download to the ${esc(state.trash)}</label><div class="n dim">Only downloads that lie in a downloads folder. The Import page starts with this choice; what you tick there counts until the program ends.</div></div><span></span>
  <label for="sta">Categories</label><div style="padding-top:7px"><label class="tick"><input type="checkbox" id="sta"${s.starter_categories ? ' checked' : ''}> Suggest the categories that come with the program</label><div class="n dim">Your own categories are always suggested. Without this, only those are.</div></div><span></span>
  ${state.model ? `<label for="pg">Guess by picture</label><div style="padding-top:7px"><label class="tick"><input type="checkbox" id="pg"${s.picture_guess ? ' checked' : ''}> Compare a model's picture with those in your libraries to suggest its category</label><div class="n dim">Works offline, on this computer</div></div><span></span>` : ''}
  <label for="nop">No pictures for</label><div><input id="nop" value="${esc(s.no_preview_groups.join(', '))}" placeholder="Category/Subcategory, …" style="max-width:320px"><div class="n dim">Assets in these categories are filed without a picture or USD files</div></div><span></span></div>
  <details><summary>Names of texture maps</summary><p class="dim">Used when textures are renamed while importing.</p><div class="names">${Object.entries(s.map_names).map(([k, v]) => `<label><span>${esc(k)}</span><input data-n="${esc(k)}" value="${esc(v)}"></label>`).join('')}</div></details>
  <h2>Folders inside an organized asset</h2><p class="dim">Used for new assets. Folders that exist already are not renamed, and the standard names are still recognized.</p>
  <div class="names">${Object.entries(F).map(([k, t]) => `<label><span>${t}</span><input data-f="${k}" value="${esc(s.folders[k])}"></label>`).join('')}</div>
  <h2>Your data</h2><p class="dim">Settings and the library list are kept apart from the program, in ${esc(state.data)}</p><div class="bar"><button id="dat">Open data folder</button></div><p class="dim">Version ${esc(state.version)}</p>`
  programs($('prog'))
  const set = async change => { if (await call('settings', { change })) say('Saved', true); else { const t = $('say').firstChild.textContent; settings(el); say(t) } }
  el.querySelectorAll('[data-tool]').forEach(i => i.onchange = () => set({ tools: { [i.dataset.tool]: i.checked } }))
  el.querySelectorAll('[name=theme]').forEach(i => i.onchange = () => set({ theme: i.value }))
  $('thr').onchange = e => set({ threads_left_free: parseInt(e.target.value) })
  $('inb').onchange = e => set({ inbox: e.target.value }); $('rec').onchange = e => set({ recycle_download: e.target.checked })
  el.querySelectorAll('[data-f]').forEach(i => i.onchange = () => set({ folders: { [i.dataset.f]: i.value } })); el.querySelectorAll('[data-n]').forEach(i => i.onchange = () => set({ map_names: { [i.dataset.n]: i.value } }))
  $('sta').onchange = e => set({ starter_categories: e.target.checked }); if ($('pg')) $('pg').onchange = e => set({ picture_guess: e.target.checked }); $('nop').onchange = e => set({ no_preview_groups: e.target.value.split(',') }); $('dat').onclick = () => call('open')
}
