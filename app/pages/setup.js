import { $, call, esc, show, state } from './app.js'
import { bind, table } from './libraries.js'
import { programs } from './settings.js'

let step = 1
export function setup(el) {
  const again = () => setup(el)
  if (step == 1) {
    el.innerHTML = `<h1>Where are your assets?</h1><p class="dim">Step 1 of 2. Add one or more folders, on any drive. They can be organized or not; adding a folder changes nothing in it.</p>
    <div class="bar"><button class="${state.libraries.length ? '' : 'go'}" id="add">Add folder…</button></div>${table(state.libraries)}<div class="bar"><button class="far ${state.libraries.length ? 'go' : ''}" id="next">${state.libraries.length ? 'Next' : 'Skip for now'}</button></div>`
    bind(el, again); $('next').onclick = () => { step = 2; again() }
  } else {
    el.innerHTML = `<h1>Programs it can use</h1><p class="dim">Step 2 of 2. These are optional: the program starts without them, and you can add them later.</p><div id="prog"></div>
    <p class="dim" style="margin-top:26px">Your settings are kept in ${esc(state.data)}</p><div class="bar"><button id="back">Back</button><button class="go far" id="done">Finish</button></div>`
    programs($('prog')); $('back').onclick = () => { step = 1; again() }
    $('done').onclick = async () => { if (await call('settings', { change: { ready: true } })) show(state.libraries.length ? 'catalog' : 'libraries') }
  }
}
