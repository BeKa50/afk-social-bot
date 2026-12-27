// Verschlüsselung, passend zu app_anbindung.py
const enc = new TextEncoder(), dec = new TextDecoder()
const zuB64 = b => { let s = ''; for (const x of b) s += String.fromCharCode(x); return btoa(s) }
const vonB64 = t => Uint8Array.from(atob(t), c => c.charCodeAt(0))
const strom = async (daten, s) => new Uint8Array(await new Response(new Blob([daten]).stream().pipeThrough(s)).arrayBuffer())

export async function schluesselAus(zugang) {
  const roh = await crypto.subtle.importKey('raw', enc.encode(zugang), 'HKDF', false, ['deriveKey'])
  return crypto.subtle.deriveKey({ name: 'HKDF', hash: 'SHA-256', salt: enc.encode('afk-app-v1'), info: enc.encode('daten') },
    roh, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt'])
}
export async function packen(k, art, daten) {
  const roh = await strom(enc.encode(JSON.stringify(daten)), new CompressionStream('deflate'))
  const iv = crypto.getRandomValues(new Uint8Array(12))
  const zu = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv, additionalData: enc.encode(art) }, k, roh))
  const alles = new Uint8Array(12 + zu.length)
  alles.set(iv); alles.set(zu, 12)
  return 'afk1:' + zuB64(alles)
}
export async function oeffnen(k, art, text) {
  const m = /afk1:([A-Za-z0-9+/=]+)/.exec(text || '')
  if (!m) return null
  const b = vonB64(m[1])
  const roh = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: b.slice(0, 12), additionalData: enc.encode(art) }, k, b.slice(12))
  return JSON.parse(dec.decode(await strom(roh, new DecompressionStream('deflate'))))
}
