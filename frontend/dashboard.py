# # uv run --env-file .env streamlit run frontend/dashboard.py

import os

# --- Added for one page design ---
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pydantic_ai.exceptions import FallbackExceptionGroup, ModelHTTPError, UsageLimitExceeded
from pydantic_ai.usage import UsageLimits
from chatbot_agent import ChatDeps, build_agent, create_chatbot_engine
# --- design end ---

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import URL, create_engine, text

import pydeck as pdk  
import json
from pathlib import Path
import math

st.set_page_config(page_title="Crop Analytics DE25", page_icon="🌾", layout="wide")

# --- Rebuilt from the star schema, + region and crop_group from the dbt seeds.
CROPS_QUERY = """
select
    c.county_code,
    c.county_name   as "Län",
    c.geography_type,
    c.region,
    c.lat,
    c.lon,
    cr.crop_name    as "Gröda",
    cr.crop_group,
    y.year          as "År",
    f.area_ha,
    f.harvest_ton,
    f.yield_ton_ha
from warehouse.fact_crop_yield as f
join warehouse.dim_counties as c  on f.county_key = c.county_key
join warehouse.dim_crops    as cr on f.crop_key   = cr.crop_key
join warehouse.dim_years    as y  on f.year_key   = y.year_key
order by y.year, c.county_code, cr.crop_name
"""
# --- County borders for the 3D map (made by explorations/county_coordinates.py) ---
BORDERS_FILE = Path(__file__).resolve().parent / "assets" / "lan.geojson"
RENE_FILE = Path(__file__).resolve().parent / "assets" / "mullvad.svg"

@st.cache_resource
def get_engine():
    """One database connection pool for the whole app (read-only user)."""
    url = URL.create(
        drivername="postgresql+psycopg",
        username=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        host=os.environ["POSTGRES_HOST"],
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        database=os.environ["POSTGRES_DB"],
        query={"sslmode": os.getenv("POSTGRES_SSLMODE", "prefer")},
    )
    return create_engine(url)


@st.cache_data(ttl=3600)
def load_crops() -> pd.DataFrame:
    """Read the crop data once, then keep it cached for an hour."""
    with get_engine().connect() as conn:
        return pd.read_sql(text(CROPS_QUERY), conn)

@st.cache_data
def load_borders() -> dict:
    """Read the county borders once (GeoJSON)."""
    return json.loads(BORDERS_FILE.read_text(encoding="utf-8"))

# --- As per above, helpers for the design ---
# Chatbot "Fråga Mullvaden" moved from its page ---
# Protection to stay in the free quota: 20 questions per session, max 6 Gemini calls per question ---
MAX_QUESTIONS_PER_SESSION = 20
LIMITS = UsageLimits(request_limit=6)


@st.cache_resource
def get_agent():
    return build_agent()


@st.cache_resource
def get_chat_engine():
    """Separate engine for the chatbot (chatbot_reader, read-only)."""
    return create_chatbot_engine()


def ask_agent(question, deps):
    """Run the agent in its own thread with its own event loop
    (Streamlit may already have a loop running in the page thread)."""
    agent = get_agent()
    history = st.session_state.history

    def _run():
        return asyncio.run(
            agent.run(question, deps=deps, message_history=history, usage_limits=LIMITS)
        )

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_run).result()


# --- Chat status: kept between reruns ---
if "chat" not in st.session_state:
    st.session_state.chat = []      # what we show: dicts with role / content / sql
    st.session_state.history = []   # what the model remembers
    st.session_state.asked = 0
# --- End of the helpers for one page design ---


# --- Page layout: less space at the top, white cards on the beige background ---
st.markdown("""
<style>
[data-testid="stMainBlockContainer"] { padding-top: 1.5rem; padding-bottom: 1rem; }
.st-key-card_map, .st-key-card_chart, .st-key-card_chat {
    background: #ffffff;
    border-radius: 14px;
    padding: 1rem 1.25rem;
    box-shadow: 0 2px 10px rgba(0, 0, 0, 0.08);
}
</style>
""", unsafe_allow_html=True)

