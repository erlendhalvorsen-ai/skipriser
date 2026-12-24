"""python -m kupp kjor | demo | analyser FIL | test-varsel | dekrypter"""
import argparse
import datetime
import logging
import os
import pathlib
import sys
import tomllib

from . import analyse, dashboard, krypter, tolk, varsel
from .kilder import Kildefeil, lag_kilde
from .lager import Lager

ROT = pathlib.Path(__file__).resolve().parent.parent
log = logging.getLogger("kupp")


def les_konfig(sti):
    with open(sti, "rb") as f:
        k = tomllib.load(f)
    mangler = [c for c in ("M1", "M2", "M3", "M4", "M5", "NEO") if not isinstance(k["makspris"].get(c), int)]
    if mangler:
        raise ValueError(f"[makspris] mangler heltall for: {', '.join(mangler)}")
    if sum(k["poeng"].values()) != 100:
        raise ValueError("Tallene under [poeng] må bli 100 til sammen.")
    return k


def naa():
    return datetime.datetime.now(datetime.timezone.utc)


def vurder_alle(lager, konf, salg):
    ut = []
    fra = (naa() - datetime.timedelta(days=konf["marked"]["dager"])).isoformat()
    for r in lager.annonser():
        a = tolk.lag_annonse(r["finnkode"], r["tekst"], bool(r["usikker"]))
        a.pris = r["pris"]
        ut.append((a, r))
    ferske = [a for a, r in ut if r["sist_sett"] >= fra]
    return [(a, analyse.vurder(a, ferske, salg, konf), r, lager.historikk(a.finnkode)) for a, r in ut]


def skal_varsles(v, rad, konf):
    k = konf["varsel"]
    if v["status"] != "kupp" and not (v["status"] == "mulig kupp" and k["varsle_ufullstendige"]):
        return False
    if rad["sist_sett"] < (naa() - datetime.timedelta(days=k["maks_alder_dager"])).isoformat():
        return False
    forrige = rad["varslet_pris"]
    if forrige is None:
        return True
    fall = forrige - v["total"]
    return fall >= k["prisfall_kr"] and fall >= forrige * k["prisfall_prosent"] / 100


def kjor(konf, lager, salg):
    """Én runde. Returnerer True hvis alt gikk bra. Loggen er offentlig: bare antall, aldri annonsedata."""
    bra, nye, uleste = True, 0, 0
    egen = os.environ.get("EPOST_BRUKER")
    eposter = []
    try:
        for raa in lag_kilde(konf).hent({"".join(x.split()) for x in lager.kjente_eposter()}):
            try:
                eposter.append(tolk.les_epost(raa, konf["epost"]["avsendere"], egen))
            except tolk.Avvist as e:
                log.info("Hoppet over en e-post: %s", e)
            except Exception as e:       # én ødelagt e-post skal ikke stoppe resten
                log.error("Klarte ikke å tolke en e-post: %s", type(e).__name__)
                lager.lagre_epost(tolk.epost_id(raa), "", [])   # sies fra om én gang, ikke hver kjøring
                bra = False
    except Kildefeil as e:
        log.error("%s", e)
        bra = False
    kjente = lager.kjente_eposter()
    for ep in sorted(eposter, key=lambda x: x.dato):
        if ep.id in kjente:
            continue
        lager.lagre_epost(ep.id, ep.dato, [(tolk.lag_annonse(*r), r[2]) for r in ep.rader])
        nye += 1
        uleste += not ep.rader
    log.info("%d nye e-poster, %d uten gjenkjente annonser", nye, uleste)

    rader = vurder_alle(lager, konf, salg)
    ko = sorted((r for r in rader if skal_varsles(r[1], r[2], konf)), key=lambda r: -r[1]["score"])
    sendt = 0
    if ko and not varsel.aktive():
        log.error("%d annonser skulle vært varslet, men ingen varselkanal er satt opp.", len(ko))
        bra = False
    else:
        for a, v, rad, _ in ko[:konf["varsel"]["maks_per_kjoring"]]:
            ok, feil = varsel.send(*varsel.lagtekst(a, v, rad["varslet_pris"]))
            bra = bra and not feil
            if ok:
                lager.marker_varslet(a.finnkode, v["total"], naa().isoformat(timespec="seconds"))
                sendt += 1
    log.info("%d annonser i lageret, %d varsler sendt", len(rader), sendt)

    if uleste:
        varsel.send("Kupp: FINN-e-post uten gjenkjent annonse",
                    f"{uleste} e-post(er) i mappen «{konf['epost']['mappe']}» hadde ingen FINN-kode jeg kunne lese. "
                    "Se over dem selv. Skjer det med vanlige søkevarsler, har FINN trolig et format tolkeren ikke kjenner.")
    siste, dager = lager.siste_epost(), konf["epost"]["varsle_stille_dager"]
    if siste and dager and siste < (naa() - datetime.timedelta(days=dager)).isoformat() and lager.meta("stille") != siste:
        if varsel.send("Kupp: ingen FINN-varsler i det siste", f"Siste e-post fra FINN kom {siste[:10]}. Sjekk at de lagrede søkene er aktive.")[0]:
            lager.meta("stille", siste)
    return bra


