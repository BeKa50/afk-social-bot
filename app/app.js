import { schluesselAus, packen, oeffnen } from './tresor.js'

const REPO = 'BeKa50/afk-social-bot', MARKE = 'afk-app', TAGS = '#afk_automobile #autohaus #straubing'
const $ = s => document.querySelector(s)
const esc = t => String(t ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`)
const url = u => /^https:\/\//.test(u || '') ? esc(u) : ''
const lesen = (k, sonst) => { try { return JSON.parse(localStorage.getItem('afk_' + k)) ?? sonst } catch { return sonst } }
const merken = (k, v) => localStorage.setItem('afk_' + k, JSON.stringify(v))
const uuid = () => crypto.randomUUID()
// Beitragsnummer, "folgt" (wird nachgeholt), "" (nicht dort) oder true (Stand eines älteren Bots)
const fbLink = f => f === true || f == null ? '' : /^[0-9_]+$/.test(f) ? `<br><a href="https://www.facebook.com/${f}" target="_blank" rel="noopener">Auf Facebook ansehen</a>` : `<br><span class="sub">${f === 'folgt' ? 'Facebook folgt noch' : 'Nicht auf Facebook'}</span>`
const alsApp = navigator.standalone === true || matchMedia('(display-mode: standalone)').matches
const iphone = /iPhone|iPad/.test(navigator.userAgent)

let zugang = lesen('zugang', ''), name = lesen('name', ''), geraet = lesen('geraet', '') || uuid()
let k = null, fach = null, stand = lesen('stand', null), offline = '', warten = lesen('warten', [])
let s = { tab: 'start', skript: null, edit: null, entwurf: null, wahl: {} }, sheet = null, wahl = null, timer, bilder = {}
merken('geraet', geraet)

// ---------- Verbindung ----------
async function gh(pfad, art = 'GET', daten) {
  const r = await fetch(`https://api.github.com/repos/${REPO}/${pfad}`, {
    method: art, cache: 'no-store', body: daten && JSON.stringify(daten),
    headers: { Authorization: `Bearer ${zugang}`, Accept: 'application/vnd.github+json' } })
  if (!r.ok) throw Object.assign(new Error('GitHub ' + r.status), { status: r.status })
  return r.json()
}
async function holen() {
  if (!zugang) return
  try {
    k ??= await schluesselAus(zugang)
    if (!fach) {
      const liste = await gh(`issues?labels=${MARKE}&state=all&per_page=5`)
      fach = liste[0]?.number
    }
    if (!fach) throw Object.assign(new Error(), { text: 'Der Bot hat sich noch nicht gemeldet. Das passiert bei seinem nächsten Lauf.' })
    const neu = await oeffnen(k, 'stand', (await gh('issues/' + fach)).body)
    if (!neu) throw Object.assign(new Error(), { text: 'Der Bot richtet sich gerade ein.' })
    offline = ''
    const gleich = stand && stand.zeit === neu.zeit
    stand = neu; merken('stand', stand)
    if (quittieren() || !gleich) zeichnen(); else symbol()
  } catch (f) {
    if (f.status === 404) fach = null
    const vorher = offline
    offline = f.text || (f.status === 401 ? 'Der Zugang gilt nicht mehr. Bitte in den Einstellungen neu eintragen.'
      : f.name === 'OperationError' ? 'Der Zugang passt noch nicht zum Bot. Nach seinem nächsten Lauf geht es weiter.'
      : 'Gerade keine Verbindung. Du siehst den letzten Stand.')
    if (offline !== vorher || !stand) zeichnen()
  }
}
function quittieren() {
  const q = stand?.privat?.quittungen || {}, jetzt = Date.now() / 1000
  let neu = false
  warten = warten.filter(w => {
    const a = q[w.id]
    if (a && a.stand !== 'läuft') { neu = true; toast(a.text || (a.stand === 'fertig' ? 'Erledigt.' : 'Das hat nicht geklappt.')); return false }
    if (a) { if (!w.laeuft) neu = w.laeuft = true }
    if (jetzt - w.zeit > (a ? 5400 : 2700)) { neu = true; toast(`Keine Antwort vom Bot: ${w.titel}. Bitte prüfen, ob es geklappt hat.`); return false }
    return true
  })
  merken('warten', warten)
  return neu
}
async function auftrag(art, titel, daten = {}) {
  const a = { id: uuid(), zeit: Math.floor(Date.now() / 1000), wer: name, art, ...daten }
  const w = { id: a.id, zeit: a.zeit, titel, ziel: daten.ziel || daten.nr || '', wann: art === 'planen' ? `${daten.tag}T${String(daten.stunde).padStart(2, '0')}` : '' }
  warten.push(w); merken('warten', warten); zeichnen()
  try {
    k ??= await schluesselAus(zugang)
    if (!fach) await holen()
    if (!fach) throw new Error()
    await gh(`issues/${fach}/comments`, 'POST', { body: await packen(k, 'auftrag', a) })
    planHolen(); return true
  } catch (f) {
    warten = warten.filter(x => x.id !== a.id); merken('warten', warten); zeichnen()
    toast(f.status === 403 || f.status === 401 ? 'Der Zugang darf das nicht. Bitte den Schlüssel prüfen.' : 'Nicht gesendet. Bitte Verbindung prüfen und noch einmal tippen.')
    return false
  }
}
function planHolen() {
  clearTimeout(timer)
  if (document.hidden) return
  timer = setTimeout(async () => { await holen(); planHolen() }, warten.length ? 5000 : 30000)
}
// Welche Variante gerade angetippt ist. Der Bot erfährt es erst mit der Freigabe.
const gewaehlt = p => p.varianten?.length ? Math.min(s.wahl[p.id] ?? p.wahl ?? 0, p.varianten.length - 1) : null
const archiv = () => stand.archiv || []
const vorschlagVon = id => [...stand.offen, ...archiv()].find(o => o.id === id)
const variante = id => { const p = vorschlagVon(id), n = p && gewaehlt(p); return n == null ? {} : { variante: n } }
const laeuft = ziel => warten.find(w => w.ziel && w.ziel === ziel)
// Rote Zahl am App-Symbol: Vorschläge, die noch auf eine Freigabe warten
const symbol = () => { const n = zugang && stand ? stand.offen.filter(p => !p.geplant && !laeuft(p.id)).length : 0; navigator.setAppBadge?.(n).catch(() => {}) }

