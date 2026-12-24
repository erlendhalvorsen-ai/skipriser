"""Varsler til Telegram, Discord og/eller e-post. Kanalene slås på med miljøvariabler."""
import email.message
import json
import logging
import os
import smtplib
import urllib.error
import urllib.request

log = logging.getLogger("kupp")
TELEGRAM = "https://api.telegram.org"


def kr(n):
    return "ukjent" if n is None else f"{n:,}".replace(",", " ") + " kr"


def modellnavn(a):
    if a.type == "neo":
        return "MacBook Neo"
    return f"MacBook Air {a.chip or '(ukjent chip)'}" + (f" {a.skjerm}\"" if a.skjerm else "")


def lagtekst(a, v, forrige=None):
    """(emne, tekst)"""
    hode = "MULIG KUPP" if v["status"] == "mulig kupp" else "KUPP"
    if forrige:
        hode = "PRISFALL, " + hode
    emne = f"{hode}: {modellnavn(a)}, {kr(v['total'])} (score {v['score']})"
    m = v["marked"]
    l = [emne, "", a.tittel,
         f"RAM: {a.vis('ram')} GB | SSD: {a.vis('ssd')} GB | Årsmodell: {a.arsmodell or '?'}",
         f"Pris: {kr(a.pris)}" + (f" | Totalt med frakt/gebyr: {kr(v['total'])}" if v["total"] != a.pris else "")]
    if forrige:
        l.append(f"Forrige varsel: {kr(forrige)}")
    b = v["besparelse"]
    if m["er_grense"]:
        l.append(f"Antatt besparelse: ukjent, for få lignende annonser ennå. {kr(b)} under prisgrensen din på {kr(m['pris'])}")
    elif m["kilde"]:
        l.append(f"Antatt besparelse: {kr(b) if b > 0 else 'ingen'} mot {kr(m['pris'])} ({m['kilde']})")
    batt = [x for x in (a.batteri and f"{a.batteri} %", a.sykluser is not None and f"{a.sykluser} sykluser") if x]
    l += [f"Tilstand: {a.tilstand or 'ikke oppgitt'} | Batteri: {', '.join(batt) or 'ikke oppgitt'}",
          f"Sted: {a.sted or 'ikke oppgitt'} | Frakt: {({True: 'tilbys', False: 'kun henting', None: 'ikke oppgitt'})[a.frakt]}"]
    if v["sjekk"]:
        l.append("SJEKK FØRST: " + "; ".join(v["sjekk"]))
    if v["flagg"]:
        l.append("RØDE FLAGG: " + "; ".join(v["flagg"]))
    if a.utledet:
        l.append("Utledet, ikke oppgitt: " + "; ".join(a.utledet))
    if v["mangler"]:
        l.append("Mangler: " + ", ".join(v["mangler"]))
    l += ["Bilder er ikke vurdert.", "", a.url]
    return emne, "\n".join(l)


def _post(url, data):
    req = urllib.request.Request(url, json.dumps(data).encode(),
                                 {"Content-Type": "application/json", "User-Agent": "kupp/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        r.read()


def _telegram(emne, tekst):
    e = os.environ
    _post(f"{TELEGRAM}/bot{e['TELEGRAM_TOKEN']}/sendMessage", {"chat_id": e["TELEGRAM_CHAT_ID"], "text": tekst[:4000]})


def _discord(emne, tekst):
    _post(os.environ["DISCORD_WEBHOOK"], {"content": tekst[:1990], "allowed_mentions": {"parse": []}})


def _epost(emne, tekst):
    e = os.environ
    m = email.message.EmailMessage()
    m["Subject"], m["From"], m["To"], m["X-Kupp"] = " ".join(emne.split()), e["EPOST_BRUKER"], e["VARSEL_EPOST"], "varsel"
    m.set_content(tekst)
    with smtplib.SMTP_SSL(e.get("SMTP_SERVER") or "smtp.gmail.com", 465, timeout=30) as s:
        s.login(e["EPOST_BRUKER"], e["EPOST_PASSORD"].replace(" ", ""))
        s.send_message(m)


KANALER = {"telegram": (_telegram, ("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID")),
           "discord": (_discord, ("DISCORD_WEBHOOK",)),
           "epost": (_epost, ("VARSEL_EPOST", "EPOST_BRUKER", "EPOST_PASSORD"))}


def aktive():
    return [n for n, (_, v) in KANALER.items() if all(os.environ.get(x) for x in v)]


def send(emne, tekst):
    """Sender til alle aktive kanaler. Returnerer (antall som lyktes, kanaler som feilet)."""
    ok, feil = 0, []
    for n in aktive():
        try:
            KANALER[n][0](emne, tekst)
            ok += 1
        except (OSError, ValueError, smtplib.SMTPException) as e:   # HTTPError er en OSError
            kode = getattr(e, "code", None) or getattr(e, "smtp_code", "")
            log.error("Varsel via %s feilet: %s %s", n, type(e).__name__, kode)   # aldri hele feilen: kan ha hemmeligheter
            feil.append(n)
    return ok, feil
