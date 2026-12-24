"""Tolker FINN-varsler (e-post) og annonsetekst. Henter aldri noe fra nettet.

Regel: det som ikke står i teksten, blir None. Det som følger sikkert av modellen
(f.eks. at alle M4 Air har minst 16 GB), legges i `utledet` og vises som utledet.
"""
import datetime
import email
import email.policy
import email.utils
import hashlib
import re
import urllib.parse
from dataclasses import dataclass, field
from html.parser import HTMLParser

AAR_TIL_CHIP = {2022: "M2", 2023: "M2", 2024: "M3", 2025: "M4", 2026: "M5"}
CHIP_TIL_AAR = {"M1": "2020", "M2": "2022/2023", "M3": "2024", "M4": "2025", "M5": "2026", "NEO": "2026"}
# Minste minne Apple har solgt modellen med
MIN_RAM = {"M4": 16, "M5": 16}
MIN_SSD = {"M1": 256, "M2": 256, "M3": 256, "M4": 256, "M5": 512, "NEO": 256}

OSLO_AKERSHUS = """oslo asker bærum sandvika lillestrøm strømmen lørenskog ski ås drøbak frogn nesodden
nesoddtangen vestby son nittedal ullensaker jessheim eidsvoll nannestad gjerdrum hurdal nes årnes
aurskog-høland bjørkelangen enebakk rælingen fetsund sørumsand kolbotn oppegård nordre follo akershus
fornebu lysaker stabekk bekkestua hosle høvik billingstad slemmestad røyken kløfta skedsmokorset
kjeller fjellhamar vinterbro langhus oppegård gardermoen""".split()
ANDRE_STEDER = """bergen trondheim stavanger sandnes kristiansand drammen fredrikstad sarpsborg moss halden
tønsberg sandefjord larvik skien porsgrunn arendal haugesund ålesund molde kristiansund bodø tromsø
hamar lillehammer gjøvik elverum kongsberg hønefoss horten alta harstad narvik mo steinkjer levanger
stjørdal førde florø askøy sotra voss kongsvinger notodden grimstad mandal lier askim mysen råde
hammerfest vadsø kirkenes namsos stord leirvik bryne egersund rana verdal holmestrand""".split()

FINNKODE = [re.compile(r"finnkode=(\d{6,10})\b"),
            re.compile(r"finn\.no/(?:[a-zæøå_-]+/){0,5}(\d{7,10})(?![\d.])", re.I)]
KR = re.compile(r"(?:(?:\bkr|\bnok)\.?\s*(\d{1,3}(?:[ .\u00a0\u202f]\d{3})+|\d{3,6})(?!\d)"
                r"|(?<![\d.,])(\d{1,3}(?:[ .\u00a0\u202f]\d{3})+|\d{2,6})\s*(?:kr\b|kroner\b|nok\b|,-))", re.I)
IKKE_PRIS = re.compile(r"(frakt|porto|sending|trygg betaling|gebyr|nypris|ny ?pris|førpris|før|ny for|kjøpt (?:den )?for|"
                       r"kostet|koster ny|verdi|spar|under|opp til|maks)[^\d\n]{0,25}$", re.I)
BUNNTEKST = re.compile(r"(avmeld|meld deg av|endre varsl|administrer|du mottar denne|du får denne|personvern|"
                       r"unsubscribe|lik(?:ne|gne)nde annonser|se alle treff)", re.I)