st.markdown(
    "<h1 style='text-align:center; margin:0 0 0.5rem 0;'>🌾 Crop Analytics – Jordbruksverket 1965–2025</h1>",
    unsafe_allow_html=True,
)
# --- End of page layout ---



# first test for title
#st.title("🌾 Crop Analytics – Jordbruksverket 1965–2025") 

# --- Removig theses 2 lines/table for the design test ---
# df = load_crops()
# st.dataframe(df.astype("string").fillna("saknas"))

df = load_crops()
left, right = st.columns(2, gap="large")
card_map = left.container(key="card_map")
card_chart = right.container(key="card_chart")
card_chat = right.container(key="card_chat")

st.markdown("---")
st.caption(
    "📊 **Data Source:** [Jordbruksverket (Swedish Board of Agriculture)](https://jordbruksverket.se) | Crop Analytics DE25"
)

# --- Test to compare in a chart line the evolution of each crop when available ---
# --- Question: how much does Sweden harvest?

TOTALS = ["Spannmål totalt", "Slåttervall, total vallskörd"]


GROUPS = {
    "Spannmål": ["Höstvete", "Vårvete", "Råg", "Höstkorn", "Vårkorn", "Havre",
                 "Rågvete", "Höstrågvete", "Vårrågvete", "Blandsäd", "Majs"],
    "Oljeväxter": ["Höstraps", "Vårraps", "Höstrybs", "Vårrybs", "Oljelin"],
    "Baljväxter": ["Ärter", "Åkerbönor"],
    "Rotfrukter": ["Matpotatis", "Potatis för stärkelse", "Sockerbetor"],
    "Vall och foder": ["Slåttervall, första skörd", "Slåttervall, återväxt",
                       "Stråsädesgrödor (exkl. majs) till grönfoder",
                       "Majs till grönfoder", "Andra ettåriga grödor till grönfoder"],
}
#with right:
with card_chart:
    st.subheader("Grödor – utveckling sedan 1965")

    # --- National level only, no totals ---
    riket = df[(df["Län"] == "Riket") & (~df["Gröda"].isin(TOTALS))]

    group = st.radio("Grupp", ["Alla"] + list(GROUPS), horizontal=True)
    if group != "Alla":
        riket = riket[riket["Gröda"].isin(GROUPS[group])]

    view = st.radio("Visa", ["Skörd (ton)", "Index (första år = 100)"], horizontal=True)

    plot = riket.dropna(subset=["harvest_ton"]).sort_values("År")
    y = "harvest_ton"
    if view.startswith("Index"):
        first = plot.groupby("Gröda")["harvest_ton"].transform("first")
        plot = plot.assign(index=plot["harvest_ton"] / first * 100)
        y = "index"

    fig = px.line(plot, x="År", y=y, color="Gröda",
                labels={"harvest_ton": "Skörd (ton)", "index": "Index", "År": ""})
    fig.update_layout(legend_title_text="", hovermode="x unified")
    st.plotly_chart(fig, width="stretch")

