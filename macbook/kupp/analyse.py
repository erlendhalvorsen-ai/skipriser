"""Totalpris, markedssammenligning og deal-score."""
import csv
import datetime
import statistics

HALV = 0.5  # ukjente opplysninger gir halv pott, og listes som manglende


def totalpris(a):
    """(total, merknader). Bare kjente kostnader legges til."""
    if a.pris is None:
        return None, []
    if a.i_omradet:
        return a.pris, []          # kan hentes
    sum_, merk = a.pris, []
    if a.frakt_pris is not None:
        sum_ += a.frakt_pris
    else:
        merk.append("fraktpris")
    if a.gebyr is not None:
        sum_ += a.gebyr
    else:
        merk.append("gebyr for trygg betaling")
    return sum_, merk


def les_salg(sti):
    """Bekreftede salgspriser som du selv har ført inn."""
    if not sti.exists():
        return []
    with open(sti, encoding="utf-8", newline="") as f:
        ut = []
        for i, r in enumerate(csv.DictReader(f), 2):
            try:
                ut.append({"dato": datetime.date.fromisoformat(r["dato"]), "chip": r["chip"].strip().upper(),
                           "ram": int(r["ram"]), "ssd": int(r["ssd"]), "pris": int(r["pris"])})
            except (KeyError, ValueError, TypeError, AttributeError) as e:
                raise ValueError(f"Feil i {sti.name}, linje {i}: {e}") from e
        return ut


def marked(a, andre, salg, konf, idag=None):
    """Referansepris. `kilde` sier alltid hva tallet bygger på."""
    k = konf["marked"]
    fra = (idag or datetime.date.today()) - datetime.timedelta(days=k["dager"])
    faktor = k["tilstand_faktor"]
    egen = faktor.get(a.tilstand, 1.0)
    ut = {"pris": None, "kilde": None, "annonser": None, "annonser_antall": 0, "salg": None, "salg_antall": 0, "er_grense": False}
    lik = [o for o in andre if o.finnkode != a.finnkode and o.chip == a.chip and o.pris and not o.utelukk
           and not o.usikkert and o.ram == a.ram]
    eksakt = [o for o in lik if o.vis("ssd") == a.vis("ssd")]
    for utvalg, navn in ((eksakt, "samme chip, RAM og SSD"), (lik, "samme chip og RAM, ulik SSD")):
        if a.chip and a.ram and len(utvalg) >= k["min_annonser"]:
            ut["annonser"] = round(statistics.median(o.pris / faktor.get(o.tilstand, 1.0) for o in utvalg) * egen)
            ut["annonser_antall"], ut["utvalg"] = len(utvalg), navn
            break
    s = [r["pris"] for r in salg if r["chip"] == a.chip and r["ram"] == a.ram and r["ssd"] == a.ssd and r["dato"] >= fra]
    ut["salg_antall"] = len(s)
    if len(s) >= k["min_salg"]:
        ut["salg"] = round(statistics.median(s))
    if ut["salg"]:
        ut["pris"], ut["kilde"] = ut["salg"], f"median av {len(s)} bekreftede salg"
    elif ut["annonser"]:
        ut["pris"], ut["kilde"] = ut["annonser"], f"median av {ut['annonser_antall']} annonsepriser ({ut['utvalg']})"
    elif a.chip:
        ut["er_grense"] = True
        ut["pris"], ut["kilde"] = konf["makspris"][a.chip], "din prisgrense, ikke en markedspris (for få lignende annonser)"
    return ut