@dataclass
class Annonse:
    finnkode: str
    tittel: str = ""
    pris: int | None = None
    tekst: str = ""
    sted: str | None = None
    i_omradet: bool | None = None
    publisert: str | None = None
    type: str | None = None          # air | neo | pro
    chip: str | None = None
    arsmodell: str | None = None
    ram: int | None = None
    ssd: int | None = None
    skjerm: str | None = None
    batteri: int | None = None
    sykluser: int | None = None
    tilstand: str | None = None
    tastatur: str | None = None
    kvittering: bool | None = None
    garanti: bool | None = None
    frakt: bool | None = None        # True: tilbys, False: kun henting
    frakt_pris: int | None = None
    gebyr: int | None = None
    utledet: list = field(default_factory=list)
    flagg: list = field(default_factory=list)
    usikkert: list = field(default_factory=list)  # må sjekkes før det kalles et kupp
    utelukk: list = field(default_factory=list)   # grunner til å avvise

    def vis(self, felt):
        """«16», «minst 16» når tallet er utledet, eller «?»."""
        v = getattr(self, felt)
        minst = any(u.startswith(f"{felt.upper()} minst") for u in self.utledet)
        return f"{'minst ' if minst else ''}{v}" if v else "?"

    @property
    def url(self):
        return f"https://www.finn.no/{self.finnkode}"


def finnkode(url):
    """Finnkoden i en lenke, også når den ligger innpakket i en sporingslenke."""
    for _ in range(3):
        for r in FINNKODE:
            if m := r.search(url):
                return m.group(1)
        url = urllib.parse.unquote(url)
    return None


# ---------------------------------------------------------------- HTML

class _Node:
    def __init__(self, forelder=None):
        self.forelder, self.barn, self.kode = forelder, [], None

    def koder(self):
        ut = [self.kode] if self.kode else []
        for b in self.barn:
            if isinstance(b, _Node):
                ut += [k for k in b.koder() if k not in ut]
        return ut

    def tekst(self):
        return "".join(b if isinstance(b, str) else b.tekst() for b in self.barn)


class _Tre(HTMLParser):
    TOMME = {"br", "img", "hr", "meta", "link", "input", "area", "base", "col", "wbr", "source"}
    BLOKK = {"p", "div", "tr", "td", "th", "table", "li", "ul", "h1", "h2", "h3", "h4", "h5", "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rot = self.na = _Node()
        self.stabel, self.skjul, self.lenker = [], 0, []

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "title"):
            self.skjul += 1
            return
        if tag in self.TOMME:
            if tag in ("br", "hr"):
                self.na.barn.append("\n")
            return
        n = _Node(self.na)
        if tag in self.BLOKK:
            n.barn.append("\n")
        if tag == "a" and (k := finnkode(dict(attrs).get("href") or "")):
            n.kode = k
            self.lenker.append(n)
        self.na.barn.append(n)
        self.stabel.append((tag, self.na))
        self.na = n

    def handle_endtag(self, tag):
        if tag in ("style", "script", "title"):
            self.skjul = max(0, self.skjul - 1)
            return
        for i in range(len(self.stabel) - 1, -1, -1):
            if self.stabel[i][0] == tag:
                if tag in self.BLOKK:
                    self.na.barn.append("\n")
                self.na = self.stabel[i][1]
                del self.stabel[i:]
                return

    def handle_data(self, data):
        if not self.skjul:
            self.na.barn.append(re.sub(r"[ \t\r\n]+", " ", data))


def _rens(t):
    t = re.sub(r"[\u200b-\u200f\u00ad\u034f\ufeff]", "", t)
    linjer = (re.sub(r"\s+", " ", l).strip() for l in t.split("\n"))
    return "\n".join(l for l in linjer if l)


def _uten_bunn(t):
    ut = []
    for l in t.split("\n"):
        if BUNNTEKST.search(l) and ut:
            break
        ut.append(l)
    return "\n".join(ut)