with card_chat:
    # --- Moved Chatbot here below ---
    icon, title = st.columns([1, 7], vertical_alignment="center")
    icon.image(str(RENE_FILE), width=60)
    title.subheader("Fråga Mullvaden")
    st.caption("Fråga om svenska grödor 1965–2025 / Ask about Swedish crops 1965–2025")


    with st.expander("Visa chatbox", expanded=False):
        messages = st.container(height=260, border=False, autoscroll=True)
        question = st.chat_input("Skriv din fråga… / Type your question…")
    #messages = st.container(height=260, border=True, autoscroll=True)    # scrolling box for the conversation
    #question = st.chat_input("Skriv din fråga… / Type your question…")   # inside a column: stays under the box

    with messages:
        # --- Show the conversation so far ---
        for msg in st.session_state.chat:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])
                if msg.get("sql"):
                    with st.expander("SQL"):
                        for q in msg["sql"]:
                            st.code(q, language="sql")

        # --- New question ---
        if question:
            st.session_state.chat.append({"role": "user", "content": question})
            with st.chat_message("user"):
                st.markdown(question)

            with st.chat_message("assistant"):
                sql_used: list[str] = []
                if st.session_state.asked >= MAX_QUESTIONS_PER_SESSION:
                    answer = "You have reached the question limit for this session. Reload the page later."
                else:
                    deps = ChatDeps(engine=get_chat_engine())
                    try:
                        with st.spinner("Thinking…"):
                            result = ask_agent(question, deps)
                        answer = result.output
                        st.session_state.history = result.all_messages()
                        st.session_state.asked += 1
                    except ModelHTTPError as exc:
                        if exc.status_code == 429:
                            answer = "The chatbot is busy (free quota reached). Try again in a minute."
                        else:
                            answer = f"The language model returned an error ({exc.status_code}). Try again."
                    except UsageLimitExceeded:
                        answer = "That question needed too many steps. Try asking it more simply."
                    except FallbackExceptionGroup:
                        answer = "The language models are busy right now. Try again in a minute."
                    except Exception as exc:
                        answer = f"Something went wrong ({exc.__class__.__name__}). Try again in a minute."
                    sql_used = deps.queries

                st.markdown(answer)
                if sql_used:
                    with st.expander("SQL"):
                        for q in sql_used:
                            st.code(q, language="sql")

            st.session_state.chat.append({"role": "assistant", "content": answer, "sql": sql_used})


# # --- Other question that we answer ---
# st.header("De sista 20: Höstsådda grödor tar över från vårsådda")

# TOTALS = ["Spannmål totalt", "Slåttervall, total vallskörd", "Slåttervall, återväxt"]

# area = df[(df["Län"] == "Riket") & (~df["Gröda"].isin(TOTALS))].dropna(subset=["area_ha"])
# area = area[~((area["Gröda"] == "Rågvete") & (area["År"] >= 2015))]

# # --- It is the average of the 3 years ---
# start = area[area["År"].between(2002, 2004)].groupby("Gröda")["area_ha"].mean()
# end = area[area["År"].between(2023, 2025)].groupby("Gröda")["area_ha"].mean()

# # --- and drops crops that don’t exist in both periods (sugar beet and the fodder crops start later) ---
# # from biggest loss to biggest gain
# change = (end - start).dropna().round(-1).sort_values().reset_index(name="diff_ha")
# change["Riktning"] = change["diff_ha"].map(lambda v: "Ökning" if v > 0 else "Minskning")

# fig = px.bar(
#     change, x="diff_ha", y="Gröda", orientation="h", color="Riktning",
#     color_discrete_map={"Ökning": "#2a78d6", "Minskning": "#eb6834"},
#     labels={"diff_ha": "Förändring i areal (hektar)", "Gröda": ""},
# )
# fig.update_traces(hovertemplate="%{y}: %{x:+,.0f} ha<extra></extra>")
# fig.update_layout(legend_title_text="", height=600)
# st.plotly_chart(fig, width="stretch")
# st.caption("Genomsnittlig areal 2023–2025 jämfört med 2002–2004, riket.")

