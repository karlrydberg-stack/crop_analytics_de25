'''After getting the "Digitala gränser" shape data from Statistikmyndigheten SCB containing:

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

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCB_FILE = PROJECT_ROOT / "data" / "scb" / "LanSweref99TM" / "Lan_Sweref99TM_region.shp"

# --- 1. Read the county shapes in metres ---
lan = gpd.read_file(SCB_FILE)

# --- Centre point of each county in metres ---
centres = lan.geometry.centroid

print(lan.crs)
print(lan[["LnKod", "LnNamn"]].assign(x_metres=centres.x.round(), y_metres=centres.y.round()))