def fra_html(html, hele=False):
    """[(finnkode, tekst, usikker_tilordning)] for hver annonse i en HTML-e-post."""
    p = _Tre()
    p.feed(html)
    p.close()
    koder = p.rot.koder()
    if not koder:
        return []
    if len(koder) == 1 and hele:
        return [(koder[0], _rens(p.rot.tekst()), False)]

    # Flat tekst med markører, brukt når annonsen ikke har sin egen ramme i HTML-en.
    for n in p.lenker:
        n.barn.insert(0, f"\x01{n.kode}\x02")
    flat = p.rot.tekst()
    for n in p.lenker:
        n.barn.pop(0)

    ut = []
    for i, kode in enumerate(koder):
        start = flat.index(f"\x01{kode}\x02")
        slutt = flat.index(f"\x01{koder[i + 1]}\x02") if i + 1 < len(koder) else len(flat)
        etter = _uten_bunn(_rens(re.sub(r"\x01\d+\x02", "", flat[start:slutt])))
        usikker = False
        if len(koder) == 1:
            tekst = etter
            if finn_pris(tekst)[0] is None:
                tekst, usikker = _uten_bunn(_rens(p.rot.tekst())), True
        else:
            n = next(x for x in p.lenker if x.kode == kode)
            while n.forelder and n.forelder.koder() == [kode]:
                n = n.forelder
            tekst = _uten_bunn(_rens(n.tekst()))
            if finn_pris(tekst)[0] is None and finn_pris(etter)[0] is not None:
                tekst, usikker = etter, True
        ut.append((kode, tekst, usikker))
    return ut


def fra_tekst(t):
    treff = [(m.start(), m.end(), k) for m in re.finditer(r"https?://\S+", t) if (k := finnkode(m.group()))]
    koder = list(dict.fromkeys(k for _, _, k in treff))
    uten = lambda s: _rens(re.sub(r"https?://\S+", "", s))
    if len(koder) == 1:
        return [(koder[0], _uten_bunn(uten(t)), False)]
    ut, forrige = [], 0
    for _, slutt, k in treff:
        if k not in [x[0] for x in ut]:
            ut.append((k, uten(t[forrige:slutt]), True))
        forrige = slutt
    return ut


# ---------------------------------------------------------------- opplysninger

def _tall(s):
    return int(re.sub(r"\D", "", s))


def finn_pris(tekst):
    """(pris, entydig). En linje som bare er en pris, går foran beløp inne i tekst."""
    alene, andre = [], []
    for l in tekst.split("\n"):
        for m in KR.finditer(l):
            if IKKE_PRIS.search(l[:m.start()]):
                continue
            belop = _tall(m.group(1) or m.group(2))
            rest = re.sub(r"(?i)\b(pris|totalpris|nå|ny pris|til salgs)\b|[\W_]", "", l[:m.start()] + l[m.end():])
            (andre if rest else alene).append(belop)
    kand = alene or andre
    if not kand:
        return None, True
    return kand[0], len(set(kand)) == 1


NEKT = re.compile(r"\b(ingen|ikke|uten|aldri|verken|hverken|fri for|null|no|not|without|never)\b", re.I)

# «(ingen) riper, bulker eller sprekker»: nektelsen gjelder hele lista
OPPRAMSING = re.compile(r"\s*[\w-]+(?: [\w-]+)?(?:, [\w-]+(?: [\w-]+)?)* (?:eller|or) ", re.I)


def omtale(tekst, monster):
    """'ja', 'nei' (benektet), 'usikker' eller None hvis det ikke er nevnt."""
    svar = set()
    for m in re.finditer(monster, tekst, re.I):
        foran = re.split(r"[.!?;:\n]|\bmen\b|\bbut\b", tekst[:m.start()])[-1]
        nekt = list(NEKT.finditer(foran))
        etter = tekst[m.end():m.end() + 25]
        if re.match(r"[\w-]*\s*[:=?]?\s*(er |is )?(nei|no|ingen|fjernet|removed)\b", etter, re.I):
            svar.add("nei")
        elif nekt:
            mellom = foran[nekt[-1].end():]
            liste = OPPRAMSING.match(mellom + re.split(r"[.!?;:\n]", tekst[m.start():])[0])
            if liste and liste.end() >= len(mellom):
                svar.add("nei")
            elif re.search(r"\b(er|har|med|is|has|with)\b", mellom, re.I) and "," in mellom:
                svar.add("ja")
            elif "," in mellom:
                svar.add("usikker")
            else:
                svar.add("nei" if len(mellom.split()) <= 6 else "usikker")
        else:
            svar.add("ja")
    for s in ("ja", "usikker", "nei"):
        if s in svar:
            return s
    return None


