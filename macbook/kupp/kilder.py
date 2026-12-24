"""Datakilder. En kilde er en klasse med `hent(kjente_id-er)` som gir (id, rå e-post).

Nye kilder (f.eks. et godkjent API) legges til her og i KILDER.
"""
import datetime
import email
import imaplib
import os
import pathlib
import re


class Kildefeil(RuntimeError):
    pass


class ImapKilde:
    """Leser én mappe, skrivebeskyttet. Endrer eller sletter aldri e-post."""

    def __init__(self, konf):
        self.konf = konf["epost"]
        self.bruker = os.environ.get("EPOST_BRUKER", "").strip()
        self.passord = os.environ.get("EPOST_PASSORD", "").replace(" ", "")
        if not self.bruker or not self.passord:
            raise Kildefeil("EPOST_BRUKER og EPOST_PASSORD må være satt.")

    def hent(self, kjente):
        k = self.konf
        try:
            imap = imaplib.IMAP4_SSL(k["server"], timeout=60)
        except OSError as e:
            raise Kildefeil(f"Fikk ikke kontakt med {k['server']}: {e}") from e
        try:
            try:
                imap.login(self.bruker, self.passord)
            except imaplib.IMAP4.error as e:
                raise Kildefeil("E-postinnlogging feilet. Gmail krever et app-passord, ikke det vanlige passordet.") from e
            ok, _ = imap.select('"' + k["mappe"].replace('"', "") + '"', readonly=True)
            if ok != "OK":
                raise Kildefeil(f"Fant ikke e-postmappen «{k['mappe']}». Lag etiketten i Gmail.")
            fra = datetime.date.today() - datetime.timedelta(days=k["dager_tilbake"])
            mnd = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[fra.month - 1]
            ok, svar = imap.uid("SEARCH", None, "SINCE", f"{fra.day}-{mnd}-{fra.year}")
            if ok != "OK":
                raise Kildefeil("E-postsøket feilet.")
            for uid in (svar[0] or b"").split():
                ok, hode = imap.uid("FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
                raa = _innhold(hode)
                mid = email.message_from_bytes(raa or b"")["Message-ID"]
                if mid and re.sub(r"\s", "", mid) in kjente:
                    continue
                ok, svar2 = imap.uid("FETCH", uid, "(BODY.PEEK[])")
                raa = _innhold(svar2)
                if ok != "OK" or raa is None:
                    raise Kildefeil("Klarte ikke å lese en e-post fra mappen.")
                yield raa
        except (imaplib.IMAP4.error, OSError) as e:
            raise Kildefeil(f"E-postfeil: {e}") from e
        finally:
            try:
                imap.logout()
            except Exception:
                pass


def _innhold(svar):
    return next((d[1] for d in svar or [] if isinstance(d, tuple)), None)


class FilKilde:
    """Leser .eml-filer fra en mappe. Brukes til demo og test."""

    def __init__(self, konf):
        self.mappe = pathlib.Path(konf["epost"]["filmappe"])

    def hent(self, kjente):
        for f in sorted(self.mappe.glob("*.eml")):
            yield f.read_bytes()


KILDER = {"imap": ImapKilde, "fil": FilKilde}


def lag_kilde(konf):
    return KILDER[konf["epost"].get("kilde", "imap")](konf)
