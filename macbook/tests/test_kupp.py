import copy
import datetime
import email.utils
import http.server
import json
import pathlib
import threading

import pytest

from kupp import __main__ as kupp
from kupp import analyse, kilder, krypter, tolk, varsel
from kupp.lager import Lager

HER = pathlib.Path(__file__).parent
KONF = kupp.les_konfig(HER.parent / "config.toml")
MEG = "kjoper@example.com"


def ann(tekst, kode="900000099", usikker=False):
    return tolk.lag_annonse(kode, tekst, usikker)


def vurder(tekst, andre=(), salg=(), konf=KONF):
    return analyse.vurder(ann(tekst), list(andre), list(salg), konf)


def les(navn):
    ep = tolk.les_epost((HER / "eposter" / navn).read_bytes(), ["finn.no"], MEG)
    return {r[0]: tolk.lag_annonse(*r) for r in ep.rader}


# ------------------------------------------------ e-post

def test_sammendrag_gir_riktig_pris_og_sted_per_annonse():
    a = les("01-sammendrag.eml")
    assert len(a) == 9
    x = a["900000001"]
    assert (x.pris, x.chip, x.ram, x.ssd, x.sted, x.i_omradet, x.tilstand) == (6200, "M3", 16, 512, "Oslo", True, "pent brukt")
    assert x.url == "https://www.finn.no/900000001"
    y = a["900000008"]
    assert (y.pris, y.frakt_pris, y.gebyr, y.frakt, y.i_omradet) == (4900, 80, 107, True, False)
    assert analyse.totalpris(y)[0] == 5087


def test_flatt_oppsett_med_sporingslenker():
    a = les("02-flat-sporing.eml")
    assert {k: (v.pris, v.skjerm) for k, v in a.items()} == {"900000010": (10400, "13"), "900000011": (7900, "15")}
    assert all(v.usikkert for v in a.values())   # tilordningen skal kontrolleres


def test_prisfall_bruker_ny_pris():
    assert les("03-prisfall.eml")["900000001"].pris == 5600


def test_limt_inn_annonse():
    a = les("04-limt-inn.eml")["900000012"]
    assert (a.pris, a.ram, a.ssd, a.batteri, a.sykluser, a.kvittering, a.tastatur) == (6300, 16, 512, 91, 143, True, "norsk/nordisk")
    assert a.utelukk == [] and a.usikkert == [] and a.flagg == []


def epost(fra="varsel@finn.no", ekstra=""):
    return f"From: {fra}\r\nMessage-ID: <x@y>\r\n{ekstra}Subject: a\r\n\r\nhttps://www.finn.no/900000001\r\n".encode()


@pytest.mark.parametrize("raa", [epost("a@evilfinn.no"), epost("a@finn.no.evil.com"),
                                 epost(ekstra="Authentication-Results: mx; dmarc=fail\r\n"), epost(ekstra="X-Kupp: varsel\r\n")])
def test_uonskede_avsendere_avvises(raa):
    with pytest.raises(tolk.Avvist):
        tolk.les_epost(raa, ["finn.no"], MEG)


def test_finnkode():
    assert tolk.finnkode("https://www.finn.no/recommerce/forsale/item/412345678?x=1") == "412345678"
    assert tolk.finnkode("https://t.no/?u=https%253A%252F%252Fwww.finn.no%252F412345678") == "412345678"
    assert tolk.finnkode("https://www.finn.no/varsler") is None


# ------------------------------------------------ tolking

@pytest.mark.parametrize("tekst,grunn", [
    ("MacBook Air M2 16GB\n5 000 kr\nSkjermen er knust", "Defekt/skadet"),
    ("MacBook Air M2 16GB\n5 000 kr\nHar ikke kvittering, skjermen er sprukket", "Defekt/skadet"),
    ("MacBook Air M2 16GB\n5 000 kr\nHar iCloud-lås", "iCloud-lås"),
    ("MacBook Air M1 16GB\n5 000 kr\nMaskinen har MDM", "MDM-lås"),
    ("SOLGT MacBook Air M1 16GB\n5 000 kr", "Solgt"),
    ("MacBook Air 2019\n3 000 kr", "Intel-modell"),
    ("MacBook Air 13 i5\n3 000 kr", "Intel-modell"),
    ("Lader til MacBook Air\n300 kr", "Tilbehør"),
    ("MacBook Air deksel\n100 kr", "Tilbehør"),
    ("iPad Air M2\n4 000 kr", "Ikke en MacBook")])