def _ett(verdier):
    v = set(verdier)
    return v.pop() if len(v) == 1 else None


def _forst(funksjon, *tekster):
    for t in tekster:
        if (v := funksjon(t)) is not None:
            return v
    return None


def _ram(t):
    merket = re.findall(r"\b(8|16|24|32)\s*GB\s*(?:ram|minne|unified|memory|internminne|delt)", t, re.I)
    merket += re.findall(r"\b(?:ram|minne|memory)\s*[:=]?\s*(8|16|24|32)\s*GB", t, re.I)
    par = re.findall(r"\b(8|16|24|32)\s*(?:GB)?\s*[/+|]\s*(?:256|512|1 ?TB|2 ?TB|1000|1024)", t, re.I)
    return _ett(map(int, merket or par or re.findall(r"\b(8|16|24|32)\s*GB\b", t, re.I)))


def _ssd(t):
    v = [int(x) for x in re.findall(r"\b(128|256|512)\s*GB\b", t, re.I)]
    v += [int(x) for x in re.findall(r"\b(?:8|16|24|32)\s*(?:GB)?\s*[/+|]\s*(256|512)\b", t, re.I)]
    v += [int(x) * 1024 for x in re.findall(r"\b([124])\s*TB\b", t, re.I)]
    return _ett(v)


def _chip(t):
    return _ett("M" + x for x in re.findall(r"\bM([1-5])\b", t, re.I))


def _type(t):
    v = {("neo" if x.lower() == "neo" else x.lower()) for x in re.findall(r"mac\s*book\s*(air|pro|neo)\b", t, re.I)}
    return _ett(v)


def _sted(t):
    """(sted, i Oslo/Akershus)"""
    def slaa_opp(s):
        ord_ = re.split(r"[\s,/(–-]+", s.lower())
        if any(o in OSLO_AKERSHUS for o in ord_[:2]):
            return True
        return False if any(o in ANDRE_STEDER for o in ord_[:2]) else None

    if m := re.search(r"^(?:sted|adresse|hentested|område)\s*:\s*(.+)$", t, re.I | re.M):
        s = m.group(1).strip()[:60]
    else:
        s = next((l for l in t.split("\n") if re.fullmatch(r"\d{4} [A-ZÆØÅ][\wæøå .-]{1,30}", l)), None)
        s = s or next((l for l in t.split("\n") if len(l) <= 45 and not re.search(r"macbook|\d", l, re.I)
                       and len(l.split()) <= 4 and l[:1].isupper() and slaa_opp(l) is not None), None)
        if not s and (m := re.search(r"\b(?:hentes|henting|selges|befinner seg)\s+(?:i|på)\s+([A-ZÆØÅ][a-zæøå]+)", t)):
            s = m.group(1) if slaa_opp(m.group(1)) is not None else None
    if not s:
        return None, None
    if m := re.match(r"(\d{4})\b", s):
        nr = int(m.group(1))
        return s, nr < 1500 or 1540 <= nr <= 1556 or 1900 <= nr < 2100
    return s, slaa_opp(s)


TILBEHOR = (r"deksel|cover|etui|sleeve|hylse|case|lader|ladekabel|magsafe|adapter|dokk|dock|hub|skjermbeskytter|"
            r"tastaturbeskytter|stativ|eske|emballasje|hovedkort|logic board|bunnplate|skjermpanel|veske")
DEFEKT = (r"defekt|ødelagt|\bknust|sprukket|sprekk|vannskad|fuktskad|væskeskad|(?:virker|fungerer|starter) ikke|"
          r"slår seg ikke på|vil ikke starte|reservedel|delemaskin|for deler|til deler|må fikses|må repareres|"
          r"striper (?:i|på) skjerm|broken|cracked|for parts|water damage")
