"""SQLite-lager. FINN-koden er nøkkelen, så samme annonse lagres bare én gang."""
import hashlib
import sqlite3

SKJEMA = """
CREATE TABLE IF NOT EXISTS annonse(
  finnkode TEXT PRIMARY KEY, tekst TEXT NOT NULL, usikker INTEGER NOT NULL, pris INTEGER,
  forst_sett TEXT NOT NULL, sist_sett TEXT NOT NULL, varslet_pris INTEGER, varslet_tid TEXT);
CREATE TABLE IF NOT EXISTS prishistorikk(finnkode TEXT, tid TEXT, pris INTEGER, PRIMARY KEY(finnkode, tid));
CREATE TABLE IF NOT EXISTS epost(id TEXT PRIMARY KEY, dato TEXT, antall INTEGER);
CREATE TABLE IF NOT EXISTS meta(nokkel TEXT PRIMARY KEY, verdi TEXT);
"""


class Lager:
    def __init__(self, sti):
        self.db = sqlite3.connect(sti)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SKJEMA)

    def kjente_eposter(self):
        return {r[0] for r in self.db.execute("SELECT id FROM epost")}

    def lagre_epost(self, id_, dato, annonser):
        """E-posten og annonsene lagres samlet, så en avbrutt kjøring aldri mister noe."""
        with self.db:
            for a, usikker in annonser:
                self._lagre(a, usikker, dato)
            self.db.execute("INSERT OR IGNORE INTO epost VALUES(?,?,?)", (id_, dato, len(annonser)))

    def _lagre(self, a, usikker, dato):
        g = self.db.execute("SELECT * FROM annonse WHERE finnkode=?", (a.finnkode,)).fetchone()
        if g is None:
            self.db.execute("INSERT INTO annonse VALUES(?,?,?,?,?,?,NULL,NULL)",
                            (a.finnkode, a.tekst, int(usikker), a.pris, dato, dato))
        else:
            if dato < g["sist_sett"]:      # eldre e-post skal ikke overskrive nyere opplysninger
                return
            # Behold den mest utfyllende teksten; pris og eventuell «solgt» kommer fra den nyeste.
            lengst = a.tekst if len(a.tekst) >= len(g["tekst"]) or "Solgt" in a.utelukk else g["tekst"]
            pris = a.pris if a.pris is not None else g["pris"]
            self.db.execute("UPDATE annonse SET tekst=?, usikker=?, pris=?, sist_sett=? WHERE finnkode=?",
                            (lengst, int(usikker), pris, dato, a.finnkode))
        if a.pris is not None and (g is None or g["pris"] != a.pris):
            self.db.execute("INSERT OR REPLACE INTO prishistorikk VALUES(?,?,?)", (a.finnkode, dato, a.pris))

    def annonser(self):
        return self.db.execute("SELECT * FROM annonse").fetchall()

    def historikk(self, kode):
        return self.db.execute("SELECT tid, pris FROM prishistorikk WHERE finnkode=? ORDER BY tid", (kode,)).fetchall()

    def marker_varslet(self, kode, total, tid):
        with self.db:
            self.db.execute("UPDATE annonse SET varslet_pris=?, varslet_tid=? WHERE finnkode=?", (total, tid, kode))

    def siste_epost(self):
        return self.db.execute("SELECT max(dato) FROM epost").fetchone()[0]

    def meta(self, n, verdi=None):
        if verdi is not None:
            with self.db:
                self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (n, verdi))
        r = self.db.execute("SELECT verdi FROM meta WHERE nokkel=?", (n,)).fetchone()
        return r[0] if r else None

    def avtrykk(self):
        return hashlib.sha256("\n".join(self.db.iterdump()).encode()).hexdigest()