#with left:
with card_map:
    # --- Map: where/what grew? ---
    st.subheader("Var/vad odlas? – Karta per län")
    VIEW = st.radio("Vy", ["Alla län – en gröda", "Ett län – alla grödor"], horizontal=True, label_visibility="collapsed",)

    # --- County borders: used by both views ---
    borders_layer = pdk.Layer(
        "GeoJsonLayer",
        data=load_borders(),
        stroked=True,                       # draw the outline
        filled=True,                        # light fill, so Sweden stands out
        get_fill_color=[245, 243, 235, 255],
        get_line_color=[60, 60, 60, 255],   # dark grey borders
        line_width_min_pixels=1,            # always at least 1 pixel, at any zoom
    )


    if VIEW == "Alla län – en gröda":

    # --- The user chooses what to show ---
        MAP_TOTALS = ["Spannmål totalt", "Slåttervall, total vallskörd", "Slåttervall, återväxt"]
        crops = sorted(df.loc[~df["Gröda"].isin(MAP_TOTALS), "Gröda"].unique())

        col1, col2, col3 = st.columns(3)
        CROP = col1.selectbox("Gröda", crops, index=crops.index("Höstvete"))
        MEASURE = col2.radio("Visa", ["Skörd (ton)", "Areal (ha)"], horizontal=True)
        YEAR = col3.slider("År", int(df["År"].min()), int(df["År"].max()), 2025)

        value_col = "harvest_ton" if MEASURE == "Skörd (ton)" else "area_ha"
        unit = "ton" if value_col == "harvest_ton" else "ha"

    # One row per county for this crop and year
        map_df = df[
        (df["geography_type"] == "county")
        & (df["Gröda"] == CROP)
        & (df["År"] == YEAR)
        ][["Län", "lat", "lon", value_col]].dropna()


    # --- Largest value for this crop in ANY year and county: the same scale for every year ---
        max_all_years = df[
        (df["geography_type"] == "county") & (df["Gröda"] == CROP)
        ][value_col].max()

        share = map_df[value_col] / max_all_years           # between 0 and 1
        map_df["height"] = share * 200_000                   # the record since 1965 = 200 km
    # --- Colour from light green (small) to dark green (large), with the same scale as the height ---
        map_df["color"] = [
        [int(200 - 170 * s), int(230 - 120 * s), int(160 - 130 * s), 220] for s in share
        ]
    # --- Text for the tooltip: "946 400 ton" ---
        map_df["label"] = map_df[value_col].map(lambda v: f"{v:,.0f}".replace(",", " ")) + f" {unit}"

    # --- Layer 1: county borders (flat, under the columns) ---
        borders_layer = pdk.Layer(
        "GeoJsonLayer",
        data=load_borders(),
        stroked=True,                       # draw the outline
        filled=True,                        # light fill, so Sweden stands out
        get_fill_color=[245, 243, 235, 255],
        get_line_color=[60, 60, 60, 255],   # dark grey borders
        line_width_min_pixels=1,            # always at least 1 pixel, at any zoom
        )

        layer = pdk.Layer(
    # one 3D column per row
        "ColumnLayer",                   
        data=map_df,
        get_position=["lon", "lat"],      
        get_elevation="height",     
        elevation_scale=1,                
        radius=15_000,                      # column width: 15 km
        get_fill_color="color",
        pickable=True,                      # needed for the hover tooltip
        )

        view = pdk.ViewState(
        latitude=62, longitude=16,          # centre of Sweden
        zoom=4,
        pitch=50,                           # tilt the camera: 0 = from above, 50 = at an angle
        )

        st.pydeck_chart(pdk.Deck(
        #layers=[layer],
        layers=[borders_layer, layer],
        initial_view_state=view,
        map_provider=None,                  # no background
        tooltip={"text": "{Län}\n{label}"},
        ), height=560)

        st.caption(f"{CROP} {YEAR}: {MEASURE.lower()} per län. Samma skala för alla år "
            "(högsta stapeln = högsta värdet sedan 1965). Högerklicka och dra för att vrida kartan.")

    # --- Exact numbers: 3D heights are hard to read precisely ---
        top = (
        map_df.sort_values(value_col, ascending=False)[["Län", value_col]]
        .rename(columns={value_col: MEASURE})
    )   
        with st.expander("Visa siffror"):                   # saving place, making it "foldable"
            st.dataframe(top, hide_index=True)
        #st.dataframe(top, hide_index=True)

    else:
        # --- One county with all crops ---
        MAP_TOTALS = ["Spannmål totalt", "Slåttervall, total vallskörd", "Slåttervall, återväxt"]
        county_names = sorted(df.loc[df["geography_type"] == "county", "Län"].unique())

        col1, col2, col3 = st.columns(3)
        COUNTY = col1.selectbox("Län", county_names, index=county_names.index("Skåne"))
        MEASURE = col2.radio("Visa", ["Skörd (ton)", "Areal (ha)"], horizontal=True, key="measure_county")
        YEAR = col3.slider("År", int(df["År"].min()), int(df["År"].max()), 2020, key="year_county")

        value_col = "harvest_ton" if MEASURE == "Skörd (ton)" else "area_ha"

        # One row per crop for this county and year (no total rows: no double counting)
        county_df = df[
            (df["Län"] == COUNTY)
            & (df["År"] == YEAR)
            & (~df["Gröda"].isin(MAP_TOTALS))
        ][["Gröda", "crop_group", "lat", "lon", value_col]].dropna()

        if county_df.empty:
            st.info(f"Ingen data för {COUNTY} år {YEAR}. (Tidigare län finns bara till 1996/1997.)")
        else:
            unit = "ton" if value_col == "harvest_ton" else "ha"
            county_df = county_df.sort_values(value_col, ascending=False).reset_index(drop=True)
            lat0, lon0 = county_df["lat"].iloc[0], county_df["lon"].iloc[0]   # the county's centre

            # --- Place the crops on a small grid around the centre (biggest crop first) ---
            PER_ROW = 5        # 5 columns per row
            STEP_KM = 12       # 12 km between columns
            n_rows = math.ceil(len(county_df) / PER_ROW)
            row = county_df.index // PER_ROW
            col = county_df.index % PER_ROW
            km_per_deg_lon = 111 * math.cos(math.radians(lat0))    # 1 degree east = fewer km further north
            county_df["lat"] = lat0 + (row - (n_rows - 1) / 2) * STEP_KM / 111
            county_df["lon"] = lon0 + (col - (PER_ROW - 1) / 2) * STEP_KM / km_per_deg_lon

            # --- Height: the biggest crop in this county and year = 60 km ---
            county_df["height"] = county_df[value_col] / county_df[value_col].max() * 60_000

            # --- Colour per crop group (from the crop_groups seed) ---
            GROUP_COLORS = {
                "Spannmål":       [230, 170, 40, 230],   # golden
                "Oljeväxter":     [240, 220, 60, 230],   # yellow
                "Baljväxter":     [120, 180, 80, 230],   # light green
                "Rotfrukter":     [150, 95, 60, 230],    # brown
                "Vall och foder": [50, 120, 60, 230],    # dark green
            }
            county_df["color"] = county_df["crop_group"].map(
                lambda g: GROUP_COLORS.get(g, [150, 150, 150, 230])   # grey if unknown
            )
            county_df["label"] = (
                county_df[value_col].map(lambda v: f"{v:,.0f}".replace(",", " ")) + f" {unit}"
            )

            crops_layer = pdk.Layer(
                "ColumnLayer",
                data=county_df,
                get_position=["lon", "lat"],
                get_elevation="height",
                elevation_scale=1,
                radius=4_000,                  # thinner columns: 4 km
                get_fill_color="color",
                pickable=True,
            )

            county_view = pdk.ViewState(latitude=lat0, longitude=lon0, zoom=7, pitch=50)

            st.pydeck_chart(pdk.Deck(
                layers=[borders_layer, crops_layer],
                initial_view_state=county_view,
                map_provider=None,
                tooltip={"text": "{Gröda} ({crop_group})\n{label}"},
                ),height=560)
            st.caption(f"{COUNTY} {YEAR}: {MEASURE.lower()} per gröda. Färg = grödgrupp, "
                    "högsta stapeln = största grödan i länet.")

            # --- Exact numbers ---
            st.dataframe(
                county_df[["Gröda", "crop_group", "label"]]
                .rename(columns={"crop_group": "Grupp", "label": MEASURE}),
                hide_index=True,
            )