ICLOUD = r"icloud[- ]?(?:lås|lock)|aktiveringslås|activation lock|låst (?:til|med|på|av) (?:icloud|apple)"
MDM = r"\bmdm\b|remote management|enhetsadministrasjon|fjernadministr"


def analyser_tekst(a: Annonse):
    """Fyller ut feltene fra tittel og tekst."""
    ti, te = a.tittel, a.tekst
    alt = te if ti and ti in te else f"{ti}\n{te}"

    a.type = _forst(_type, ti, alt)
    a.chip = "NEO" if a.type == "neo" else _forst(_chip, ti, alt)
    a.ram, a.ssd = _forst(_ram, ti, alt), _forst(_ssd, ti, alt)
    if a.ram and (r2 := _ram(alt)) is None and len(set(re.findall(r"\b(8|16|24|32)\s*GB\b", alt, re.I))) > 1:
        a.usikkert.append("Flere RAM-størrelser nevnt i annonsen")

    aar = _ett(int(x) for x in re.findall(r"\b(20(?:0[8-9]|1\d|2[0-6]))\b(?![.\-/]\d)", ti)) \
        or _ett(int(x) for x in re.findall(r"(?:årsmodell|modell|macbook air|fra)\s*(?:fra\s*)?:?\s*\(?(20[012]\d)\b", alt, re.I))
    a.arsmodell = str(aar) if aar else None
    intel = omtale(alt, r"\bintel\b|\bcore i[3579]\b|\bi[357]\b")
    if a.type in ("air", None) and not a.chip:
        if intel == "ja" or (aar and aar < 2020):
            a.utelukk.append("Intel-modell")
        elif a.type == "air" and aar in AAR_TIL_CHIP:
            a.chip = AAR_TIL_CHIP[aar]
            a.utledet.append(f"chip {a.chip} (ut fra årstallet {aar})")
            a.usikkert.append("Chip ikke oppgitt, bare årstall")
    elif intel == "ja":
        a.usikkert.append("Intel er nevnt i teksten")
    if a.chip and not a.arsmodell:
        a.arsmodell = CHIP_TIL_AAR[a.chip]
        a.utledet.append(f"årsmodell {a.arsmodell} (ut fra chip)")
    if a.type == "neo" and not a.ram:
        a.ram = 8
        a.utledet.append("RAM 8 GB (Neo finnes bare slik)")
    sikker_chip = a.chip and not a.usikkert
    if sikker_chip and not a.ram and a.chip in MIN_RAM:
        a.ram = MIN_RAM[a.chip]
        a.utledet.append(f"RAM minst {a.ram} GB (gjelder alle {a.chip} Air)")
    if sikker_chip and a.ram and a.ram < MIN_RAM.get(a.chip, 0):
        a.usikkert.append(f"{a.chip} Air er ikke solgt med {a.ram} GB RAM")
    if sikker_chip and not a.ssd:
        a.ssd = MIN_SSD[a.chip]
        a.utledet.append(f"SSD minst {a.ssd} GB (minste som er solgt)")

    if m := re.search(r"\b(1[35](?:[.,][36])?)\s*(?:\"|”|''|″|-?\s?tomm|-?\s?inch|-?\s?in\b)", alt, re.I):
        a.skjerm = m.group(1).replace(",", ".")[:2]
    elif a.chip in ("M1", "NEO"):
        a.skjerm = "13"
        a.utledet.append("skjerm 13\" (eneste størrelse)")

    if m := (re.search(r"batteri[^%\n.]{0,45}?\b(\d{2,3})\s?%", alt, re.I)
             or re.search(r"(?:maksimal kapasitet|maximum capacity|battery[^%\n.]{0,30}?)\D{0,8}(\d{2,3})\s?%", alt, re.I)
             or re.search(r"\b(\d{2,3})\s?%\s*(?:batteri|maksimal|battery|kapasitet)", alt, re.I)):
        a.batteri = int(m.group(1)) if 40 <= int(m.group(1)) <= 100 else None
    if m := (re.search(r"\b(\d{1,4})\s*(?:lade|batteri)?-?\s?(?:sykl(?:us|er|user)|cycles?)", alt, re.I)
             or re.search(r"(?:sykl(?:us(?:er|tall)?|er)|cycle count)\s*[:=]?\s*(?:er\s*)?(\d{1,4})\b", alt, re.I)):
        a.sykluser = int(m.group(1))

    for navn, r in (("helt ny", r"\bhelt ny\b|ubrukt|uåpnet|forseglet"), ("som ny", r"\bsom ny\b|strøken|perfekt stand|like new"),
                    ("pent brukt", r"pent brukt|god stand|bra stand|meget god|good condition"),
                    ("godt brukt", r"godt brukt|synlig slitasje|bruksmerker")):
        if omtale(alt, r) == "ja":
            a.tilstand = navn
            break
    if omtale(alt, r"norsk(?:e|\s+og\s+\w+)?\s+(?:layout|tastatur|taster)|nordisk\s+(?:layout|tastatur)|norwegian keyboard") == "ja":
        a.tastatur = "norsk/nordisk"
    elif omtale(alt, r"(?:engelsk|amerikansk|tysk|us|uk|ansi|qwertz|english)\s*-?\s*(?:layout|tastatur|keyboard)") == "ja":
        a.tastatur = "ikke norsk"
        a.flagg.append("Ikke norsk tastatur")
    a.kvittering = {"ja": True, "nei": False}.get(omtale(alt, r"kvittering|receipt|kjøpsbevis"))
    a.garanti = {"ja": True, "nei": False}.get(omtale(alt, r"garanti|reklamasjon|applecare|warranty"))

    a.sted, a.i_omradet = _sted(te)
    if re.search(r"kun henting|bare henting|må hentes|sendes ikke|ikke mulig å sende|pickup only", alt, re.I):
        a.frakt = False
    elif omtale(alt, r"fiks ferdig|kan sendes|sendes gjerne|sender gjerne|trygg betaling|gratis frakt|frakt fra|kan frakt") == "ja":
        a.frakt = True
    if re.search(r"gratis frakt|frakt (?:er )?inkludert", alt, re.I):
        a.frakt_pris = 0
    elif m := re.search(r"(?:frakt|porto)\D{0,12}(\d{2,4})\s*(?:kr|,-)", alt, re.I):
        a.frakt_pris = int(m.group(1))
        a.frakt = True if a.frakt is None else a.frakt
    if m := re.search(r"trygg betaling\D{0,8}(\d{1,4})\s*(?:kr|,-)", alt, re.I):
        a.gebyr = int(m.group(1))
    if m := re.search(r"publisert\s*:?\s*(\d{1,2}\.\s?\w+\.?\s*\d{4}(?:[ ,kl.]*\d{2}[:.]\d{2})?)", alt, re.I):
        a.publisert = m.group(1)

    # Utelukkelser
    if not re.search(r"mac\s*book", alt, re.I):
        a.utelukk.append("Ikke en MacBook")
    elif a.type == "pro":
        a.utelukk.append("MacBook Pro")
    elif a.type is None:
        a.usikkert.append("Uklart om det er en Air")
    if re.search(rf"\b(?:{TILBEHOR})\w*\b.*\b(?:til|for|passer)\b.*mac\s*book", ti, re.I) \
            or re.match(rf"\W*(?:apple\s+)?(?:original\s+)?(?:{TILBEHOR})", ti, re.I) \
            or re.search(r"\b(?:til|for)\s+(?:apple\s+)?mac\s*book|\b(?:kun|bare|tom)\s+(?:eske|lader|deksel)|"
                         r"mac\s*book\s*(?:air|neo)?\s*(?:deksel|cover|case|etui|sleeve|lader|skjermbeskytter)", ti, re.I):
        a.utelukk.append("Tilbehør")
    if re.search(r"ønskes kjøpt|ønsker å kjøpe|kjøpes\b", ti, re.I):
        a.utelukk.append("Ønskes kjøpt")
    for navn, r in (("Defekt/skadet", DEFEKT), ("iCloud-lås", ICLOUD), ("MDM-lås", MDM),
                    ("Solgt", r"\bsolgt\b(?!\s+(?:som|av|hos|fra|på|i|med))|\bsold\b(?!\s+(?:as|by))")):
        s = omtale(alt, r)
        if s == "ja":
            a.utelukk.append(navn)
        elif s == "usikker":
            a.usikkert.append(f"Mulig {navn.lower()}: les teksten")
    if omtale(alt, r"\bbulk(?:er)?\b|\bhakk\b|\briper?\b|\bdent|\bscratch|slitt|slitasje") in ("ja", "usikker"):
        a.flagg.append("Riper, bulker eller slitasje nevnt")
    if omtale(alt, r"service anbefales|batteriet? (?:må|bør) byttes|dårlig batteri") == "ja":
        a.flagg.append("Batteriet bør byttes")
    if re.search(r"whats\s?app|western union|forskudd|forhåndsbetal|betal(?:ing|es) først", alt, re.I):
        a.flagg.append("Svindeltegn: ber om kontakt eller betaling utenfor FINN")
    return a


