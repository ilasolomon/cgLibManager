// Who made the program, how, and under which licence.
import { esc, state } from './app.js'

// the logo is that of the company, not of the program, so it stands with the company's name
export function about(el) {
  const s = state
  el.innerHTML = `<h2>${esc(s.name)}</h2><p class="dim">Version ${esc(s.version)}</p>
    <p>Catalogs, imports and organizes 3D models, HDRIs, textures and materials on your own drives.</p>
    <div class="who"><img src="vpl.png" alt="Logo of Virtual Palette Labs Inc." width="72" height="72"><div><p>${esc(s.copyright)}</p><p><a href="mailto:${esc(s.email)}">${esc(s.email)}</a></p></div></div>
    <h3>Made with a coding agent</h3>
    <p>This program was developed with the help of Claude Code, a coding agent by Anthropic. It is not a product of Anthropic, and Anthropic does not endorse or support it.</p>
    <p>It was tested, but like any program it can contain mistakes. Keep a backup of files you cannot replace.</p>
    <p>The program itself does not use Claude. It works without internet and sends nothing about you or your files.</p>
    <h3>Licence</h3>
    <p>Free software under the GNU General Public License, version 3 or later, without any warranty. The full text is in LICENSE.txt in the program folder. "Licences of others.txt" lists the programs of others that come with it.</p>`
}
