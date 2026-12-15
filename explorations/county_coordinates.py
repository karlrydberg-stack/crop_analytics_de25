'''After getting the "Digitala gränser" shape data from Statistikmyndigheten SCB, we need ***latitudes and longitudes*** for the maps.

SCB folder contains (suppressed the rest):

        .shp: the shapes themselves (the borders)
        .dbf: the table with attributes (county code, name)
        .shx: an index linking the two
        .prj: the coordinate system

The SCB files contain shapes, not points, so latitude/longitude cannot be read from them. They needed to be calculated.
We used LLM for it. 
Example:
    Each county's border as a list of corner points. Skåne has 151 corners, like (420135, 6254456). Those numbers use: SWEREF 99 TM, 
    are in metres and can be read like: "420 km east of a reference line and 6,254 km north of the equator.

    The calculation is made via:
        - The centroid (the center of a geometric shape): from the 151 corners, geopandas calculates the balance point of the shape.
    For Skåne: (412908, 6201750) metres.
    Conversion: those metres are translated to degrees with the official formulas for SWEREF 99 TM. 
    The result is lat 55.95, lon 13.61.
'''

from pathlib import Path

import geopandas as gpd

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCB_FILE = PROJECT_ROOT / "data" / "scb" / "LanSweref99TM" / "Lan_Sweref99TM_region.shp"

SEED_FILE = PROJECT_ROOT / "backend" / "dbt" / "seeds" / "county_regions.csv"
GEOJSON_FILE = PROJECT_ROOT / "frontend" / "assets" / "lan.geojson"

# --- SCB uses county codes; our data and seed use these names ---
CODE_TO_NAME = {
    "01": "Stockholm", "03": "Uppsala", "04": "Södermanland", "05": "Östergötland",
    "06": "Jönköping", "07": "Kronoberg", "08": "Kalmar", "09": "Gotland",
    "10": "Blekinge", "12": "Skåne", "13": "Halland", "14": "Västra Götaland",
    "17": "Värmland", "18": "Örebro", "19": "Västmanland", "20": "Dalarna",
    "21": "Gävleborg", "22": "Västernorrland", "23": "Jämtland",
    "24": "Västerbotten", "25": "Norrbotten",
}

# --- Former counties (until 1996/1997) are not in the SCB file ---
FORMER_COUNTIES = {
    "Malmöhus":           (55.70, 13.25),   
    "Kristianstad":       (56.05, 14.15),   
    "Göteborg och Bohus": (58.10, 11.95),   
    "Älvsborg":           (57.95, 12.60),   
    "Skaraborg":          (58.40, 13.85),   
}

# --- 1. Read the county shapes in metres ---
lan = gpd.read_file(SCB_FILE)

# --- Centre point of each county in metres ---
centres = lan.geometry.centroid

print(lan.crs)
print(lan[["LnKod", "LnNamn"]].assign(x_metres=centres.x.round(), y_metres=centres.y.round()))


# --- 2. Convert the centre points from SWEREF metres to latitude/longitude (coordinate system EPSG:4326) ---
# crs means Coordinate Reference System
centres_wgs84 = centres.to_crs(epsg=4326)       

# --- y for latitude and x for longitude
print(lan[["LnKod", "LnNamn"]].assign(
# --- rounded at 2 for the km precision 
    lat=centres_wgs84.y.round(2),
    lon=centres_wgs84.x.round(2),
))

# !!! when printing the list, we noticed that spelling is different, the counties have an "s" at the end
# will be fixed above the dict

# --- 3. One table: our county name + lat + lon ---
points = pd.DataFrame({
    "county_name": lan["LnKod"].map(CODE_TO_NAME),
    "lat": centres_wgs84.y.round(2),
    "lon": centres_wgs84.x.round(2),
})

former = pd.DataFrame(
    [(name, lat, lon) for name, (lat, lon) in FORMER_COUNTIES.items()],
    columns=["county_name", "lat", "lon"],
)
points = pd.concat([points, former], ignore_index=True)

print(points)

# --- 4. Add latitude and longitude to the seed ---
seed = pd.read_csv(SEED_FILE)

# --- If latitude or longitude already exist , remove them first ---
seed = seed.drop(columns=["lat", "lon"], errors="ignore")

seed = seed.merge(points, on="county_name", how="left")

seed.to_csv(SEED_FILE, index=False)
print(seed)
print(f"Wrote {len(seed)} counties to {SEED_FILE.name}")

# --- Borders needed to make it look better
# Export the county borders (not exact) for the map
borders = lan[["LnKod"]].copy()
borders["county_name"] = borders["LnKod"].map(CODE_TO_NAME)
# simplify: keep points at least 1 km apart
borders["geometry"] = lan.geometry.simplify(1000)
borders = borders.set_geometry("geometry").to_crs(epsg=4326)

borders.to_file(GEOJSON_FILE, driver="GeoJSON")
print(f"Wrote {len(borders)} county borders to {GEOJSON_FILE.name}")



'''
=== Reminder of the heavy lifting here ===

The flow, we:
- got the borders from SCB
- needed to calculate the center for each county using geopandas
- converted those points from metres to latitude/longitude (EPSG:4326)
- neded to match SCB counties names to our index AND remove the "s" at the end 
- added the 5 former counties 
- added latitude and longitude (2 columns) to the seed (dbt) county_regions.csv for each region
- to rerun it, do: explorations/county_coordinates.py) 
'''