def main(argv=None):
    p = argparse.ArgumentParser(prog="kupp")
    p.add_argument("--config", default=ROT / "config.toml", type=pathlib.Path)
    s = p.add_subparsers(dest="cmd", required=True)
    k = s.add_parser("kjor", help="les e-post, vurder og varsle")
    k.add_argument("--mappe", type=pathlib.Path, default=ROT / "tilstand")
    k.add_argument("--kryptert", action="store_true", help="lagre tilstanden kryptert med KUPP_PASSORD")
    s.add_parser("demo", help="lag demo.html av eksempelannonsene, uten å sende noe")
    an = s.add_parser("analyser", help="vis hva som leses ut av en .eml- eller tekstfil")
    an.add_argument("fil", type=pathlib.Path)
    s.add_parser("test-varsel", help="send en testmelding til alle kanaler")
    d = s.add_parser("dekrypter", help="hent ut databasen")
    d.add_argument("inn", type=pathlib.Path)
    d.add_argument("ut", type=pathlib.Path)
    arg = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s", stream=sys.stdout)
    try:
        return utfor(arg)
    except (ValueError, KeyError, OSError, tolk.Avvist) as e:
        log.error("%s: %s", type(e).__name__, e)
        return 1


def utfor(arg):
    if arg.cmd == "dekrypter":
        arg.ut.write_bytes(krypter.dekrypter(arg.inn.read_bytes(), os.environ["KUPP_PASSORD"]))
        return 0
    if arg.cmd == "test-varsel":
        ok, feil = varsel.send("Kupp: testvarsel", "Kupp: testvarsel. Varslene virker.")
        log.info("Sendt til %d kanal(er). Aktive: %s. Feilet: %s", ok, varsel.aktive(), feil)
        return 0 if ok and not feil else 1
    konf = les_konfig(arg.config)
    salg = analyse.les_salg(arg.config.parent / "salgspriser.csv")
    if arg.cmd == "analyser":
        raa = arg.fil.read_bytes()      # din egen fil, så avsenderen kontrolleres ikke
        rader = tolk.les_epost(raa, [""]).rader \
            if arg.fil.suffix == ".eml" else tolk.fra_tekst(raa.decode("utf-8"))
        print(f"{len(rader)} annonse(r)")
        for r in rader:
            a = tolk.lag_annonse(*r)
            v = analyse.vurder(a, [], salg, konf)
            print("-" * 60, f"Status: {v['status']} {v['grunner']}", varsel.lagtekst(a, v)[1], sep="\n")
        return 0
    if arg.cmd == "demo":
        konf["epost"] |= {"kilde": "fil", "filmappe": ROT / "tests" / "eposter"}
        lager = Lager(":memory:")
        for raa in lag_kilde(konf).hent(set()):
            ep = tolk.les_epost(raa, konf["epost"]["avsendere"], "kjoper@example.com")
            lager.lagre_epost(ep.id, ep.dato, [(tolk.lag_annonse(*r), r[2]) for r in ep.rader])
        ut = ROT / "demo.html"
        ut.write_text(dashboard.lag(vurder_alle(lager, konf, []), naa().isoformat(), demo=True), encoding="utf-8")
        print(f"Skrev {ut}")
        return 0

    # kjor
    arg.mappe.mkdir(parents=True, exist_ok=True)
    db, kfil, pw = arg.mappe / "kupp.db", arg.mappe / "kupp.db.kryptert", os.environ.get("KUPP_PASSORD", "")
    if arg.kryptert:
        if len(pw) < 12:
            raise ValueError("KUPP_PASSORD må ha minst 12 tegn.")
        if kfil.exists():
            db.write_bytes(krypter.dekrypter(kfil.read_bytes(), pw))   # feil passord stopper her, før noe overskrives
    lager = Lager(db)
    try:
        for_ = lager.avtrykk()
        bra = kjor(konf, lager, salg)
        side = arg.mappe / "index.html"
        if lager.avtrykk() != for_ or not side.exists():
            html = dashboard.lag(vurder_alle(lager, konf, salg), naa().isoformat())
            side.write_text(krypter.kryptert_side(html, pw) if arg.kryptert else html, encoding="utf-8")
            if arg.kryptert:
                kfil.write_bytes(krypter.krypter(db.read_bytes(), pw))
    finally:
        lager.db.close()
        if arg.kryptert:
            db.unlink(missing_ok=True)
    return 0 if bra else 1


if __name__ == "__main__":
    sys.exit(main())
