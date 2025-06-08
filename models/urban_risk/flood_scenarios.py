import geopandas as gpd
import numpy as np
from shapely.geometry import Polygon
import folium

# Function to generate flood map with depth categories and colors
def generate_evacuation_map(flood_gdf, output_file="evacuation_routes_flood_scenario.html"):
    # Center the map on the flood area
    centroid = flood_gdf.geometry.centroid.iloc[0]
    m = folium.Map(location=[centroid.y, centroid.x], zoom_start=15, tiles="CartoDB positron")

    # Depth categories and colors matching the provided scheme
    depth_categories = [
        (0.0, 0.5, 'lightyellow', 'Minimal Flooding'),
        (0.5, 3.0, 'yellow', 'Moderate Flooding'),
        (3.0, 5.0, '#FFA500', 'Significant Flooding'),  # Light orange approximated
        (5.0, 10.0, 'orange', 'Severe Flooding'),
        (10.0, 20.0, 'red', 'Extreme Flooding'),
        (20.0, float('inf'), 'purple', 'Catastrophic Flooding')
    ]

    # Style function for depth-based coloring
    def style_function(feature):
        depth = feature['properties']['depth']
        for min_depth, max_depth, color, _ in depth_categories:
            if min_depth <= depth < max_depth:
                return {'fillColor': color, 'color': 'black', 'weight': 1, 'fillOpacity': 0.6}
        return {'fillColor': 'grey', 'color': 'black', 'weight': 1, 'fillOpacity': 0.6}

    # Add flood layer to the map
    folium.GeoJson(
        flood_gdf,
        style_function=style_function,
        tooltip=folium.GeoJsonTooltip(fields=['depth'], aliases=['Flood Depth (m)'])
    ).add_to(m)

    # Add legend
    legend_html = """
    <div style="position: fixed; bottom: 50px; left: 50px; z-index: 1000; background-color: white; padding: 10px; border: 2px solid grey;">
        <p><strong>Flood Depth Legend</strong></p>
    """
    for min_depth, max_depth, color, description in depth_categories:
        if max_depth == float('inf'):
            label = f"{description} (>{min_depth}m)"
        else:
            label = f"{description} ({min_depth}–{max_depth}m)"
        legend_html += f"<p><span style='color:{color};'>■</span> {label}</p>"
    legend_html += "</div>"
    m.get_root().html.add_child(folium.Element(legend_html))

    # Save the map
    m.save(output_file)
    print(f"Flood map saved as {output_file}")

# Define flood scenarios with varying depth parameters
scenarios = [
    {
        "name": "minor",
        "base_depth": 0.1,
        "coefficient": 5,
        "decay_rate": 0.001,
        "max_depth": 5.0
    },
    {
        "name": "moderate",
        "base_depth": 0.5,
        "coefficient": 10,
        "decay_rate": 0.001,
        "max_depth": 10.0
    },
    {
        "name": "severe",
        "base_depth": 0.5,
        "coefficient": 20,
        "decay_rate": 0.001,
        "max_depth": 25.0
    }
]

# Load GeoJSON for Nihonbashi area
geojson_gdf = gpd.read_file("nihonbashi.geojson")
polygon = geojson_gdf.geometry.iloc[0]
min_lon, min_lat, max_lon, max_lat = polygon.bounds
step = 0.00025  # Grid step size (~25m)
river_lon = max_lon  # River on eastern side

# Function to generate inundation GeoDataFrame for a given scenario
def generate_inundation_gdf(scenario):
    polygons = []
    depths = []
    base_depth = scenario["base_depth"]
    coefficient = scenario["coefficient"]
    decay_rate = scenario["decay_rate"]
    max_depth = scenario["max_depth"]

    for lon in np.arange(min_lon, max_lon, step):
        for lat in np.arange(min_lat, max_lat, step):
            grid_poly = Polygon([
                (lon, lat),
                (lon + step, lat),
                (lon + step, lat + step),
                (lon, lat + step)
            ])
            intersection = grid_poly.intersection(polygon)
            if not intersection.is_empty:
                centroid_lon = intersection.centroid.x
                distance_from_river = river_lon - centroid_lon
                depth = base_depth + coefficient * np.exp(-distance_from_river / decay_rate)
                depth = min(depth, max_depth)
                polygons.append(intersection)
                depths.append(depth)

    return gpd.GeoDataFrame(
        {'geometry': polygons, 'depth': depths},
        crs='EPSG:4326'
    )

# Generate and save flood data for each scenario
for scenario in scenarios:
    inundation_gdf = generate_inundation_gdf(scenario)
    # Save inundation GeoDataFrame as GeoJSON
    inundation_gdf.to_file(f"scenario_geojson/inundation_{scenario['name']}.geojson", driver='GeoJSON')
    # Generate and save flood map
    output_file = f"scenario_html/flood_map_{scenario['name']}.html"
    generate_evacuation_map(inundation_gdf, output_file=output_file)