def test_utelukkes(tekst, grunn):
    assert grunn in ann(tekst).utelukk
    assert vurder(tekst)["status"] == "ekskludert"


@pytest.mark.parametrize("t", ["Ingen defekter.", "Ikke iCloud-lås eller MDM.", "MDM-lås: nei", "Skjermen er ikke knust.",
                               "Kjøpt hos Elkjøp, solgt av Apple.", "Lader og deksel følger med."])
def test_benektede_feil_utelukker_ikke(t):
    a = ann(f"MacBook Air M2 16GB 256GB\n5 000 kr\nOslo\n{t}")
    assert a.utelukk == [] and a.usikkert == []


def test_tvetydig_feil_flagges():
    v = vurder("MacBook Air M3 16GB 512GB\n5 000 kr\nOslo\nIngen riper, knust hjørne")
    assert v["status"] != "kupp" and any("defekt" in s for s in v["sjekk"])


def test_ukjent_gjettes_ikke():
    a = ann("MacBook Air M2\n5 000 kr")
    assert (a.ram, a.batteri, a.tilstand, a.kvittering, a.sted, a.frakt) == (None,) * 6
    v = analyse.vurder(a, [], [], KONF)
    assert v["status"] != "kupp" and "RAM" in v["mangler"]
    assert "RAM er ikke oppgitt" in v["sjekk"]


def test_utledet_merkes():
    a = ann("MacBook Air M4\n7 000 kr")
    assert a.ram == 16 and any("RAM minst" in u for u in a.utledet)
    b = ann("MacBook Air 2022 16GB\n5 000 kr")
    assert b.chip == "M2" and b.usikkert


@pytest.mark.parametrize("t,p", [("kr 7 500", 7500), ("7.500,-", 7500), ("7500 kr", 7500), ("Pris: 7\u00a0500 kr", 7500),
                                 ("Nypris 15 000 kr\n7 500 kr", 7500), ("Selges billig", None)])
def test_pris(t, p):
    assert tolk.finn_pris(t)[0] == p


# ------------------------------------------------ vurdering

def test_neo_bare_naar_svaert_billig():
    assert vurder("MacBook Neo 256GB\n3 500 kr\nOslo")["status"] == "kupp"
    assert vurder("MacBook Neo 256GB\n5 500 kr\nOslo")["status"] == "utenfor krav"
    k = copy.deepcopy(KONF)
    k["krav"]["min_ram_neo"] = 16
    assert vurder("MacBook Neo 256GB\n3 500 kr\nOslo", konf=k)["status"] == "utenfor krav"


def test_krav_og_grenser():
    assert vurder("MacBook Air M3 8GB 256GB\n5 000 kr\nOslo")["status"] == "utenfor krav"
    assert vurder("MacBook Air M3 16GB 512GB\n8 001 kr\nOslo")["status"] == "utenfor krav"
    assert vurder("MacBook Air M3 16GB 512GB\n5 500 kr\nBergen\nKun henting")["status"] == "utenfor krav"
    assert vurder("MacBook Air M3 16GB 512GB\n5 500 kr\nBergen")["status"] == "mulig kupp"
    # frakt løfter totalen over grensen
    assert vurder("MacBook Air M3 16GB 512GB\n7 950 kr\nBergen\nFrakt fra 80 kr")["status"] == "utenfor krav"


def test_marked_skiller_annonsepris_og_salg():
    andre = [ann(f"MacBook Air M3 16GB 512GB\n{p} kr\nOslo", str(910000000 + p)) for p in (7000, 7500, 8000, 8500, 9000)]
    t = "MacBook Air M3 16GB 512GB\n6 000 kr\nOslo"
    m = vurder(t, andre)["marked"]
    assert m["pris"] == 8000 and "annonsepriser" in m["kilde"] and m["salg"] is None
    salg = [{"dato": datetime.date.today(), "chip": "M3", "ram": 16, "ssd": 512, "pris": p} for p in (6500, 7000, 7200)]
    v = vurder(t, andre, salg)
    assert v["marked"]["pris"] == 7000 and "bekreftede salg" in v["marked"]["kilde"] and v["besparelse"] == 1000
    assert "ikke en markedspris" in vurder(t)["marked"]["kilde"]


