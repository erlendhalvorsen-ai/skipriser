"""Statisk dashboard uten JavaScript, sortert etter deal-score."""
import html

from .varsel import kr, modellnavn

STIL = """:root{color-scheme:light dark;--bg:#f6f7f8;--kort:#fff;--tekst:#1b1f23;--dempet:#5c6670;--linje:#dde1e5;--ok:#0b6b46;--obs:#8a5200;--rod:#a8261c}
@media(prefers-color-scheme:dark){:root{--bg:#14171a;--kort:#1d2125;--tekst:#e8eaec;--dempet:#a0a9b2;--linje:#33393f;--ok:#5fd0a0;--obs:#f0b45a;--rod:#ff9086}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tekst);font:16px/1.5 system-ui,sans-serif}
main{max-width:60rem;margin:auto;padding:1.5rem 1rem}h1{font-size:1.5rem;margin:0}h2{font-size:1.1rem;margin:2rem 0 .6rem}
.dempet{color:var(--dempet)}article{background:var(--kort);border:1px solid var(--linje);border-radius:8px;padding:1rem;margin:.7rem 0;display:grid;grid-template-columns:4rem 1fr;gap:1rem}
.score{font-size:1.8rem;font-weight:700;line-height:1.1;font-variant-numeric:tabular-nums}.score small{display:block;font-size:.75rem;font-weight:400;color:var(--dempet)}
h3{margin:0;font-size:1.05rem;overflow-wrap:anywhere}a{color:inherit}p{margin:.25rem 0}.pris{font-weight:700}.ok{color:var(--ok)}.obs{color:var(--obs)}.rod{color:var(--rod)}
td.tall{white-space:nowrap}summary{cursor:pointer;color:var(--dempet);padding:.3rem 0}.rull{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:.9rem}td,th{text-align:left;padding:.3rem .6rem .3rem 0;border-bottom:1px solid var(--linje);vertical-align:top}
.demo{background:#ffe08a;color:#3a2a00;padding:.6rem 1rem;border-radius:8px}"""


def lag(rader, endret, demo=False):
    """rader: [(annonse, vurdering, db-rad, prishistorikk)]"""
    e = lambda x: html.escape(str(x))
    rader = sorted(rader, key=lambda r: -r[1]["score"])
    grupper = [("Kupp", ("kupp",)), ("Mulige kupp: noe må sjekkes", ("mulig kupp",)),
               ("Følger med", ("for lav score", "for lite info")), ("Oppfyller ikke kravene", ("utenfor krav",)),
               ("Utelukket", ("ekskludert",))]
    ut = []
    for tittel, statuser in grupper:
        valgt = [r for r in rader if r[1]["status"] in statuser]
        if not valgt and tittel != "Kupp":
            continue
        ut.append(f"<h2>{tittel} ({len(valgt)})</h2>")
        if not valgt:
            ut.append('<p class="dempet">Ingen akkurat nå.</p>')
        for a, v, rad, hist in valgt:
            sted = a.sted or "sted ikke oppgitt"
            p = [f'<h3><a href="{e(a.url)}" target="_blank" rel="noopener noreferrer">{e(a.tittel or a.finnkode)}</a></h3>',
                 f'<p><span class="pris">{kr(a.pris)}</span>' + (f" (totalt {kr(v['total'])})" if v["total"] != a.pris else "")
                 + f" · {e(modellnavn(a))} · {a.vis('ram')} GB RAM · {a.vis('ssd')} GB SSD · {e(sted)}</p>"]
            if v["grunner"]:
                p.append(f'<p class="rod">{e("; ".join(v["grunner"]))}</p>')
            if v["sjekk"] and not a.utelukk:
                p.append(f'<p class="obs">Sjekk: {e("; ".join(v["sjekk"]))}</p>')
            if v["flagg"]:
                p.append(f'<p class="rod">Røde flagg: {e("; ".join(v["flagg"]))}</p>')
            tab = "".join(f"<tr><td>{e(h['del'])}</td><td class='tall'>{h['poeng']:g} av {h['maks']}</td><td>{e(h['tekst'])}</td></tr>" for h in v["hvorfor"])
            m = v["marked"]
            info = [("Tilstand", a.tilstand), ("Årsmodell", a.arsmodell), ("Tastatur", a.tastatur),
                    ("Annonsepriser (median)", m["annonser"] and f"{kr(m['annonser'])}, {m['annonser_antall']} annonser"),
                    ("Bekreftede salg (median)", m["salg"] and f"{kr(m['salg'])}, {m['salg_antall']} salg"),
                    ("Utledet, ikke oppgitt", "; ".join(a.utledet)), ("Mangler", ", ".join(v["mangler"])),
                    ("Prishistorikk", " → ".join(kr(h["pris"]) for h in hist)), ("Publisert", a.publisert),
                    ("Først sett", rad["forst_sett"][:16].replace("T", " ") + " UTC"), ("Varslet", (rad["varslet_tid"] or "")[:16].replace("T", " ")),
                    ("FINN-kode", a.finnkode)]
            tab2 = "".join(f"<tr><td>{n}</td><td>{e(x or 'ukjent / ingen')}</td></tr>" for n, x in info)
            p.append(f'<details><summary>Hvorfor {v["score"]} poeng</summary><div class="rull"><table>{tab}</table><table>{tab2}</table></div></details>')
            ut.append(f'<article><div class="score">{v["score"]}<small>av 100</small></div><div>{"".join(p)}</div></article>')
    return (f'<!doctype html><html lang="nb"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>MacBook-kupp</title><style>{STIL}</style><main><h1>MacBook-kupp</h1>'
            f'<p class="dempet">Sist endret {e(endret[:16].replace("T", " "))} UTC. Annonsepriser er det selger ber om, ikke det maskinen ble solgt for. Bilder er ikke vurdert.</p>'
            + ('<p class="demo">DEMO: oppdiktede eksempelannonser, ikke ekte.</p>' if demo else "") + "".join(ut) + "</main></html>")
