import pandas as pd
import geopandas as gpd
import osmnx as ox
import networkx as nx
import folium
from shapely.geometry import Point
import matplotlib.colors as colors
import matplotlib.cm as cm
from folium.plugins import MarkerCluster

# Load evacuation shelters
evac_df = pd.read_csv("evac_control.csv")
evac_gdf = gpd.GeoDataFrame(
    evac_df,
    geometry=gpd.points_from_xy(evac_df.longitude, evac_df.latitude),
    crs='EPSG:4326'
)

# Center point in Nihonbashi, Chūō, Tokyo
center_lat, center_lon = 35.6812, 139.7742

# Load base networks
G_drive = ox.graph_from_point((center_lat, center_lon), dist=3000, network_type='drive', simplify=True)
G_walk = ox.graph_from_point((center_lat, center_lon), dist=3000, network_type='walk', simplify=True)

# Function to create a flood-adjusted network
def get_flood_adjusted_network(base_graph, inundation_gdf, threshold_depth):
    # Correctly assign the edges GeoDataFrame
    _, edges_gdf = ox.graph_to_gdfs(base_graph)
    
    # Reset the multi-index to make 'u', 'v', 'key' columns
    edges_gdf = edges_gdf.reset_index()
    
    # Ensure CRS matches for spatial join
    if edges_gdf.crs != inundation_gdf.crs:
        inundation_gdf = inundation_gdf.to_crs(edges_gdf.crs)
    
    # Perform spatial join with inundation data
    intersections = gpd.sjoin(edges_gdf, inundation_gdf, how='left', predicate='intersects')
    
    # Fill NaN depths with 0 (edges not flooded)
    intersections['depth'] = intersections['depth'].fillna(0)
    
    # Group by 'u', 'v', 'key' to get the maximum depth per edge
    max_depths = intersections.groupby(['u', 'v', 'key'])['depth'].max()
    
    # Filter passable edges (depth <= threshold)
    passable_edges = max_depths[max_depths <= threshold_depth].index.tolist()
    
    # Return subgraph with only passable edges
    return base_graph.edge_subgraph(passable_edges)