def test_score_mellom_0_og_100_og_forklart():
    topp = vurder("MacBook Air M3 24GB 512GB\n5 000 kr\nOslo\nSom ny, batterihelse 100%, 5 ladesykluser, kvittering og garanti. Norsk tastatur")
    bunn = vurder("MacBook Air M1 16GB 256GB\n1 000 kr\nBergen\nBruksmerker, batterihelse 70 %. Kontakt på WhatsApp")
    assert 85 <= topp["score"] <= 100 and 0 <= bunn["score"] < 55
    assert abs(sum(h["poeng"] for h in topp["hvorfor"]) - topp["score"]) < 1
    assert any("Svindel" in f for f in bunn["flagg"]) and any("Mistenkelig" in f for f in bunn["flagg"])


# ------------------------------------------------ hele løpet

@pytest.fixture
def mottak(monkeypatch):
    """Lokal server som tar imot det som ellers går til Telegram og Discord."""
    fikk, svar = [], {"kode": 200}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            fikk.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(svar["kode"])
            self.end_headers()

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(varsel, "TELEGRAM", f"http://127.0.0.1:{s.server_port}")
    for n in ("VARSEL_EPOST", "DISCORD_WEBHOOK"):
        monkeypatch.delenv(n, raising=False)
    monkeypatch.setenv("TELEGRAM_TOKEN", "hemmelig")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.setenv("EPOST_BRUKER", MEG)
    yield fikk, svar, s.server_port
    s.shutdown()


def konf_med(tmp_path, filer, dager_siden=0):
    m = tmp_path / "inn"
    m.mkdir(exist_ok=True)
    for i, f in enumerate(filer):
        linjer = (HER / "eposter" / f).read_bytes().split(b"\n")
        t = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=dager_siden, minutes=60 - 10 * i)
        linjer = [b"Date: " + email.utils.format_datetime(t).encode() if l.startswith(b"Date:") else l for l in linjer]
        (m / f).write_bytes(b"\n".join(linjer))
    k = copy.deepcopy(KONF)
    k["epost"] |= {"kilde": "fil", "filmappe": m}
    return k


def test_hele_lopet(tmp_path, mottak):
    fikk, svar, _ = mottak
    lager = Lager(tmp_path / "a.db")
    k = konf_med(tmp_path, ["01-sammendrag.eml"])
    assert kupp.kjor(k, lager, [])
    tekster = [d["text"] for _, d in fikk]
    koder = {t.rsplit("/", 1)[1] for t in tekster}
    assert koder == {"900000001", "900000006", "900000007", "900000008"}
    t = next(t for t in tekster if t.endswith("900000001"))
    assert t.startswith("KUPP: MacBook Air M3") and "Antatt besparelse" in t and "https://www.finn.no/900000001" in t
    assert "MULIG KUPP" in next(t for t in tekster if t.endswith("900000008"))   # RAM ikke oppgitt

    kupp.kjor(k, lager, [])                                   # samme e-post igjen: ingen nye varsler
    assert len(fikk) == 4
    k = konf_med(tmp_path, ["01-sammendrag.eml", "03-prisfall.eml"])
    kupp.kjor(k, lager, [])                                   # 6200 -> 5600: nytt varsel
    assert len(fikk) == 5 and fikk[-1][1]["text"].startswith("PRISFALL") and "Forrige varsel: 6 200 kr" in fikk[-1][1]["text"]
    assert [h["pris"] for h in lager.historikk("900000001")] == [6200, 5600]
    assert len(lager.annonser()) == 9


def test_mislykket_varsel_proves_igjen(tmp_path, mottak, caplog):
    fikk, svar, _ = mottak
    lager, k = Lager(tmp_path / "a.db"), konf_med(tmp_path, ["01-sammendrag.eml"])
    svar["kode"] = 500
    assert not kupp.kjor(k, lager, [])
    assert "hemmelig" not in caplog.text and "MacBook" not in caplog.text
    svar["kode"] = 200
    fikk.clear()
    assert kupp.kjor(k, lager, []) and len(fikk) == 4


def test_gamle_annonser_varsles_ikke(tmp_path, mottak):
    kupp.kjor(konf_med(tmp_path, ["01-sammendrag.eml"], dager_siden=5), Lager(tmp_path / "a.db"), [])
    assert mottak[0] == []


