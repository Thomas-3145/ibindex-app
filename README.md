# ibindex-app

Ett DevOps-projekt som körs i drift på mitt homelab: [ibindex.3145.blog](https://ibindex.3145.blog).

Appen hämtar data om svenska investmentbolag varje vardag och föreslår en portfölj. Den är liten med flit. Projektet handlar om det runt omkring: CI/CD, GitOps med ArgoCD, Kubernetes, hemligheter, säkerhet och larm.

Applikationskoden i Python är genererad av AI, eftersom det är infrastrukturen jag vill lära mig.

## Trafikflöde

```
Användare → ibindex.3145.blog
                ↓
         Cloudflare (DNS + proxy)
                ↓
         Cloudflare Tunnel (cloudflared-pod på k3s, ingen öppen port i routern)
                ↓
         nginx Ingress Controller
                ↓
         ibindex Service → ibindex-podden (Streamlit)
                                ↓
                          postgres-podden (Longhorn-volym)
                                ↑
                          scraper (CronJob, vardagar kl. 18.00 UTC)
                                ↑
                          ibindex.se och Yahoo Finance
```

## CI/CD-flöde

```
git push → main
      ↓
GitHub Actions
  ├── ruff och mypy
  ├── pytest mot en riktig PostgreSQL
  ├── docker build
  ├── smoke-test: imagen startas med samma begränsningar som i klustret
  ├── push → ghcr.io/thomas-3145/ibindex-app:sha-<commit>
  └── kustomize edit set image → ny tag committas till kubernetes/
                                    ↓
                             ArgoCD ser den nya taggen i Git
                                    ↓
                             k3s rullar ut appen, och nästa skrapning
                             kör den nya imagen
```

Pull requests kör samma tester, bygge och smoke-test, men pushar ingen image och deployar inte.

## Drift och säkerhet

- Appen och scrapern körs som uid 10001, utan Linux-capabilities och utan service account-token.
- En NetworkPolicy släpper bara in appen och scrapern till PostgreSQL.
- Hemligheter ligger krypterade i Git med SOPS och age. ArgoCD dekrypterar dem med ksops.
- Scrapern skriver hela körningen i en transaktion. Saknas för mycket data avbryts den, och appen visar den senaste lyckade körningen. Alla lyckade körningar sparas som historik.
- Prometheus larmar om ingen skrapning har lyckats på 74 timmar. Gränsen täcker en helg.
- Velero säkerhetskopierar databasvolymen. Återläsningen är inte testad än.

## Beslut

PostgreSQL används eftersom appen och scrapern är två poddar som behöver samma data. En SQLite-fil hade krävt att de delade volym. Jag ville också lära mig drifta en databasserver.

Image-taggen är en commit-SHA som CI skriver till `kubernetes/kustomization.yaml`. ArgoCD reagerar bara på ändringar i Git, så en flytande `latest` hade aldrig rullats ut.

Schemat är en enda fil, `db/schema.sql`, som scrapern kör vid varje start. Alla satser går att köra om. Appen kan rullas ut före en schemaändring och måste därför klara att en ny tabell eller kolumn saknas.

Gränssnittet är byggt i Streamlit för att slippa ett separat frontend-projekt.

## Katalogstruktur

```
ibindex-app/
├── .github/workflows/  # CI/CD
├── kubernetes/         # Manifest som ArgoCD synkar
├── Dockerfile          # En image för både appen och scrapern
├── scraper/            # Hämtar data och skriver till databasen
├── app/                # Streamlit-gränssnitt och portföljlogik
├── shared/             # Modeller, databasläsning och konstanter
├── db/                 # PostgreSQL-schema
└── tests/
```

## Vad appen gör

- Föreslår en allokering med fyra viktningsmetoder: marknadsviktat, logaritmiskt, med tak eller likaviktat.
- Räknar ut hela antal aktier att köpa och hur mycket som blir kvar i kassan.
- Jämför aktieslag för Investor, Industrivärden, Kinnevik och Svolder. Du kan följa ibindex, ta det billigaste som handlas i tillräcklig volym eller välja själv.
- Byter ut bolag som handlas med premie mot deras noterade innehav, med en tröskel du ställer in.
- Visar hela portföljen genomlyst, alltså som underliggande bolag.
- Visar resultatet som tabell, cirkeldiagram eller stapeldiagram.

### Datakällor

| Källa | Data |
|-------|------|
| [ibindex.se](https://ibindex.se) | Pris, substansvärde, premie/rabatt och innehav |
| Yahoo Finance (via yfinance) | Börsvärden, valutakurser och priser på aktieslag |

Priser och börsvärden i andra valutor räknas om till SEK.

## Kom igång

### Krav

- Python 3.13 (samma version som prod-imagen)
- [uv](https://github.com/astral-sh/uv)
- PostgreSQL (eller Docker)

### Starta PostgreSQL

```bash
docker run -d --name ibindex-db \
  -e POSTGRES_DB=ibindex \
  -e POSTGRES_PASSWORD=dev \
  -p 5432:5432 postgres:17
```

### Installation

```bash
# Kopiera och fyll i miljövariabler
cp .env.example .env

# Installera beroenden
uv sync --extra dev
```

### Kör lokalt

```bash
# Hämta data från ibindex.se och Yahoo Finance
uv run --env-file .env python -m scraper.main

# Starta appen
uv run --env-file .env streamlit run app/main.py
```

### Tester

```bash
uv run pytest
```

Testet mot riktig PostgreSQL hoppas över om `TEST_DATABASE_URL` saknas. Peka den på en slängdatabas, inte på din vanliga, eftersom testet skriver påhittad data:

```bash
docker run -d --rm --name ibindex-test-db -e POSTGRES_PASSWORD=test -p 55432:5432 postgres:17
TEST_DATABASE_URL=postgresql://postgres:test@localhost:55432/postgres uv run pytest
docker stop ibindex-test-db
```

## Status

Planen framåt finns i [ROADMAP.md](ROADMAP.md).