# Function to generate evacuation map for a flood scenario
def generate_evacuation_map(inundation_gdf, threshold_depth_walk=0.5, threshold_depth_drive=1.0, output_file="evacuation_map.html"):
    """
    Generates an evacuation map adjusted for a flood scenario.
    
    Parameters:
    - inundation_gdf: GeoDataFrame with inundation data
    - threshold_depth_walk: Depth threshold for walking (meters)
    - threshold_depth_drive: Depth threshold for driving (meters)
    - output_file: Name of the output HTML file
    """
    # Get adjusted networks
    G_walk_passable = get_flood_adjusted_network(G_walk, inundation_gdf, threshold_depth_walk)
    G_drive_passable = get_flood_adjusted_network(G_drive, inundation_gdf, threshold_depth_drive)
    
    # Find nearest nodes (using original graphs for simplicity; paths will fail if nodes are unreachable)
    orig_drive = ox.distance.nearest_nodes(G_drive, center_lon, center_lat)
    orig_walk = ox.distance.nearest_nodes(G_walk, center_lon, center_lat)
    evac_gdf['drive_node'] = evac_gdf.geometry.apply(lambda p: ox.distance.nearest_nodes(G_drive, p.x, p.y))
    evac_gdf['walk_node'] = evac_gdf.geometry.apply(lambda p: ox.distance.nearest_nodes(G_walk, p.x, p.y))
    
    # Compute shortest path lengths safely
    def safe_shortest_path_length(g, source, target, weight):
        try:
            return nx.shortest_path_length(g, source, target, weight=weight)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return float('inf')
    
    evac_gdf['drive_dist'] = evac_gdf['drive_node'].apply(
        lambda node: safe_shortest_path_length(G_drive_passable, orig_drive, node, weight='length')
    )
    evac_gdf['walk_dist'] = evac_gdf['walk_node'].apply(
        lambda node: safe_shortest_path_length(G_walk_passable, orig_walk, node, weight='length')
    )
    
    # Filter shelters with at least one reachable path
    reachable_gdf = evac_gdf[(evac_gdf['drive_dist'] != float('inf')) | (evac_gdf['walk_dist'] != float('inf'))].copy()
    
    # Create Folium map
    m = folium.Map(location=[center_lat, center_lon], zoom_start=15, tiles='cartodbpositron')
    folium.Marker([center_lat, center_lon], popup='Center of Nihonbashi', icon=folium.Icon(color='blue')).add_to(m)
    marker_cluster = MarkerCluster().add_to(m)
    
    # Add shelter markers
    for _, row in reachable_gdf.iterrows():
        folium.Marker(
            location=[row.latitude, row.longitude],
            popup=f"{row.Name}<br>Capacity: {row.Capacity}",
            icon=folium.Icon(color='gray', icon='info-sign')
        ).add_to(marker_cluster)
    
    # Add routes
    for _, row in reachable_gdf.iterrows():
        fg = folium.FeatureGroup(name=row.Name, show=False)
        try:
            drive_route = nx.shortest_path(G_drive_passable, orig_drive, row['drive_node'], weight='length')
            drive_coords = [(G_drive_passable.nodes[n]['y'], G_drive_passable.nodes[n]['x']) for n in drive_route]
            drive_length_km = nx.shortest_path_length(G_drive_passable, orig_drive, row['drive_node'], weight='length') / 1000
            folium.PolyLine(
                drive_coords, color='red', weight=6, opacity=0.9,
                tooltip=f"{row.Name} (Drive) - {drive_length_km:.2f} km"
            ).add_to(fg)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            print(f"No driving path for {row.Name} in this scenario")
        
        try:
            walk_route = nx.shortest_path(G_walk_passable, orig_walk, row['walk_node'], weight='length')
            walk_coords = [(G_walk_passable.nodes[n]['y'], G_walk_passable.nodes[n]['x']) for n in walk_route]
            walk_length_km = nx.shortest_path_length(G_walk_passable, orig_walk, row['walk_node'], weight='length') / 1000
            folium.PolyLine(
                walk_coords, color='blue', weight=6, opacity=0.9,
                tooltip=f"{row.Name} (Walk) - {walk_length_km:.2f} km"
            ).add_to(fg)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            print(f"No walking path for {row.Name} in this scenario")
        
        m.add_child(fg)
    
    # Bottleneck analysis on adjusted walking network
    edge_centrality = nx.edge_betweenness_centrality(G_walk_passable, k=1000, weight='length')
    top_pct = 0.01
    threshold = sorted(edge_centrality.values(), reverse=True)[int(len(edge_centrality) * top_pct)]
    top_edges = [edge for edge, val in edge_centrality.items() if val >= threshold]
    
    bottleneck_layer = folium.FeatureGroup(name="Potential Bottlenecks")
    for u, v, k in top_edges:
        edge_data = G_walk_passable[u][v][k]
        if 'geometry' in edge_data:
            points = [(pt[1], pt[0]) for pt in edge_data['geometry'].coords]
        else:
            points = [(G_walk_passable.nodes[u]['y'], G_walk_passable.nodes[u]['x']),
                      (G_walk_passable.nodes[v]['y'], G_walk_passable.nodes[v]['x'])]
        folium.PolyLine(
            locations=points,
            color='orange',
            weight=4,
            opacity=0.8,
            tooltip="High Traffic Likelihood"
        ).add_to(bottleneck_layer)
    bottleneck_layer.add_to(m)
    
    folium.LayerControl(collapsed=False).add_to(m)
    
    # Print distance table
    reachable_gdf['drive_km'] = (reachable_gdf['drive_dist'] / 1000).round(2)
    reachable_gdf['walk_km'] = (reachable_gdf['walk_dist'] / 1000).round(2)
    distance_table = reachable_gdf[['Name', 'drive_km', 'walk_km']]
    distance_table.columns = ['Shelter Name', 'Driving Distance (km)', 'Walking Distance (km)']
    print(f"\nDistance Table for Flood Scenario:")
    print(distance_table.to_string(index=False))
    
    # Save map
    m.save(output_file)
    print(f"Map saved as {output_file}")

# Example usage (you need to load your inundation data)
# Load inundation data for a specific scenario, e.g.:
# inundation_gdf = gpd.read_file("inundation_scenario1.geojson")
# For demonstration, assuming inundation_gdf is provided

# Simulate inundation data if not available (remove this in real use)
from shapely.geometry import Polygon
inundation_gdf = gpd.GeoDataFrame(
    {
        'geometry': [
            Polygon([(139.77, 35.68), (139.78, 35.68), (139.78, 35.67), (139.77, 35.67)]),
            Polygon([(139.76, 35.69), (139.77, 35.69), (139.77, 35.68), (139.76, 35.68)])
        ],
        'depth': [0.7, 1.2]  # Depths in meters
    },
    crs='EPSG:4326'
)

# Generate map for a scenario
generate_evacuation_map(
    inundation_gdf,
    threshold_depth_walk=0.5,    # Roads with depth > 0.5m impassable for walking
    threshold_depth_drive=1.0,  # Roads with depth > 1.0m impassable for driving
    output_file="evacuation_routes_flood_scenario1.html"
)