def lag_annonse(kode, tekst, usikker=False):
    linjer = tekst.split("\n")
    tittel = next((l for l in linjer if re.search(r"mac\s*book", l, re.I)), None) \
        or next((l for l in linjer if re.search(r"[a-zæøå]{3}", l, re.I) and not KR.search(l)), "")
    pris, entydig = finn_pris(tekst)
    a = Annonse(finnkode=kode, tittel=tittel[:150], tekst=tekst, pris=pris)
    if usikker:
        a.usikkert.append("Uvanlig e-postformat: kontroller at prisen hører til annonsen")
    elif not entydig:
        a.usikkert.append("Flere beløp i teksten: kontroller prisen")
    return analyser_tekst(a)


# ---------------------------------------------------------------- e-post

@dataclass
class Epost:
    id: str
    dato: str
    avsender: str
    emne: str
    rader: list      # [(finnkode, tekst, usikker)]


class Avvist(Exception):
    """E-posten skal ikke brukes."""


def epost_id(raa: bytes):
    mid = email.message_from_bytes(raa)["Message-ID"]
    return "".join(str(mid).split()) if mid else hashlib.sha256(raa).hexdigest()


def les_epost(raa: bytes, avsendere, egen=None):
    m = email.message_from_bytes(raa, policy=email.policy.default)
    fra = email.utils.parseaddr(str(m["From"] or ""))[1].lower()
    domene = fra.rpartition("@")[2]
    er_egen = bool(egen) and fra == egen.lower()
    if m["X-Kupp"]:
        raise Avvist("eget varsel")
    if avsendere == [""]:
        er_egen = not domene.endswith("finn.no")
    elif not er_egen and not any(domene == d or domene.endswith("." + d) for d in avsendere):
        raise Avvist(f"ukjent avsender ({domene})")
    if re.search(r"\bdmarc=fail\b", str(m["Authentication-Results"] or ""), re.I):
        raise Avvist("avsenderen kan være forfalsket (dmarc=fail)")
    try:
        dato = email.utils.parsedate_to_datetime(str(m["Date"]))
        if dato.tzinfo is None:
            dato = dato.replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        dato = datetime.datetime.now(datetime.timezone.utc)
    rader = []
    if h := m.get_body(("html",)):
        rader = fra_html(h.get_content(), hele=er_egen)
    if not rader and (t := m.get_body(("plain",))):
        rader = fra_tekst(t.get_content())
    return Epost(epost_id(raa),
                 dato.astimezone(datetime.timezone.utc).isoformat(timespec="seconds"), fra, str(m["Subject"] or ""), rader)
