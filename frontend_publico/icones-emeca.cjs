// Ícones das telas Django, incluindo os estados criados dinamicamente no navegador.
const fs = require('node:fs')
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')
const lucide = require('lucide-react')

const nomes = `
alert-circle archive arrow-left arrow-right arrow-up-right badge-check
bell-off book-open book-open-check book-x bot briefcase-business
calendar-clock calendar-days calendar-plus calendar-range check check-check
check-circle-2 chevron-down chevron-left chevron-right circle-alert circle-check-big
circle-dot circle-help clipboard-pen-line clock-3 columns-3 contact-round
contact-round-pen database download edit-3 ellipsis ellipsis-vertical
expand external-link eye eye-off file-chart-column file-down
file-pen-line file-spreadsheet file-text file-up file-x files
folder-down folder-open folder-plus folder-sync form forward
gallery-horizontal-end gamepad-2 graduation-cap hand-coins hash headset
heart heart-handshake heart-pulse history house image
images info layout-template link-2 list-ordered lock-keyhole
log-out mail map-pin map-pin-house megaphone menu
message-circle message-circle-more message-square-plus message-square-text messages-square mouse-pointer-click
newspaper notebook-tabs panel-left-close panel-left-open panel-top paperclip
pause-circle pencil pencil-line pencil-ruler phone phone-call
pin play-circle plus power printer qr-code
refresh-cw reply save scan-eye scan-search school
search search-x send server settings-2 shield
shield-alert shield-ban shield-check smartphone smile-plus sparkles
square-pen star table-2 table-properties tags toggle-right
trash-2 triangle-alert trophy type upload user
user-plus user-round user-round-check user-round-x users users-2
users-round x
`.trim().split(/\s+/)

const aliases = { 'contact-round-pen': 'user-round-pen' }
const imagens = {}
for (const nome of nomes) {
  const id = (aliases[nome] || nome).replace(/(?:^|-)(.)/g, (_, c) => c.toUpperCase())
  if (!lucide[id]) throw new Error('Ícone ausente: ' + nome)
  imagens[nome] = renderToStaticMarkup(React.createElement(lucide[id], { 'aria-hidden': true }))
}

// Usar somente os SVGs da versão fixada no lockfile. Dados de usuário não entram no HTML.
function instalar(imagens) {
  const modelos = new Map()
  function createIcons() {
    for (const item of document.querySelectorAll('i[data-lucide]')) {
      const nome = item.dataset.lucide
      if (!Object.hasOwn(imagens, nome)) continue
      if (!modelos.has(nome)) {
        const modelo = document.createElement('template')
        modelo.innerHTML = imagens[nome]
        modelos.set(nome, modelo.content.firstElementChild)
      }
      const svg = modelos.get(nome).cloneNode(true)
      for (const atributo of item.attributes) {
        if (atributo.name === 'class') svg.classList.add(...item.classList)
        else svg.setAttribute(atributo.name, atributo.value)
      }
      item.replaceWith(svg)
    }
  }
  window.lucide = { createIcons }
  document.addEventListener('DOMContentLoaded', createIcons, { once: true })
}

const licenca = fs.readFileSync('node_modules/lucide-react/LICENSE', 'utf8')
fs.mkdirSync('dist/js', { recursive: true })
fs.writeFileSync('dist/js/icones-emeca.js', `/*! ${licenca} */\n(${instalar})(${JSON.stringify(imagens)});\n`)