// ---------- Mitteilungen ----------
const pushGeht = () => 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window
async function pushAn() {
  if (!stand?.push) return toast('Das geht, sobald der Bot verbunden ist.')
  const ok = await Notification.requestPermission()
  if (ok !== 'granted') return toast('Mitteilungen sind nicht erlaubt. Das änderst du in den iPhone-Einstellungen unter Mitteilungen, AFK.')
  try {
    const r = await navigator.serviceWorker.ready, alt = await r.pushManager.getSubscription()
    if (alt && lesen('push', '') !== stand.push) await alt.unsubscribe()
    const key = Uint8Array.from(atob(stand.push.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0))
    const abo = await r.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key })
    if (await auftrag('geraet', 'Mitteilungen einschalten', { geraet, abo: abo.toJSON() })) merken('push', stand.push)
  } catch { toast('Mitteilungen konnten nicht eingeschaltet werden.') }
  zeichnen()
}
const pushIst = () => !!stand?.privat?.geraete?.some(g => g.id === geraet)

// ---------- Anzeige ----------
const ico = { start: 'M4 11l8-7 8 7v9H4zM10 20v-6h4v6', plan: 'M4 6h16v14H4zM4 10h16M8 3v4M16 3v4', reels: 'M4 5h16v14H4zM10 9l5 3-5 3z', zahlen: 'M5 20v-7M12 20V5M19 20v-10' }
const tabs = { start: 'Start', plan: 'Plan', reels: 'Drehbücher', zahlen: 'Zahlen' }
const zahl = n => Number(n || 0).toLocaleString('de-DE')
const datei = b => `https://raw.githubusercontent.com/${stand.repo || REPO}/${stand.zweig || 'main'}/${b}`
const heute = (plus = 0) => { const d = new Date(); d.setDate(d.getDate() + plus); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}` }
const tag = t => t === heute() ? 'Heute' : t === heute(1) ? 'Morgen' : new Date(t + 'T12:00').toLocaleDateString('de-DE', { weekday: 'short', day: 'numeric', month: 'numeric' })
const uhr = z => { const d = new Date(z * 1000), t = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; return `${tag(t)}, ${d.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' })} Uhr` }
// Reels liegen neben der App: Von GitHub kommen sie nur als Download, und den spielt das iPhone nicht ab
const reel = v => 'reels/' + encodeURIComponent(String(v).split('/').pop())
const zeiten = () => [[0, 12], [0, 19], [1, 12], [1, 19]].filter(([d, z]) => d || z > new Date().getHours()).slice(0, 3)
// Was fast zur selben Zeit schon online geht, auch wenn der Bot die Freigabe noch nicht bearbeitet hat
const belegt = (t, z, id) => {
  const nah = w => w && w.slice(0, 10) === t && Math.abs(+w.slice(11, 13) - z) < 2
  const p = [...stand.offen, ...archiv()].find(o => o.id !== id && (nah(warten.find(w => w.ziel === o.id && w.wann)?.wann) || (nah(o.geplant) && !warten.some(w => w.ziel === o.id && w.wann))))
  return p?.name || ''
}
const naechste = id => [0, 1, 2, 3, 4, 5, 6].flatMap(d => [[d, 12], [d, 19]]).filter(([d, z]) => d || z > new Date().getHours()).find(([d, z]) => !belegt(heute(d), z, id)) || zeiten()[0]
const wann = d => d < 2 ? ['heute', 'morgen'][d] : tag(heute(d))
const foto = u => url(u) ? `<img src="${url(u)}" alt="" loading="lazy">` : ''
const lauf = w => `<div class="lauf" role="status"><b>${esc(w.titel)}</b><p class="sub">${w.laeuft ? 'Der Bot arbeitet daran.' : 'Der Bot startet, das dauert meist ein paar Minuten.'} Du kannst die App schließen.</p></div>`

const textVon = id => { const p = stand.offen.find(o => o.id === id), n = p && gewaehlt(p); return n == null ? p?.text ?? '' : p.varianten[n].text }
function vorschlag(p) {
  const w = laeuft(p.id), [d, z] = naechste(p.id)
  const n = gewaehlt(p), va = n == null ? null : p.varianten[n], liste = va ? [va.bild, ...p.bilder.slice(1)] : p.bilder
  const auswahl = va && p.varianten.length > 1 ? `<div class="ab" role="group" aria-label="Titelbild wählen">${p.varianten.map((x, i) => `<button data-do="variante" data-i="${esc(p.id)}" data-n="${i}" aria-pressed="${i === n}"><b>${'AB'[i]}</b> ${esc(x.name)}</button>`).join('')}</div>` : ''
  const medien = p.video ? `<video src="${esc(reel(p.video))}" poster="${p.bilder[0] ? esc(datei(p.bilder[0])) : url(p.foto)}" controls playsinline preload="metadata"></video>`
    : `<div class="pics">${liste.map((b, i) => `<img src="${esc(datei(b))}" alt="${esc(p.name)}, Bild ${i + 1}" loading="lazy">`).join('')}</div>`
  const inhalt = s.edit === p.id
    ? `<label class="sub" for="cap">Werbetext</label><textarea id="cap"></textarea><p class="sub" style="margin-bottom:12px">Preis, Verbrauch und Finanzierung sind Pflichtangaben und bleiben automatisch stehen.</p><div class="row"><button class="go" data-do="save" data-i="${esc(p.id)}">Text übernehmen</button><button class="alt" data-do="noedit">Abbrechen</button></div>`
    : `<p class="txt">${esc(va ? va.text : p.text)}</p><details><summary>Ganzen Beitragstext zeigen</summary><p>${esc(p.rest)}</p></details>` + (w ? lauf(w)
      : `<div class="row"><button class="go" style="flex:1 0 100%" data-do="planen" data-i="${esc(p.id)}" data-tag="${heute(d)}" data-std="${z}">Freigeben für ${wann(d)}, ${z} Uhr</button><button class="alt" data-do="zeit" data-i="${esc(p.id)}">Andere Zeit</button><button class="alt" data-do="edit" data-i="${esc(p.id)}">Text ändern</button><button class="alt" data-do="frage" data-art="ablehnen" data-i="${esc(p.id)}">Ablehnen</button>${va ? `<button class="alt" data-do="stile" data-i="${esc(p.id)}">Andere Titelbilder</button>` : ''}${p.video || p.duell ? `<button class="alt" data-do="reelstil" data-i="${esc(p.id)}">${!p.duell ? 'Anderer Reel-Stil' : p.video ? 'Als Bilder' : 'Als Reel'}</button>` : ''}</div>`)
  return `<article class="post">${w ? '' : auswahl}<div class="pic">${medien}<span class="tag">${p.video ? 'Reel' + (p.reelstil ? ': ' + esc(p.reelstil) : '') : p.bilder.length + ' Bilder'}</span></div><div><b>${esc(p.name)}</b><p class="price">${esc(p.preis)}</p>${inhalt}</div></article>`
}
function analyse() {
  const a = stand.analyst; if (!a) return ''
  const mal = f => f.toLocaleString('de-DE', { maximumFractionDigits: 1 }) + '-mal'
  return `<h2>Das hat der Analyst gelernt</h2><p class="sub">So viele Reaktionen bekommen diese Beiträge, verglichen mit dem Üblichen bei ${a.konten} Konten. Er schaut jeden Tag nach.</p>`
    + (a.muster.length ? `<ul class="list" style="margin-top:10px">${a.muster.map(m => `<li><div>${esc(m.name)}<br><span class="sub">${m.anzahl} Beiträge</span></div><span class="kind">${m.faktor >= 1.15 ? mal(m.faktor) + ' so viel' : m.faktor <= .87 ? Math.round((1 - m.faktor) * 100) + ' % weniger' : 'wie üblich'}</span></li>`).join('')}</ul>` : '<p class="note">Er sammelt noch. Nach ein paar Tagen steht hier, was gut läuft.</p>')
    + (a.oefter.length ? `<p class="note">Schlägt er dir gerade öfter vor: ${a.oefter.map(esc).join(', ')}</p>` : '') + (a.seltener.length ? `<p class="note">Gerade seltener: ${a.seltener.map(esc).join(', ')}</p>` : '')
    + (a.ideen.length ? `<h2>Beiträge, die herausstechen</h2><ul class="list">${a.ideen.map(e => `<li><div><a href="${url(e.link)}" target="_blank" rel="noopener">${esc(e.titel)}</a><br><span class="sub">@${esc(e.konto)}, ${mal(e.faktor)} so viele Reaktionen wie üblich${e.neu ? ', passt zu keinem unserer Stile' : ''}</span></div></li>`).join('')}</ul>` : '')
}
const V = {
  start() {
    const offen = stand.offen.filter(p => !p.geplant), n = offen.length, frei = warten.filter(w => !stand.offen.some(p => p.id === w.ziel && !p.geplant))
    const mitteilung = pushGeht() && !pushIst() ? `<div class="empty"><p style="margin-bottom:12px">Soll dir die App Bescheid geben, wenn ein Vorschlag da ist?</p><button class="go" data-do="push" style="width:100%">Mitteilungen einschalten</button></div>` : ''
    return `<h1>${n ? (n === 1 ? 'Ein Vorschlag wartet auf dich' : n + ' Vorschläge warten auf dich') : 'Alles erledigt'}</h1>`
      + (stand.verbunden ? '' : '<div class="lauf schlecht"><b>Instagram ist nicht verbunden</b><p class="sub">Bis der Instagram-Schlüssel erneuert ist, kann nichts gepostet werden.</p></div>')
      + mitteilung + frei.map(lauf).join('')
      + (stand.alte.length ? `<h2>Noch online</h2><p class="sub">Verkauft, reserviert oder durch einen neuen Beitrag ersetzt.</p><ul class="list">${stand.alte.map(a => `<li style="flex-wrap:wrap"><div>${esc(a.nr)}<br><a href="${url(a.link)}" target="_blank" rel="noopener">Beitrag ansehen</a></div>${laeuft(a.id) ? '<span class="kind">Läuft</span>' : `${stand.loeschbar ? `<button class="weg" data-do="frage" data-art="loeschen" data-i="${esc(a.id)}">Löschen</button>` : ''}<button class="alt" data-do="abhaken" data-i="${esc(a.id)}">Erledigt</button>`}</li>`).join('')}</ul>` : '')
      + (offen.map(vorschlag).join('') || '<div class="empty"><p>Der nächste Vorschlag kommt von allein. Du kannst auch selbst ein Fahrzeug auswählen.</p></div>')
      + `<h2>Dem Bot etwas sagen</h2><div class="ask">${[['autos', 'Fahrzeug posten', 'Als Beitrag oder Reel'], ['duell', 'Duell vorschlagen', 'Mehrere Autos im Vergleich'], ['whatsapp', 'WhatsApp', 'Bild und Link teilen'], ['bericht', 'Bericht holen', 'Branche und eigene Zahlen'], ['skripte', 'Drehbücher', stand.skripte.length + ' Ideen zum Drehen']].map(([d, t, u]) => `<button data-do="${d}">${t}<small>${u}</small></button>`).join('')}</div>`
      + (stand.privat.meldungen.length ? `<h2>Zuletzt passiert</h2><ul class="list">${stand.privat.meldungen.slice(0, 6).map(m => `<li><div><span class="sub">${uhr(m.zeit)}${m.wer ? ', ' + esc(m.wer) : ''}</span><br><span style="white-space:pre-line">${esc(m.text)}</span></div></li>`).join('')}</ul>` : '')
  },
  plan() {
    const fest = stand.offen.filter(p => p.geplant).sort((a, b) => a.geplant < b.geplant ? -1 : 1)
    return `<h1>Was als Nächstes online geht</h1><ul class="list" style="margin-top:18px">${fest.map(p => `<li style="flex-wrap:wrap"><span class="when">${esc(tag(p.geplant.slice(0, 10)))}<small>${esc(p.geplant.slice(11, 13))} Uhr</small></span>${foto(p.foto)}<div>${esc(p.name)}<br><span class="kind">${p.video ? 'Reel' : 'Beitrag'}</span></div>${laeuft(p.id) ? '<span class="kind">Läuft</span>' : `<div class="row" style="flex:1 0 100%"><button class="alt" data-do="zeit" data-i="${esc(p.id)}">Verschieben</button><button class="alt" data-do="raus" data-i="${esc(p.id)}">Aus dem Plan</button></div>`}</li>`).join('') || '<li>Noch nichts freigegeben.</li>'}</ul>
${archiv().length ? `<h2>Für später aufgehoben</h2><p class="sub">Daraus postet der Bot nichts von allein. Hat sich ein Preis geändert, baut er den Beitrag neu und fragt dich vorher.</p><ul class="list" style="margin-top:10px">${archiv().map(p => `<li style="flex-wrap:wrap">${p.bilder[0] ? `<img src="${esc(datei(p.bilder[0]))}" alt="" loading="lazy">` : foto(p.foto)}<div>${esc(p.name)}<br><span class="kind">${p.video ? 'Reel' : 'Beitrag'}${p.da ? '' : ', gerade nicht verfügbar'}</span></div>${laeuft(p.id) ? '<span class="kind">Läuft</span>' : `<div class="row" style="flex:1 0 100%">${p.da ? `<button class="go" data-do="zeit" data-i="${esc(p.id)}">Planen</button><button class="alt" data-do="holen" data-i="${esc(p.id)}">Ansehen und ändern</button>` : ''}<button class="alt" data-do="frage" data-art="archiv_weg" data-i="${esc(p.id)}">Ganz ablehnen</button></div>`}</li>`).join('')}</ul>` : ''}
<h2>Kommt voraussichtlich als Vorschlag</h2><p class="sub">Neuzugänge rutschen nach vorn. Ohne deine Freigabe geht nichts online.</p><ul class="list" style="margin-top:10px">${stand.plan.map(p => `<li><span class="when">${esc(tag(p.tag))}<small>${+p.stunde} Uhr</small></span>${foto(p.foto)}<div>${esc(p.name)}<br><span class="kind">${p.reel ? 'Reel' : p.vergleich ? 'Vergleich' : 'Beitrag'}${p.neu ? '' : ', Wiederholung'}</span></div></li>`).join('') || '<li>Gerade ist nichts dran.</li>'}</ul>
<h2>Schon online</h2><ul class="list">${[...stand.online].reverse().map(p => `<li style="flex-wrap:wrap">${foto(p.foto)}<div>${esc(p.name)}<br><a href="${url(p.link)}" target="_blank" rel="noopener">Auf Instagram ansehen</a>${fbLink(p.facebook)}</div>${laeuft(p.id) ? '<span class="kind">Läuft</span>' : stand.loeschbar ? `<button class="weg" data-do="frage" data-art="loeschen" data-i="${esc(p.id)}">Löschen</button>` : ''}</li>`).join('') || '<li>Gerade nichts.</li>'}</ul>`
  },
  reels() {
    const x = stand.skripte.find(e => e.titel === s.skript), da = stand.privat.gedreht
    if (!x) {
      const liste = [...stand.skripte].sort((a, b) => stand.ideen.includes(b.titel) - stand.ideen.includes(a.titel))
      return `<h1>${liste.length} Reels zum Selberdrehen</h1><p class="sub" style="margin-top:8px">Handy hochkant, 10 bis 15 Sekunden, fertig.</p><ul class="list" style="margin-top:16px">${liste.map(e => `<li><button class="full" data-do="auf" data-i="${esc(e.titel)}"><b>${esc(e.titel)}</b><br><span class="sub">${esc(e.wer)}</span></button><span class="kind">${da.includes(e.titel) ? 'Gedreht' : stand.ideen.includes(e.titel) ? 'Passt gerade' : ''}</span></li>`).join('')}</ul>`
    }
    return `<button class="alt" data-do="skripte">Alle Drehbücher</button><h1 style="margin-top:18px">${esc(x.titel)}</h1><p class="sub" style="margin-top:8px">${esc(x.wer)}</p><p class="hook">${esc(x.hook)}</p><p class="sub" style="margin-bottom:12px">Diese Einblendung steht ab der ersten Sekunde.</p>${x.szenen.map(z => { const i = z.indexOf(': '); return `<div class="scene"><b>${esc(z.slice(0, i))}</b><p>${esc(z.slice(i + 2))}</p></div>` }).join('')}
${x.beispiel ? `<h2>So sieht so etwas aus</h2><p>${esc(x.beispiel.zeigt)}</p><div class="row" style="margin-top:12px"><a class="knopf go" href="${url(x.beispiel.link)}" target="_blank" rel="noopener">Beispiel ansehen</a><a class="knopf alt" href="${url(x.beispiel.mehr)}" target="_blank" rel="noopener">Mehr davon</a></div><h2>So drehst du es</h2><ol class="dreh">${x.beispiel.dreh.map(t => `<li>${esc(t)}</li>`).join('')}</ol>` : ''}
<h2>Text unter dem Reel</h2><p style="margin-bottom:14px">${esc(x.text)}</p><div class="row"><button class="go" data-do="copy">Text kopieren</button>${laeuft(x.titel) ? '' : `<button class="alt" data-do="gedreht">${da.includes(x.titel) ? 'Doch nicht gedreht' : 'Als gedreht markieren'}</button>`}</div><p class="note">Keine fremden Kennzeichen zeigen und nur Kollegen filmen, die einverstanden sind. Das fertige Video ladet ihr selbst bei Instagram hoch.</p>`
  },
  zahlen() {
    const b = stand.privat.bericht, z = b?.zahlen || {}, l = z.beitraege || [], max = Math.max(1, ...l.map(e => e.aufrufe))
    const kacheln = [['reach', 'Personen erreicht in 7 Tagen'], ['follower', 'Follower'], ['profile_links_taps', 'Klicks auf Kontakt'], ['weiter', 'Weiterleitungen']].filter(([f]) => z[f] != null)
    return `<h1>So läuft es bei euch</h1><p class="sub" style="margin-top:8px">${b ? 'Bericht: ' + uhr(b.zeit) : 'Noch kein Bericht. Er kommt jeden Montag von allein.'}</p>`
      + (kacheln.length ? `<div class="big">${kacheln.map(([f, t]) => `<div><b>${zahl(z[f])}</b><span class="sub">${t}${f === 'follower' && z.neu != null ? `, ${z.neu >= 0 ? '+' : ''}${z.neu} seit dem letzten Bericht` : ''}</span></div>`).join('')}</div>` : '')
      + (l.length ? `<h2>Aufrufe je Beitrag</h2>${l.map((e, i) => `<div class="bar ${i ? '' : 'top'}"><span><a href="${url(e.link)}" target="_blank" rel="noopener">${esc(e.titel)}</a><b>${zahl(e.aufrufe)}</b></span><i style="width:${Math.round(e.aufrufe / max * 100)}%"></i></div>`).join('')}` : '')
      + (z.branche?.length ? `<h2>Das zieht gerade in der Branche</h2><ul class="list">${z.branche.map(e => `<li><div><a href="${url(e.link)}" target="_blank" rel="noopener">${esc(e.titel)}</a><br><span class="sub">@${esc(e.konto)}, ${zahl(e.aufrufe)} Aufrufe, ${zahl(e.faktor)}-mal so viele wie Follower</span></div></li>`).join('')}</ul>` : '')
      + analyse()
      + (b ? `<details style="margin-top:16px"><summary>Ganzen Bericht lesen</summary><p class="bericht">${b.texte.map(esc).join('\n\n')}</p></details>` : '')
      + `<div class="row" style="margin-top:16px">${warten.some(w => w.ziel === 'bericht') ? lauf(warten.find(w => w.ziel === 'bericht')) : '<button class="go" data-do="bericht">Neuen Bericht holen</button>'}</div>
<h2>Beobachtete Konten</h2><ul class="list">${stand.konten.map(n => `<li><div>@${esc(n)}</div><button class="alt" data-do="kontoweg" data-i="${esc(n)}">Entfernen</button></li>`).join('')}</ul><label class="sub" for="konto">Konto hinzufügen</label><input id="konto" placeholder="@name" autocapitalize="none" autocorrect="off" spellcheck="false" maxlength="31"><button class="alt" style="width:100%" data-do="kontodazu">Hinzufügen</button>`
  }
}
const B = {
  zeit(id) {
    const p = vorschlagVon(id); if (!p) return ''
    const t = zeiten(), voll = t.map(([d, z]) => belegt(heute(d), z, id)), frei = voll.indexOf('')
    return `<h1>Wann soll es online gehen?</h1><p class="sub" style="margin:6px 0 16px">${esc(p.name)}</p><div class="stapel">${t.map(([d, z], i) => `<button class="${i === frei ? 'go' : 'alt'}" data-do="planen" data-i="${esc(id)}" data-tag="${heute(d)}" data-std="${z}">${d ? 'Morgen' : 'Heute'} um ${z} Uhr${voll[i] ? ' (schon belegt)' : ''}</button>`).join('')}
<details><summary>Anderer Tag oder andere Uhrzeit</summary><label for="wtag">Tag</label><input id="wtag" type="date" min="${heute()}" max="${heute(14)}" value="${heute(1)}"><label for="wstd">Uhrzeit</label><select id="wstd">${Array.from({ length: 12 }, (_, i) => i + 9).map(z => `<option value="${z}" ${z === 19 ? 'selected' : ''}>${z} Uhr</option>`).join('')}</select><button class="alt" style="width:100%" data-do="planen" data-i="${esc(id)}">Zu dieser Zeit posten</button></details>
<button class="alt" data-do="frage" data-art="posten" data-i="${esc(id)}">Sofort posten</button><button data-do="zu">Abbrechen</button></div>`
  },
  belegt([id, t, z]) {
    const [d, n] = naechste(id)
    return `<h1>Da ist schon etwas geplant</h1><p style="margin:8px 0 16px">${esc(belegt(t, z, id))} geht fast zur selben Zeit online. Zwei Beiträge kurz hintereinander nehmen sich gegenseitig Reichweite.</p><div class="stapel"><button class="go" data-do="planen" data-i="${esc(id)}" data-tag="${heute(d)}" data-std="${n}">Lieber ${wann(d)} um ${n} Uhr</button><button class="alt" data-do="planen" data-trotz="1" data-i="${esc(id)}" data-tag="${esc(t)}" data-std="${+z}">Trotzdem um ${+z} Uhr</button><button class="alt" data-do="zeit" data-i="${esc(id)}">Andere Zeit</button><button data-do="zu">Abbrechen</button></div>`
  },
  frage([art, id]) {
    const p = [...stand.offen, ...archiv(), ...stand.online, ...stand.alte].find(o => o.id === id); if (!p) return ''
    const nie = p.nr?.includes(' + ') ? 'Genau diese Zusammenstellung kommt dann nicht wieder. Einzeln schlägt der Bot die Autos weiter vor.' : 'Der Bot schlägt dieses Fahrzeug dann nicht mehr von allein vor.'
    if (art === 'ablehnen') return `<h1>Ganz ablehnen oder für später aufheben?</h1><p class="sub" style="margin:6px 0 16px">${esc(p.name || p.nr)}</p><div class="stapel"><button class="go" data-do="ja" data-art="archivieren" data-i="${esc(id)}">Für später aufheben</button><p class="sub">Er liegt dann unter Plan. Von dort kannst du ihn jederzeit planen oder posten.</p><button class="weg" data-do="ja" data-art="ablehnen" data-i="${esc(id)}">Ganz ablehnen</button><p class="sub">${nie}</p><button data-do="zu">Abbrechen</button></div>`
    const [t, u, j] = { archiv_weg: ['Ganz ablehnen?', `Der Beitrag verschwindet aus dem Archiv. ${nie}`, 'Ganz ablehnen'], loeschen: ['Beitrag löschen?', 'Er verschwindet von Instagram und Facebook. Das lässt sich nicht rückgängig machen.', 'Endgültig löschen'], posten: ['Jetzt sofort posten?', 'Der Beitrag geht auf Instagram, als Story und auf Facebook online.', 'Ja, sofort posten'] }[art]
    return `<h1>${t}</h1><p class="sub" style="margin:6px 0 4px">${esc(p.name || p.nr)}</p><p style="margin-bottom:16px">${u}</p><div class="stapel"><button class="${art === 'posten' ? 'go' : 'weg'}" data-do="ja" data-art="${art}" data-i="${esc(id)}">${j}</button>${art === 'posten' ? `<button class="alt" data-do="ja" data-art="posten" data-ohne="1" data-i="${esc(id)}">Sofort, aber ohne Story</button>` : ''}<button data-do="zu">Abbrechen</button></div>`
  },
  autos: () => `<h1>Welches Fahrzeug?</h1><label class="sub" for="suche" style="display:block;margin-top:12px">Name oder Nummer</label><input id="suche" type="search" autocomplete="off"><ul class="list" id="autos"></ul><button class="alt" style="width:100%" data-do="zu">Schließen</button>`,
  whatsapp: () => `<h1>Für WhatsApp</h1><p class="sub" style="margin:6px 0 14px">Bild und Link für Kanal und Status.</p><ul class="list">${stand.privat.whatsapp.map((w, i) => `<li style="flex-wrap:wrap"><img src="${esc(datei(w.bild))}" alt="" data-wa="${i}"><div>${esc(w.name)}${w.geprueft ? '' : '<br><span class="sub">Der Link ist ganz neu, bitte vorher einmal antippen.</span>'}<br><a href="${url(w.link)}" target="_blank" rel="noopener">Link prüfen</a></div><div class="row" style="flex:1 0 100%"><button class="go" data-do="teilen" data-i="${i}">Bild und Link teilen</button><button class="alt" data-do="link" data-i="${i}">Nur Link kopieren</button></div></li>`).join('') || '<li>Das nächste Bild kommt mit dem nächsten Vorschlag.</li>'}</ul><button class="alt" style="width:100%;margin-top:10px" data-do="zu">Schließen</button>`,
  einstellungen: () => `<h1>Einstellungen</h1><p class="sub" style="margin:6px 0 16px">Angemeldet als ${esc(name)}${stand?.zeit ? `. Stand vom Bot: ${uhr(stand.zeit)}` : ''}</p><div class="stapel">${pushGeht() ? (pushIst() ? '<button class="alt" data-do="pushaus">Mitteilungen ausschalten</button>' : '<button class="go" data-do="push">Mitteilungen einschalten</button>') : `<p class="empty" style="margin:0">Mitteilungen gehen nur in der App auf dem Home-Bildschirm, ab iOS 16.4.</p>`}<button class="alt" data-do="handy">Weiteres Handy verbinden</button><button class="alt" data-do="umbenennen">Namen ändern</button><button class="weg" data-do="abmelden">Dieses Handy abmelden</button><button data-do="zu">Schließen</button></div>${stand?.privat?.geraete?.length ? `<p class="note">Mitteilungen bekommen: ${stand.privat.geraete.map(g => esc(g.wer || 'Handy')).join(', ')}</p>` : ''}`,
  handy: () => `<h1>Weiteres Handy verbinden</h1><p style="margin:10px 0">Schicke den Link direkt an deinen Vater oder Bruder. Wer ihn hat, kann die App bedienen. Also nicht in Gruppen teilen.</p><p style="margin-bottom:16px">Der Link wird dort in Safari geöffnet und erklärt den Rest.</p><div class="stapel"><button class="go" data-do="linkteilen">Link teilen</button><button data-do="zu">Schließen</button></div>`
}
function autosZeigen() {
  const q = ($('#suche')?.value || '').toLowerCase().trim(), l = stand.fahrzeuge.filter(a => (a.name + ' ' + a.nr).toLowerCase().includes(q)).slice(0, 30)
  $('#autos').innerHTML = l.map(a => { const offen = stand.offen.some(o => o.nr === a.nr); return `<li style="flex-wrap:wrap">${foto(a.foto)}<div>${esc(a.name)}<br><span class="sub">${esc(a.preis)}, ${esc(a.nr)}</span></div>${offen || laeuft(a.nr) ? `<span class="kind">${offen ? 'Vorschlag offen' : 'Läuft'}</span>` : `<div class="row" style="flex:1 0 100%"><button class="alt" data-do="neu" data-nr="${esc(a.nr)}">Beitrag</button><button class="alt" data-do="neu" data-nr="${esc(a.nr)}" data-reel="1">Reel</button></div>`}</li>` }).join('') || '<li>Kein Fahrzeug gefunden.</li>'
}
function anmelden() {
  if (iphone && !alsApp && zugang) return `<h1>Noch ein Schritt: App ablegen</h1><ol style="margin:16px 0"><li>Tippe unten in Safari auf <b>Teilen</b>.</li><li>Wähle <b>Zum Home-Bildschirm</b> und dann <b>Hinzufügen</b>.</li><li>Öffne die App über das neue Symbol.</li></ol><p class="sub" style="margin-bottom:12px">Falls die App dort nach dem Zugang fragt, kopiere ihn hier und füge ihn dort ein.</p><div class="stapel"><button class="go" data-do="zugangkopieren">Zugang kopieren</button></div>`
  if (!zugang) return `<h1>Willkommen in der AFK App</h1><p style="margin:12px 0 18px">Füge einmal den Zugang ein. Danach bleibt dieses Handy angemeldet.</p><div class="stapel"><button class="go" data-do="einfuegen">Zugang einfügen</button><label class="sub" for="zug">Oder hier von Hand</label><input id="zug" type="password" autocomplete="off" autocapitalize="none"><button class="alt" data-do="zugang">Anmelden</button></div>`
  return `<h1>Wer bist du?</h1><p style="margin:12px 0">Der Name steht dabei, wenn du etwas freigibst.</p><label class="sub" for="nam">Dein Vorname</label><input id="nam" maxlength="30" autocomplete="given-name" value="${esc(name)}"><button class="go" style="width:100%" data-do="name">Weiter</button>`
}
function zeichnen(oben) {
  symbol()
  const m = $('#main'), fertig = zugang && name && !(iphone && !alsApp)
  $('#nav').hidden = $('#ein').hidden = !fertig
  if (s.edit && $('#cap')) s.entwurf = $('#cap').value
  const spielt = m.querySelector('video') && [...m.querySelectorAll('video')].some(v => !v.paused)
  const tippt = ['konto', 'zug', 'nam'].includes(document.activeElement?.id)
  if (!oben && (spielt || tippt)) return  // nicht mitten im Abspielen oder Tippen neu zeichnen
  const hoehe = m.scrollTop
  if (!fertig) m.innerHTML = anmelden()
  else if (!stand) m.innerHTML = `<h1>Gleich geht es los</h1><p style="margin-top:12px">${esc(offline || 'Der Stand wird geladen.')}</p>`
  else m.innerHTML = (offline ? `<div class="lauf schlecht" style="margin:0 0 16px"><p>${esc(offline)}</p></div>` : '') + V[s.tab]()
  m.scrollTop = oben ? 0 : hoehe
  const c = $('#cap'); if (c) c.value = s.entwurf ?? textVon(s.edit)
  $('#nav').innerHTML = Object.entries(tabs).map(([t, n]) => `<button data-tab="${t}" ${t === s.tab ? 'aria-current="page"' : ''}><svg viewBox="0 0 24 24"><path d="${ico[t]}"/></svg>${n}</button>`).join('')
}
function blatt(art, wert) {
  $('.sheet')?.remove(); sheet = art; wahl = wert
  if (!art) return
  const h = B[art](wert); if (!h) return
  const d = document.createElement('div'); d.className = 'sheet'
  d.innerHTML = `<div role="dialog" aria-modal="true">${h}</div>`
  d.onclick = e => { if (e.target === d) blatt() }
  $('.app').append(d)
  if (art === 'autos') { autosZeigen(); $('#suche').oninput = autosZeigen }
  else d.querySelector('button')?.focus({ preventScroll: true })
  if (art === 'whatsapp') stand.privat.whatsapp.forEach(async (w, i) => { try { bilder[i] = new File([await (await fetch(datei(w.bild))).blob()], w.nr.replace('.', '') + '.jpg', { type: 'image/jpeg' }) } catch {} })
}
let tt
function toast(t) { $('.toast')?.remove(); const d = document.createElement('div'); d.className = 'toast'; d.setAttribute('role', 'status'); d.textContent = t; d.onclick = () => d.remove(); $('.app').append(d); clearTimeout(tt); tt = setTimeout(() => d.remove(), 7000) }
const go = t => { s.tab = t; s.edit = s.entwurf = null; blatt(); zeichnen(true) }
async function kopieren(t, ok) { try { await navigator.clipboard.writeText(t); toast(ok) } catch { toast('Kopieren geht hier nicht.') } }
async function zugangSetzen(t) {
  t = (t || '').trim().split('#zugang=').pop().trim()
  if (!/^(github_pat_|ghp_)[A-Za-z0-9_]{30,}$/.test(t)) return toast('Das ist kein gültiger Zugang. Bitte den ganzen Text kopieren.')
  zugang = t; merken('zugang', t); k = fach = null; zeichnen(true); holen()
}
const einladung = () => `${location.origin}${location.pathname}#zugang=${zugang}`

const F = {
  duell() { if (!warten.some(w => w.ziel === 'vergleich')) auftrag('vergleich', 'Duell wird gebaut', { ziel: 'vergleich' }) },
  zu() { blatt() }, zeit(d) { blatt('zeit', d.i) }, frage(d) { blatt('frage', [d.art, d.i]) }, autos() { blatt('autos') }, whatsapp() { blatt('whatsapp') }, handy() { blatt('handy') },
  planen(d) {
    const t = d.tag || $('#wtag').value, z = +(d.std || $('#wstd').value)
    if (!t || new Date(`${t}T${String(z).padStart(2, '0')}:00`) <= new Date()) return toast('Dieser Zeitpunkt ist schon vorbei.')
    if (!d.trotz && belegt(t, z, d.i)) return blatt('belegt', [d.i, t, z])
    blatt(); auftrag('planen', `Einplanen für ${tag(t)}, ${z} Uhr`, { ziel: d.i, tag: t, stunde: z, ...variante(d.i) })
  },
  ja(d) { blatt(); auftrag(d.art, { ablehnen: 'Vorschlag ablehnen', archivieren: 'Für später aufheben', archiv_weg: 'Ganz ablehnen', loeschen: 'Beitrag löschen', posten: 'Beitrag wird gepostet' }[d.art], { ziel: d.i, story: !d.ohne, ...(d.art === 'posten' ? variante(d.i) : {}) }) },
  holen(d) { auftrag('holen', 'Aus dem Archiv holen', { ziel: d.i }) },
  abhaken(d) { auftrag('abhaken', 'Alten Beitrag abhaken', { ziel: d.i }) }, raus(d) { auftrag('raus', 'Aus dem Plan nehmen', { ziel: d.i }) },
  edit(d) { s.edit = d.i; s.entwurf = null; zeichnen(); $('#cap').focus() }, noedit() { $('#cap')?.remove(); s.edit = s.entwurf = null; zeichnen() },
  save(d) { const t = $('#cap').value.trim(); if (!t) return toast('Der Text ist leer.'); $('#cap').remove(); s.edit = s.entwurf = null; auftrag('text', 'Text übernehmen', { ziel: d.i, text: t, ...variante(d.i) }) },
  variante(d) { s.wahl[d.i] = +d.n; if (s.edit === d.i) { $('#cap')?.remove(); s.entwurf = null } zeichnen() },
  async stile(d) { if (await auftrag('stile', 'Andere Titelbilder', { ziel: d.i })) delete s.wahl[d.i] },
  reelstil(d) { const p = vorschlagVon(d.i); auftrag('reelstil', !p?.duell ? 'Anderer Reel-Stil' : p.video ? 'Duell als Bilder' : 'Duell als Reel', { ziel: d.i }) },
  neu(d) { blatt(); auftrag('fahrzeug', `${d.reel ? 'Reel' : 'Beitrag'} zu ${d.nr} wird gebaut`, { nr: d.nr, reel: !!d.reel }) },
  bericht() { if (warten.some(w => w.ziel === 'bericht')) return go('zahlen'); auftrag('bericht', 'Neuer Bericht', { ziel: 'bericht' }) },
  skripte() { s.skript = null; go('reels') }, auf(d) { s.skript = d.i; zeichnen(true) },
  gedreht() { auftrag('gedreht', 'Drehbuch markieren', { ziel: s.skript, titel: s.skript, an: !stand.privat.gedreht.includes(s.skript) }) },
  copy() { kopieren(`${stand.skripte.find(x => x.titel === s.skript).text}\n${TAGS}`, 'Text kopiert') },
  kontodazu() { const n = $('#konto').value.trim().replace(/^@/, ''); if (!/^[A-Za-z0-9_.]{2,30}$/.test(n)) return toast('Bitte den Instagram-Namen eintragen.'); $('#konto').value = ''; $('#konto').blur(); auftrag('konto', `@${n} beobachten`, { name: n }) },
  kontoweg(d) { auftrag('konto', `@${d.i} entfernen`, { name: d.i, weg: true }) },
  async teilen(d) {
    const w = stand.privat.whatsapp[+d.i], f = bilder[+d.i]
    if (!f || !navigator.canShare?.({ files: [f] })) return kopieren(w.link, 'Das Bild lässt sich hier nicht teilen. Der Link ist kopiert.')
    try { await navigator.share({ files: [f], text: w.link }) } catch {}
  },
  link(d) { kopieren(stand.privat.whatsapp[+d.i].link, 'Link kopiert') },
  push() { blatt(); pushAn() },
  async pushaus() { blatt(); try { await (await (await navigator.serviceWorker.ready).pushManager.getSubscription())?.unsubscribe() } catch {} auftrag('geraet_weg', 'Mitteilungen ausschalten', { geraet }) },
  async linkteilen() { try { await navigator.share({ url: einladung() }) } catch (f) { if (f.name !== 'AbortError') kopieren(einladung(), 'Link kopiert') } },
  zugangkopieren() { kopieren(zugang, 'Zugang kopiert') },
  async einfuegen() { try { zugangSetzen(await navigator.clipboard.readText()) } catch { toast('Bitte unten von Hand einfügen.') } },
  zugang() { zugangSetzen($('#zug').value) },
  name() { const n = $('#nam').value.trim(); if (!n) return toast('Bitte deinen Namen eintragen.'); name = n; merken('name', n); zeichnen(true); holen() },
  umbenennen() { blatt(); name = ''; zeichnen(true) },
  async abmelden() {
    if (pushIst() && !await auftrag('geraet_weg', 'Handy abmelden', { geraet })) return
    try { await (await (await navigator.serviceWorker.ready).pushManager.getSubscription())?.unsubscribe() } catch {}
    for (const x of ['zugang', 'name', 'stand', 'warten', 'push']) localStorage.removeItem('afk_' + x)
    location.replace(location.pathname)
  }
}
document.addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; if (b.id === 'ein') blatt('einstellungen'); else if (b.dataset.tab) { if (b.dataset.tab === 'reels') s.skript = null; go(b.dataset.tab) } else if (b.dataset.do) F[b.dataset.do](b.dataset) })
document.addEventListener('error', e => {  // ein ganz neues Reel braucht etwa eine Minute, bis es bereitliegt
  const v = e.target
  if (v.tagName !== 'VIDEO' || v.dataset.warten) return
  v.dataset.warten = 1
  const t = v.parentElement.querySelector('.tag'); if (t) t.textContent = 'Reel wird geladen'
  setTimeout(() => { if (v.isConnected) { delete v.dataset.warten; if (t) t.textContent = 'Reel'; v.load() } }, 15000)
}, true)
document.addEventListener('keydown', e => { if (e.key === 'Escape') blatt() })
document.addEventListener('visibilitychange', () => { if (!document.hidden) { holen(); planHolen() } else clearTimeout(timer) })
navigator.serviceWorker?.addEventListener('message', e => { if (tabs[e.data?.ziel]) { go(e.data.ziel); holen() } })

const h = location.hash.slice(1)
if (h.startsWith('zugang=')) {
  const t = h.slice(7)
  if (/^(github_pat_|ghp_)[A-Za-z0-9_]{30,}$/.test(t)) { zugang = t; merken('zugang', t) }
  if (alsApp || !iphone) history.replaceState(null, '', location.pathname)  // in Safari bleibt der Zugang in der Adresse, damit das Symbol ihn mitnimmt
} else if (tabs[h]) s.tab = h
if ('serviceWorker' in navigator && location.protocol !== 'file:') navigator.serviceWorker.register('sw.js').catch(() => {})
zeichnen(true)
await holen()
planHolen()