@pytest.mark.parametrize("na,ventet", [(5890, True), (5900, False), (6500, False)])
def test_vesentlig_prisfall(na, ventet):
    rad = {"sist_sett": kupp.naa().isoformat(), "varslet_pris": 6200}
    assert kupp.skal_varsles({"status": "kupp", "total": na}, rad, KONF) is ventet


def test_discord(mottak, monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK", f"http://127.0.0.1:{mottak[2]}/d")
    assert varsel.send("a", "@everyone") == (2, [])
    assert mottak[0][-1][1] == {"content": "@everyone", "allowed_mentions": {"parse": []}}


def test_epostvarsel(monkeypatch):
    sendt = []

    class S:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def login(self, *a): sendt.append(a)
        def send_message(self, m): sendt.append(m)
    monkeypatch.setattr(varsel.smtplib, "SMTP_SSL", S)
    for n in ("TELEGRAM_TOKEN", "DISCORD_WEBHOOK"):
        monkeypatch.delenv(n, raising=False)
    monkeypatch.setenv("EPOST_BRUKER", MEG)
    monkeypatch.setenv("EPOST_PASSORD", "ab cd")
    monkeypatch.setenv("VARSEL_EPOST", MEG)
    assert varsel.send("KUPP", "tekst") == (1, [])
    assert sendt[0] == (MEG, "abcd") and sendt[1]["X-Kupp"] == "varsel"


def test_imap(monkeypatch):
    raa = (HER / "eposter" / "01-sammendrag.eml").read_bytes()
    kall = []

    class I:
        def __init__(self, *a, **k): pass
        def login(self, *a): pass
        def select(self, m, readonly): kall.append((m, readonly)); return "OK", []
        def uid(self, c, *a):
            if c == "SEARCH":
                return "OK", [b"7"]
            return "OK", [(b"x", b"Message-ID: <01-sammendrag@example.com>\r\n\r\n" if "HEADER" in a[1] else raa), b")"]
        def logout(self): pass
    monkeypatch.setattr(kilder.imaplib, "IMAP4_SSL", I)
    monkeypatch.setenv("EPOST_BRUKER", MEG)
    monkeypatch.setenv("EPOST_PASSORD", "x")
    kilde = kilder.lag_kilde(KONF)
    assert list(kilde.hent(set())) == [raa]
    assert list(kilde.hent({"<01-sammendrag@example.com>"})) == []
    assert kall[0] == ('"FINN"', True)


def test_kryptert_tilstand(tmp_path, mottak, monkeypatch):
    k = konf_med(tmp_path, ["01-sammendrag.eml"])
    monkeypatch.setattr(kupp, "les_konfig", lambda _: k)
    monkeypatch.setenv("KUPP_PASSORD", "riktig hest batteri")
    m = tmp_path / "t"
    arg = ["kjor", "--kryptert", "--mappe", str(m)]
    assert kupp.main(arg) == 0
    assert sorted(f.name for f in m.iterdir()) == ["index.html", "kupp.db.kryptert"]
    alt = b"".join(f.read_bytes() for f in m.iterdir())
    assert b"900000001" not in alt and b"MacBook" not in alt
    for_ = (m / "kupp.db.kryptert").read_bytes()
    assert kupp.main(arg) == 0
    assert (m / "kupp.db.kryptert").read_bytes() == for_       # ingen endring, ingen ny commit
    monkeypatch.setenv("KUPP_PASSORD", "feil passord her")
    assert kupp.main(arg) == 1
    assert (m / "kupp.db.kryptert").read_bytes() == for_


def test_dashboard_escaper():
    from kupp import dashboard
    a = ann("MacBook Air M3 16GB <script>x</script>\n5 000 kr\nOslo")
    rad = {"forst_sett": "2026-12-24T10:00:00", "varslet_tid": None}
    assert "<script>" not in dashboard.lag([(a, analyse.vurder(a, [], [], KONF), rad, [])], "2026-12-24T10:00")


def test_utledet_ssd_teller_ikke_som_eksakt():
    a = ann("MacBook Air M4\n7 000 kr\nOslo")
    assert a.vis("ssd") == "minst 256" and "SSD: minst 256 GB" in varsel.lagtekst(a, analyse.vurder(a, [], [], KONF))[1]
    andre = [ann(f"MacBook Air M4 16GB 256GB\n{p} kr\nOslo", str(910000000 + p)) for p in range(8000, 8005)]
    assert "ulik SSD" in analyse.vurder(a, andre, [], KONF)["marked"]["kilde"]
