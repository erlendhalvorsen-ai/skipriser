# MacBook-kupp

Leser FINN-varsler fra en e-postmappe, vurderer brukte MacBook Air (og Neo når prisen er svært god) og varsler deg.
Systemet kontakter aldri selgere og henter aldri noe fra finn.no.

## Hvorfor e-post og ikke scraping

[FINNs brukervilkår](https://www.finn.no/vilkar/brukervilkar-finn) (punkt 6) krever skriftlig samtykke for roboter og
systematisk kopiering, og [robots.txt](https://www.finn.no/robots.txt) sier det samme. Dette er lest via søkeutdrag
24.12.2026, ikke i full tekst. Vi fant ikke noe åpent API for søk på Torget. Derfor brukes FINNs egne varsler.
En ny kilde, for eksempel et godkjent API, legges til i `kupp/kilder.py`.

**Følgen:** Systemet vet bare det som står i e-posten. Mangler RAM eller batteri, blir det flagget, ikke gjettet.

## Oppsett (ca. 20 min)

1. **FINN:** Søk etter `macbook air` på Torget, sett makspris 11 000 kr, og velg «Lagre søk» med varsling på e-post.
   Gjør det samme for `macbook neo` med makspris 4 500 kr. Velg umiddelbar varsling hvis FINN tilbyr det:
   [hjelpesiden](https://hjelpesenter.finn.no/hc/no/articles/22651852160786-Varslinger-p%C3%A5-e-post) beskriver
   e-post som en **daglig oppsummering**. Slå også på FINN-appens push-varsler hvis minuttene teller.
2. **Gmail:** Lag etiketten `FINN` og et filter: `from:finn.no` → bruk etiketten `FINN`.
3. **App-passord:** Slå på totrinnsbekreftelse og lag et [app-passord](https://myaccount.google.com/apppasswords).
   Det gir tilgang til hele postkassen, så en egen Gmail-konto bare for FINN-varsler er tryggest.
4. **Hemmeligheter:** I repoet på GitHub: Settings → Secrets and variables → Actions → New repository secret.

   | Navn | Verdi |
   |---|---|
   | `EPOST_BRUKER` | Gmail-adressen |
   | `EPOST_PASSORD` | app-passordet |
   | `KUPP_PASSORD` | et langt passord du velger (minst 12 tegn, helst 20). Krypterer database og dashboard |
   | `VARSEL_EPOST` | adressen som skal få varsler på e-post |
   | `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID` | valgfritt: fra @BotFather, og chat-ID fra `https://api.telegram.org/bot<token>/getUpdates` etter at du har skrevet til boten |
   | `DISCORD_WEBHOOK` | valgfritt: webhook-adressen til en kanal |

   Minst én varselkanal må være satt. Alle som er satt, brukes.
5. **Test:** Actions → MacBook-kupp → Run workflow, med «Send bare en testmelding». Kjør så én gang uten.
6. **Dashboard:** Etter første vanlige kjøring: Settings → Pages → Deploy from a branch → `kupp-data`, `/ (root)`.
   Åpne `https://erlendhalvorsen-ai.github.io/skipriser/` og skriv inn `KUPP_PASSORD`.
7. **Raskere start (anbefalt):** GitHub utsetter ofte planlagte jobber, i dette repoet med flere timer.
   - Lag et [fine-grained token](https://github.com/settings/personal-access-tokens/new) for bare dette repoet, med
     tillatelsen Actions: Read and write.
   - Lag et prosjekt på [script.google.com](https://script.google.com) i samme Google-konto, og lim inn `vekker.gs`.
   - Project Settings → Script Properties: legg inn `GITHUB_TOKEN`.
   - Triggers → Add trigger: funksjonen `sjekk`, tidsstyrt, hvert 5. minutt. Kjør den én gang for hånd og godkjenn.

## Analysere en hel annonse

Varslene inneholder ofte lite. Send deg selv en e-post med FINN-lenken og hele annonseteksten limt inn, og gi den
etiketten `FINN`. Den må sendes fra `EPOST_BRUKER`. Annonsen får da ny score. Et nytt varsel krever fortsatt vesentlig
prisfall hvis den er varslet før, men dashboardet oppdateres.

## Endre kriterier

Alt står i `config.toml`, som kan redigeres rett på GitHub. Endringer på `main` gjelder fra neste kjøring.

- `[makspris]`: prisgrense per modell, inkludert kjent frakt og gebyr.
- `[krav]`: RAM, SSD og frakt. `min_ram_neo = 16` slår av Neo.
- `[varsel]`: laveste score, og hvor stort prisfall som gir nytt varsel.
- `[poeng]`: vekten til hver del av scoren.

## Slik leses resultatet

- **Kupp:** oppfyller kravene. **Mulig kupp:** det samme, men noe må sjekkes, for eksempel at RAM ikke er oppgitt.
- **Score:** Pris gir full pott ved 70 % av referanseprisen og null ved 115 %. Ukjent tilstand og batteri gir halv pott.
  En annonse med lite informasjon må derfor ligge et stykke under prisgrensen for å gi varsel. Senk `min_score` for flere.
- **Referansepris:** bekreftede salg fra `salgspriser.csv` (minst 3), ellers medianen av lignende annonsepriser (minst 5),
  ellers din egen prisgrense. Det står alltid hvilken. De første ukene blir det oftest prisgrensen.
- **Bekreftede salg** fører du selv inn: `2026-12-20,M3,16,512,6500,eget kjøp`. FINN-varsler viser ikke salgspris.
  Filen er offentlig, så ikke skriv navn i den.
- **Bilder** vurderes ikke. FINN-varsler lenker til bildene, og å laste dem ned automatisk er innhenting fra FINN.
- **Prisfall** oppdages bare når FINN sender e-post om det. FINN varsler om favoritter som settes ned 5 % eller mer,
  så legg interessante annonser til som favoritt.

## Kjøre lokalt

```
cd macbook
pip install -r requirements.txt pytest
python -m pytest                     # tester
python -m kupp demo                  # lager demo.html av oppdiktede annonser
python -m kupp analyser varsel.eml   # viser hva som leses ut av en e-post eller tekstfil
python -m kupp kjor                  # ekte runde; krever miljøvariablene over
```

## Feilsøking

- **Ingen varsler:** Se loggen under Actions. Den viser bare antall, fordi repoet er offentlig.
- **«ukjent avsender (…)»:** FINN sender fra et annet domene. Legg det til i `avsendere` i `config.toml`.
- **«uten gjenkjent annonse»:** Last ned e-posten (Gmail: ⋮ → Last ned melding) og kjør `analyser` på den.
- **Glemt `KUPP_PASSORD`:** Slett grenen `kupp-data`, og start på nytt.
