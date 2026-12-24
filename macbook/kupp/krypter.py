"""AES-GCM med passord. Repoet er offentlig, så database og dashboard lagres kryptert."""
import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

MERKE, RUNDER = b"KUPP1", 600_000


def _nokkel(passord, salt):
    return PBKDF2HMAC(hashes.SHA256(), 32, salt, RUNDER).derive(passord.encode())


def krypter(data: bytes, passord: str) -> bytes:
    if len(passord) < 12:
        raise ValueError("KUPP_PASSORD må ha minst 12 tegn.")
    salt, iv = os.urandom(16), os.urandom(12)
    return MERKE + salt + iv + AESGCM(_nokkel(passord, salt)).encrypt(iv, data, None)


def dekrypter(data: bytes, passord: str) -> bytes:
    if data[:5] != MERKE:
        raise ValueError("Filen er ikke en kryptert kupp-fil.")
    try:
        return AESGCM(_nokkel(passord, data[5:21])).decrypt(data[21:33], data[33:], None)
    except InvalidTag:
        raise ValueError("Feil KUPP_PASSORD, eller filen er skadet.") from None


SIDE = """<!doctype html><html lang="nb"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>Kupp</title>
<style>:root{color-scheme:light dark}body{font:16px system-ui;margin:0}form{max-width:20rem;margin:20vh auto;padding:1rem;display:grid;gap:.7rem}
input,button{font:inherit;padding:.6rem}iframe{border:0;width:100%;height:100vh;display:block}</style>
<form><label for="p">Passord</label><input id="p" type="password" autocomplete="current-password" required autofocus>
<button>Åpne</button><p role="alert"></p></form>
<script>
const d=Uint8Array.from(atob("__DATA__"),c=>c.charCodeAt(0)),f=document.forms[0];
f.onsubmit=async e=>{e.preventDefault();const s=f.querySelector("[role=alert]");s.textContent="Låser opp …";
try{const k=await crypto.subtle.importKey("raw",new TextEncoder().encode(f.p.value),"PBKDF2",false,["deriveKey"]);
const n=await crypto.subtle.deriveKey({name:"PBKDF2",hash:"SHA-256",salt:d.slice(5,21),iterations:__RUNDER__},k,{name:"AES-GCM",length:256},false,["decrypt"]);
const t=new TextDecoder().decode(await crypto.subtle.decrypt({name:"AES-GCM",iv:d.slice(21,33)},n,d.slice(33)));
const i=document.createElement("iframe");i.title="Annonser";i.setAttribute("sandbox","allow-popups allow-popups-to-escape-sandbox");i.srcdoc=t;f.replaceWith(i)}
catch{s.textContent="Feil passord."}};
</script></html>"""


def kryptert_side(html, passord):
    return SIDE.replace("__DATA__", base64.b64encode(krypter(html.encode(), passord)).decode()).replace("__RUNDER__", str(RUNDER))