def vurder(a, andre, salg, konf, idag=None):
    """Status, score og begrunnelse for én annonse."""
    p, krav = konf["poeng"], konf["krav"]
    total, ukjent_kost = totalpris(a)
    m = marked(a, andre, salg, konf, idag)
    hvorfor, mangler, flagg = [], [], list(a.flagg)

    def gi(navn, poeng, maks, tekst):
        poeng = max(0, min(maks, poeng))
        hvorfor.append({"del": navn, "poeng": round(poeng, 1), "maks": maks, "tekst": tekst})
        return poeng

    score = 0
    # Pris: 0 poeng ved 115 % av referansen, full pott ved 70 %
    if total is not None and m["pris"]:
        andel = total / m["pris"]
        score += gi("Pris", p["pris"] * (1.15 - andel) / 0.45, p["pris"], f"{andel:.0%} av referansen {m['pris']} kr: {m['kilde']}")
    else:
        andel = None
        score += gi("Pris", 0, p["pris"], "pris eller modell er ukjent")

    hw = {"M1": 4, "M2": 6, "M3": 9, "M4": 10, "M5": 11, "NEO": 4}.get(a.chip, 2)
    hw += {8: 0, 16: 5, 24: 7, 32: 7}.get(a.ram, 2) + (0 if not a.ssd else 0 if a.ssd < 256 else 1 if a.ssd < 512 else 2)
    if a.tastatur == "ikke norsk":
        hw -= 2
    score += gi("Maskinvare", hw / 20 * p["maskinvare"], p["maskinvare"],
                f"{a.chip or 'ukjent chip'}, {a.vis('ram')} GB RAM, {a.vis('ssd')} GB SSD")

    t = {"helt ny": 1.0, "som ny": 0.9, "pent brukt": 0.7, "godt brukt": 0.35}.get(a.tilstand, HALV)
    slitt = any("Riper" in f for f in flagg)
    score += gi("Tilstand", (t - 0.25 * slitt) * p["tilstand"], p["tilstand"],
                (a.tilstand or "ikke oppgitt") + (", merker nevnt" if slitt else ""))

    if a.batteri is None and a.sykluser is None:
        b, bt = HALV, "ikke oppgitt"
    else:
        deler = ([(a.batteri - 75) / 20] if a.batteri is not None else []) + ([1 - a.sykluser / 800] if a.sykluser is not None else [])
        b = sum(max(0, min(1, d)) for d in deler) / len(deler)
        bt = ", ".join(x for x in (a.batteri is not None and f"{a.batteri} % kapasitet",
                                   a.sykluser is not None and f"{a.sykluser} sykluser") if x)
        if a.batteri is not None and a.batteri < 80:
            flagg.append(f"Batterikapasitet {a.batteri} %")
    if "Batteriet bør byttes" in flagg:
        b = 0
    score += gi("Batteri", b * p["batteri"], p["batteri"], bt)

    verdi = {True: 1, None: 0.3, False: 0}
    ja = [n for n, v in (("kvittering", a.kvittering), ("garanti/reklamasjon", a.garanti)) if v]
    score += gi("Dokumentasjon", (0.6 * verdi[a.kvittering] + 0.4 * verdi[a.garanti]) * p["dokumentasjon"],
                p["dokumentasjon"], ", ".join(ja) or "ingen oppgitt")

    if andel is not None and andel < konf["marked"]["mistenkelig_andel"]:
        flagg.append("Mistenkelig lav pris: kan være svindel eller feil")
    utenfor = a.i_omradet is False
    if utenfor and a.frakt is None:
        flagg.append("Utenfor Oslo/Akershus, og frakt er ikke nevnt")
    alvor = sum(1 for f in flagg if f.startswith(("Mistenkelig", "Svindel")))
    minus = 0.6 * alvor + 0.2 * len(a.usikkert) + 0.3 * (utenfor and a.frakt is None)
    score += gi("Risiko", (1 - minus) * p["risiko"], p["risiko"], f"{alvor + len(a.usikkert)} forhold å sjekke")
    if alvor:
        score -= 10 * alvor
        hvorfor.append({"del": "Trekk", "poeng": -10 * alvor, "maks": 0, "tekst": "svindeltegn eller mistenkelig lav pris"})
    score = max(0, round(score))

    for navn, v in (("pris", a.pris), ("chip", a.chip), ("RAM", a.ram), ("SSD", a.ssd), ("skjermstørrelse", a.skjerm),
                    ("batterikapasitet", a.batteri), ("ladesykluser", a.sykluser), ("tilstand", a.tilstand),
                    ("tastatur", a.tastatur), ("sted", a.sted), ("kvittering", a.kvittering), ("garanti", a.garanti),
                    ("publisert", a.publisert)):
        if v is None:
            mangler.append(navn)
    if a.frakt is None and not a.i_omradet:
        mangler.append("frakt")
    mangler += ukjent_kost if a.frakt else []

    grunner, sjekk = list(a.utelukk), list(a.usikkert)
    grense = konf["makspris"].get(a.chip) if a.chip else None
    if not grunner:
        min_ram = krav["min_ram_neo"] if a.chip == "NEO" else krav["min_ram"]
        if a.ram and a.ram < min_ram:
            grunner.append(f"{a.ram} GB RAM (krav: {min_ram})")
        if a.ssd and a.ssd < krav["min_ssd"]:
            grunner.append(f"{a.ssd} GB SSD (krav: {krav['min_ssd']})")
        if utenfor and a.frakt is False and krav["kun_trygg_frakt_utenfor_omradet"]:
            grunner.append("Kun henting utenfor Oslo/Akershus")
        if grense and total is not None and total > grense:
            grunner.append(f"Over prisgrensen på {grense} kr")
    if a.ram is None:
        sjekk.append("RAM er ikke oppgitt")
    if a.sted is None:
        sjekk.append("Sted er ikke oppgitt")
    elif a.i_omradet is None:
        sjekk.append("Ukjent om stedet ligger i Oslo/Akershus")
    elif utenfor and a.frakt is None:
        sjekk.append("Spør om trygg frakt")

    if a.utelukk:
        status = "ekskludert"
    elif grunner:
        status = "utenfor krav"
    elif total is None or not grense:
        status, sjekk = "for lite info", sjekk + ["Pris eller chip mangler"]
    elif score < konf["varsel"]["min_score_neo" if a.chip == "NEO" else "min_score"]:
        status = "for lav score"
    else:
        status = "mulig kupp" if sjekk else "kupp"
    return {"status": status, "score": score, "total": total, "marked": m, "hvorfor": hvorfor, "mangler": mangler,
            "flagg": flagg, "sjekk": sjekk, "grunner": grunner,
            "besparelse": m["pris"] - total if total is not None and m["pris"] else None}
