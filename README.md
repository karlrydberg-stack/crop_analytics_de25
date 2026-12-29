# 🌾 Agrilytics – Crop Analytics DE25

An end-to-end data platform for **Swedish crop statistics 1965–2025** from
[Jordbruksverket](https://jordbruksverket.se) (the Swedish Board of Agriculture).

The project takes a raw CSV file all the way to an **online dashboard** with a **3D map**
and a **chatbot** ("Fråga Mullvaden") that answers questions about the data in Swedish or English.
It runs the same way **locally**, in **Docker** and on **Azure** (built with Terraform).

> Examensarbete, Data Engineer DE25, STI Stockholm – Christophe & Karl Rydberg

---

## What it does

| Part | What the user gets |
|---|---|
| **Dashboard** | Crop trends in Sweden since 1965 (harvest or index), per crop group |
| **3D map** | *All counties, one crop*: a 3D column per county (height and colour = harvest or area, same scale for every year). *One county, all crops*: one column per crop, coloured by crop group |
| **Chatbot "Fråga Mullvaden"** | Questions in Swedish or English are turned into SQL on our data; every answer shows the SQL it ran |

**The data:** 46 116 rows – 28 crops, 26 counties (incl. 5 former counties until 1996/1997) plus Sweden as a whole,
with cultivated **area (ha)**, **harvest (ton)** and **yield (ton/ha)** per year.

---

## Architecture

```mermaid
flowchart LR
    CSV["CSV<br/>Jordbruksverket"] -->|dlt| STG[("staging.crops<br/>raw")]
    STG -->|pandas| CLN[("cleaned.crops<br/>cleaned")]
    CLN -->|dbt| WH[("warehouse<br/>star schema")]
    SEEDS["dbt seeds<br/>regions, crop groups,<br/>county coordinates"] -->|dbt| WH
    WH -->|dbt view| MART[("chatbot.mart_chatbot")]
    WH -->|streamlit_reader| DASH["Streamlit<br/>dashboard + 3D map"]
    MART -->|chatbot_reader| BOT["Chatbot<br/>PydanticAI + Gemini"]
    BOT --- DASH
```

The whole pipeline is orchestrated by **Dagster** as five assets, run once (a "one-shot" job):

```
database_setup → raw_crops → cleaned_crops → warehouse_models → warehouse_tests
```

| Layer | Schema | Built by | Content |
|---|---|---|---|
| Raw | `staging` | dlt | the CSV as it is |
| Cleaned | `cleaned` | pandas (`clean_crops.py`) | names, types and missing values fixed |
| Warehouse | `warehouse` | dbt | star schema: `dim_counties`, `dim_crops`, `dim_years`, `fact_crop_yield` |
| Chatbot | `chatbot` | dbt | `mart_chatbot`: one flat view, total rows removed (no double counting) |

**dbt seeds** add information the source data does not have: `county_regions.csv` (region and
latitude/longitude per county) and `crop_groups.csv` (crop group per crop).
**dbt tests** check keys, missing values and the fact table's grain.

### Security: least privilege

| Database user | Used by | Rights |
|---|---|---|
| `cropadmin` | the pipeline (Dagster, dlt, dbt) | admin |
| `streamlit_reader` | the dashboard | **read-only**, schema `warehouse` |
| `chatbot_reader` | the chatbot | **read-only**, schema `chatbot` only, 5 s statement timeout |

The read-only users are created by the pipeline itself (`backend/setup_db.py`), so they exist
the same way locally and on Azure. Passwords live in `.env` (local) and `terraform.tfvars` /
Container App secrets (Azure) – never in Git.

---

## Tech stack

| Area | Tools |
|---|---|
| Ingestion | dlt |
| Transformation | pandas, dbt (dbt-postgres) |
| Orchestration | Dagster |
| Database | PostgreSQL 17 |
| Frontend | Streamlit, Plotly, pydeck |
| Chatbot | PydanticAI, Google Gemini (free tier, with fallback model) |
| Containers | Docker, Docker Compose |
| Cloud | Azure: PostgreSQL Flexible Server, Container Registry, Container Apps (+ Container Apps Job) |
| Infrastructure as Code | Terraform (azurerm) |
| Python tooling | uv |

---

## Repository structure

```
crop_analytics_de25/
├── backend/
│   ├── setup_db.py              # schemas + read-only users (first pipeline step)
│   ├── ingestion/pipeline.py    # dlt: CSV -> staging.crops
│   ├── transformations/         # pandas cleaning -> cleaned.crops
│   ├── orchestration/           # Dagster assets and definitions
│   ├── dbt/                     # models, seeds, tests, macros
│   └── docker/dbt/profiles.yml  # dbt connection (reads environment variables)
├── frontend/
│   ├── dashboard.py             # Streamlit app: charts, 3D map, chatbot
│   ├── chatbot_agent.py         # PydanticAI agent + SQL tool + instructions
│   ├── assets/                  # county borders (GeoJSON), mole icon
│   └── .streamlit/config.toml   # theme colours
├── infra/                       # Terraform for Azure
├── data/                        # source CSV (Jordbruksverket)
├── explorations/                # EDA notebook, county coordinate script
├── docker-compose.yaml
├── Dockerfile.backend / Dockerfile.frontend
└── run.sh                       # short commands (see below)
```

---

## Getting started

### Prerequisites

- [uv](https://docs.astral.sh/uv/) and Python 3.12
- [Docker Desktop](https://www.docker.com/products/docker-desktop/)
- For Azure: an Azure subscription, the [Azure CLI](https://learn.microsoft.com/cli/azure/) and [Terraform](https://developer.hashicorp.com/terraform)
- For the chatbot: a free Gemini API key from [Google AI Studio](https://aistudio.google.com)

On Windows, use **Git Bash** for the commands below.

### 1. Install and configure

```bash
git clone <repo-url>
cd crop_analytics_de25
uv sync
```

Create a `.env` file in the repo root (it is git-ignored). Use letters and digits only in passwords:

```env
# Admin user (pipeline)
POSTGRES_USER=cropadmin
POSTGRES_PASSWORD=<choose-a-password>
POSTGRES_DB=crops
POSTGRES_HOST=localhost
POSTGRES_PORT=5433
POSTGRES_SSLMODE=prefer

# Inside Docker, containers reach the database as db:5432
DOCKER_POSTGRES_HOST=db
DOCKER_POSTGRES_PORT=5432
COMPOSE_PROFILES=local-db

# Read-only users (created by the pipeline)
STREAMLIT_READER_PASSWORD=<choose-a-password>
CHATBOT_READER_PASSWORD=<choose-a-password>

# Chatbot
GEMINI_API_KEY=<your-key>
GEMINI_MODEL=gemini-3.5-flash
GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite
```

### 2. Run locally (database in Docker, Python on your machine)

Best while developing: code changes show up without rebuilding images.

```bash
./run.sh db          # start PostgreSQL (crop_db, port 5433)
./run.sh pipeline    # setup_db -> dlt -> cleaning -> dbt build + tests
cd frontend
uv run --env-file ../.env streamlit run dashboard.py   # http://localhost:8501
```

Do not run the local Streamlit/Dagster and `./run.sh up` at the same time: they use the same ports (8501, 3000).

### 3. Run everything in Docker

The same images that run on Azure.

```bash
./run.sh up          # db + Dagster + Streamlit
```

- Dashboard and chatbot: <http://localhost:8501>
- Dagster: <http://localhost:3000> → *Lineage* → **Materialize all** runs the pipeline inside the container

```bash
./run.sh logs frontend   # follow a container's output
./run.sh down            # stop everything (data is kept)
```

### All `./run.sh` commands

| Command | Does |
|---|---|
| `./run.sh db` / `db-stop` | start / stop the local database |
| `./run.sh db-reset` | **delete** all local data (asks first) |
| `./run.sh psql` | SQL shell in the local database |
| `./run.sh pipeline` | run the whole pipeline once |
| `./run.sh dagster` | Dagster UI locally (port 3000) |
| `./run.sh dbt` | `dbt build`; or any dbt command, e.g. `./run.sh dbt debug` |
| `./run.sh up` / `down` | the whole stack in Docker |
| `./run.sh logs [service]` | follow a container's logs |

---

## Deploy to Azure

Terraform creates the resource group, PostgreSQL 17, the Container Registry, a **Container Apps Job**
(`pipeline-dagster`, runs the pipeline once) and a **Container App** (`frontend`, Streamlit).

**1. Secrets:** create `infra/terraform.tfvars` (git-ignored):

```hcl
subscription_id           = "<azure-subscription-id>"
db_admin_password         = "<password>"
streamlit_reader_password = "<password>"
chatbot_reader_password   = "<password>"
gemini_api_key            = "<key>"
backend_image_tag         = "v1"
frontend_image_tag        = "v1"
```

**2. Build and push the images** (a new tag for every change, so Azure picks it up):

```bash
az login
az acr login --name registrycrop
docker build --platform linux/amd64 -f Dockerfile.backend  -t registrycrop.azurecr.io/backend:v1 .
docker build --platform linux/amd64 -f Dockerfile.frontend -t registrycrop.azurecr.io/frontend:v1 .
docker push registrycrop.azurecr.io/backend:v1
docker push registrycrop.azurecr.io/frontend:v1
```

**3. Create the infrastructure:**

```bash
cd infra
terraform init
terraform plan
terraform apply
```

**4. Run the pipeline once on Azure, and check it:**

```bash
az containerapp job start --name pipeline-dagster --resource-group rg-crop-analytics
az containerapp job execution list --name pipeline-dagster --resource-group rg-crop-analytics \
  --query "[].{name:name, status:properties.status}" -o table
```

**5. Open the app:** `terraform output frontend_url`

**Save money:** PostgreSQL is the only part that costs while idle. Stop it between work sessions
(Azure restarts it automatically after 7 days):

```bash
az postgres flexible-server stop  --name crop-analytics-psql-no --resource-group rg-crop-analytics
az postgres flexible-server start --name crop-analytics-psql-no --resource-group rg-crop-analytics
```

---

## The chatbot "Fråga Mullvaden"

A **PydanticAI agent** coordinates the language model (Google Gemini) and the database:
Gemini turns the question into SQL, the agent runs it safely on `chatbot.mart_chatbot`,
and Gemini writes the answer from the returned rows.

**The design principle:** *the instructions guide the model, the code guarantees safety.*

| Guaranteed by code | Guided by instructions |
|---|---|
| read-only database user, `chatbot` schema only | only answer about our data (no weather, prices, forecasts) |
| only `SELECT`, one query at a time | never invent numbers; say when data is missing |
| max 200 rows, 5 s query timeout | Sweden = national level, never sum counties |
| max 6 model calls per question, 20 questions per session, 30 s timeout | yield compared with the county's own 5-year normal |
| fallback to a lighter model when the main one is busy | answer in the language of the latest question |

Every answer shows the SQL it ran, so each number can be traced back to the data.

---

## Use of AI tools

Parts of this project were built with help from an LLM. Code that was not covered in the course
is marked in comments as LLM-generated, e.g. the pydeck 3D map, the county coordinate script
(geopandas) and parts of the chatbot.

---

## Limitations

- County coordinates are approximate centre points; the 5 former counties were placed by hand.
- The data has no weather or price information, so it shows *how much* was harvested, not *why*.
- Gemini's free tier has request limits shared by all users of the app.
- Terraform state is kept locally, so deployment is done by hand.

## Future work

- **CI/CD** with GitHub Actions: `terraform validate`, `dbt build` and `docker build` on every pull request;
  automatic deployment after a remote Terraform state.
- **SMHI weather data** per county, to explain good and bad years (e.g. the 2018 drought).
- **Charts from the chatbot**: the model picks the data and recommends a chart type, the user switches type with buttons.
- Prices from Jordbruksverket, to show crop value in kronor.

---

## Data source

Jordbruksverket – the Swedish Board of Agriculture: <https://jordbruksverket.se>.
County borders for the map: Statistics Sweden (SCB), *Digitala gränser*.
