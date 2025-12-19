#!/usr/bin/env python3
"""
Process ACLED conflict data to payam (admin3) level using spatial joins.
This script matches ACLED event coordinates to admin3 boundaries and creates
a preprocessed ward_conflict_data.csv file for the dashboard.
"""

import sys
import geopandas as gpd
import pandas as pd
from pathlib import Path
import zipfile
import tempfile
import shutil
import warnings
warnings.filterwarnings('ignore')

# Check if we're in the virtual environment
def check_environment():
    """Check if required packages are available"""
    try:
        import geopandas
        import pandas
        import shapely
        return True
    except ImportError as e:
        print("=" * 60)
        print("ERROR: Required packages not found in current Python environment")
        print("=" * 60)
        print(f"Missing: {e}")
        print("\nPlease activate the virtual environment first:")
        print("  source venv/bin/activate")
        print("\nOr run with venv Python directly:")
        print(f"  {Path(__file__).parent / 'venv/bin/python'} {__file__}")
        print("=" * 60)
        return False

if not check_environment():
    sys.exit(1)

print("=" * 60)
print("Processing ACLED Conflict Data to Payam Level")
print("=" * 60)

# Paths
DATA_PATH = Path("data/")
PROCESSED_PATH = DATA_PATH / "processed"
ACLED_FILE = Path("acled_South_Sudan.csv")
GDB_ZIP = Path("ssd_adminboundaries_candidate.gdb.zip")
OUTPUT_FILE = PROCESSED_PATH / "ward_conflict_data.csv"

# Ensure output directory exists
PROCESSED_PATH.mkdir(parents=True, exist_ok=True)

# Step 1: Load ACLED data
print("\n1. Loading ACLED conflict data...")
if not ACLED_FILE.exists():
    print(f"❌ Error: ACLED data file not found: {ACLED_FILE}")
    sys.exit(1)

acled_df = pd.read_csv(ACLED_FILE)
print(f"   ✓ Loaded {len(acled_df):,} events")

# Step 2: Filter for events with fatalities (BRD events)
print("\n2. Filtering for events with fatalities...")
brd_events = acled_df[
    (~acled_df['event_type'].isin(['Protests', 'Riots'])) &
    (acled_df['fatalities'] > 0)
].copy()
print(f"   ✓ Filtered to {len(brd_events):,} events with fatalities")

# Step 3: Convert event_date to datetime and extract year/month
print("\n3. Processing dates...")
brd_events['event_date'] = pd.to_datetime(brd_events['event_date'])
brd_events['month'] = brd_events['event_date'].dt.month
brd_events['year'] = brd_events['event_date'].dt.year
print(f"   ✓ Date range: {brd_events['event_date'].min()} to {brd_events['event_date'].max()}")

# Step 4: Categorize violence type
print("\n4. Categorizing violence types...")
def categorize_violence(interaction):
    if pd.isna(interaction):
        return 'unknown'
    interaction_lower = str(interaction).lower()
    if 'state forces' in interaction_lower:
        return 'state'
    else:
        return 'nonstate'

brd_events['violence_type'] = brd_events['interaction'].apply(categorize_violence)
print(f"   ✓ State violence: {(brd_events['violence_type'] == 'state').sum():,} events")
print(f"   ✓ Non-state violence: {(brd_events['violence_type'] == 'nonstate').sum():,} events")

# Step 5: Convert to GeoDataFrame
print("\n5. Converting events to geographic points...")
# Drop rows with missing coordinates
brd_events_geo = brd_events.dropna(subset=['latitude', 'longitude']).copy()
print(f"   ✓ Events with coordinates: {len(brd_events_geo):,}")

# Create GeoDataFrame
events_gdf = gpd.GeoDataFrame(
    brd_events_geo,
    geometry=gpd.points_from_xy(brd_events_geo.longitude, brd_events_geo.latitude),
    crs="EPSG:4326"
)
print(f"   ✓ Created GeoDataFrame with {len(events_gdf):,} points")

# Step 6: Load admin3 (payam) boundaries from GDB
print("\n6. Loading admin3 (payam) boundaries from GDB...")
if not GDB_ZIP.exists():
    print(f"❌ Error: GDB file not found: {GDB_ZIP}")
    sys.exit(1)

# Extract GDB from zip
temp_dir = tempfile.mkdtemp()
try:
    with zipfile.ZipFile(GDB_ZIP, 'r') as zip_ref:
        zip_ref.extractall(temp_dir)
    
    # Find the .gdb directory
    gdb_dir = next(Path(temp_dir).glob("*.gdb"))
    print(f"   ✓ Extracted GDB: {gdb_dir.name}")
    
    # Read admin3 layer
    import fiona
    layers = fiona.listlayers(str(gdb_dir))
    admin3_layer = next(layer for layer in layers if 'adm3' in layer.lower())
    print(f"   ✓ Found admin3 layer: {admin3_layer}")
    
    admin3_gdf = gpd.read_file(str(gdb_dir), layer=admin3_layer)
    print(f"   ✓ Loaded {len(admin3_gdf):,} payams")
    
    # Standardize column names
    col_map = {}
    for col in admin3_gdf.columns:
        col_upper = col.upper()
        if 'ADM3_PCODE' in col_upper or 'ADM3PCODE' in col_upper.replace('_', ''):
            col_map[col] = 'ADM3_PCODE'
        elif 'ADM3_EN' in col_upper or 'ADM3_EN' in col_upper.replace('_', ''):
            col_map[col] = 'ADM3_EN'
        elif 'ADM2_PCODE' in col_upper or 'ADM2PCODE' in col_upper.replace('_', ''):
            col_map[col] = 'ADM2_PCODE'
        elif 'ADM2_EN' in col_upper or 'ADM2_EN' in col_upper.replace('_', ''):
            col_map[col] = 'ADM2_EN'
        elif 'ADM1_PCODE' in col_upper or 'ADM1PCODE' in col_upper.replace('_', ''):
            col_map[col] = 'ADM1_PCODE'
        elif 'ADM1_EN' in col_upper or 'ADM1_EN' in col_upper.replace('_', ''):
            col_map[col] = 'ADM1_EN'
    
    admin3_gdf = admin3_gdf.rename(columns=col_map)
    
    # Ensure CRS match
    if admin3_gdf.crs != events_gdf.crs:
        print(f"   ℹ Reprojecting boundaries from {admin3_gdf.crs} to {events_gdf.crs}")
        admin3_gdf = admin3_gdf.to_crs(events_gdf.crs)
    
    # Keep only necessary columns
    keep_cols = ['ADM3_PCODE', 'ADM3_EN', 'ADM2_PCODE', 'ADM2_EN', 'ADM1_PCODE', 'ADM1_EN', 'geometry']
    admin3_gdf = admin3_gdf[[col for col in keep_cols if col in admin3_gdf.columns]]
    
finally:
    # Clean up temp directory
    shutil.rmtree(temp_dir)

# Step 7: Spatial join - assign each event to a payam
print("\n7. Performing spatial join (this may take a moment)...")
print("   ℹ Matching", len(events_gdf), "events to", len(admin3_gdf), "payams...")

events_with_payam = gpd.sjoin(
    events_gdf,
    admin3_gdf,
    how='left',
    predicate='within'
)

# Count how many events were matched
matched = events_with_payam['ADM3_PCODE'].notna().sum()
unmatched = len(events_with_payam) - matched
print(f"   ✓ Matched: {matched:,} events ({matched/len(events_with_payam)*100:.1f}%)")
print(f"   ℹ Unmatched: {unmatched:,} events ({unmatched/len(events_with_payam)*100:.1f}%)")

# Step 8: Aggregate by payam, year, month, and violence type
print("\n8. Aggregating events by payam, time, and violence type...")

# Keep only matched events
events_matched = events_with_payam[events_with_payam['ADM3_PCODE'].notna()].copy()

# Aggregate
aggregated = events_matched.groupby(
    ['ADM3_PCODE', 'ADM3_EN', 'ADM2_PCODE', 'ADM2_EN', 'ADM1_PCODE', 'ADM1_EN', 'year', 'month', 'violence_type'],
    as_index=False
).agg({'fatalities': 'sum'})

print(f"   ✓ Created {len(aggregated):,} aggregated records")

# Step 9: Pivot to create state and nonstate columns
print("\n9. Pivoting violence types...")
pivoted = aggregated.pivot_table(
    index=['ADM3_PCODE', 'ADM3_EN', 'ADM2_PCODE', 'ADM2_EN', 'ADM1_PCODE', 'ADM1_EN', 'year', 'month'],
    columns='violence_type',
    values='fatalities',
    fill_value=0
).reset_index()

# Flatten column names
pivoted.columns.name = None

# Rename violence type columns to match expected format
rename_map = {}
if 'state' in pivoted.columns:
    rename_map['state'] = 'ACLED_BRD_state'
if 'nonstate' in pivoted.columns:
    rename_map['nonstate'] = 'ACLED_BRD_nonstate'
if 'unknown' in pivoted.columns:
    rename_map['unknown'] = 'ACLED_BRD_unknown'

pivoted = pivoted.rename(columns=rename_map)

# Ensure both state and nonstate columns exist
if 'ACLED_BRD_state' not in pivoted.columns:
    pivoted['ACLED_BRD_state'] = 0
if 'ACLED_BRD_nonstate' not in pivoted.columns:
    pivoted['ACLED_BRD_nonstate'] = 0

# Calculate total
pivoted['ACLED_BRD_total'] = pivoted['ACLED_BRD_state'] + pivoted['ACLED_BRD_nonstate']

# Rename columns to match old format (wardcode, wardname, etc.)
final_df = pivoted.rename(columns={
    'ADM3_PCODE': 'wardcode',
    'ADM3_EN': 'wardname',
    'ADM2_EN': 'countyname',
    'ADM1_EN': 'statename'
})

print(f"   ✓ Final dataset: {len(final_df):,} records")
print(f"   ✓ Unique payams: {final_df['wardcode'].nunique():,}")
print(f"   ✓ Total fatalities: {final_df['ACLED_BRD_total'].sum():,.0f}")

# Step 10: Save to CSV
print(f"\n10. Saving to {OUTPUT_FILE}...")
final_df.to_csv(OUTPUT_FILE, index=False)
print(f"   ✓ Saved successfully")

# Summary
print("\n" + "=" * 60)
print("PROCESSING COMPLETE!")
print("=" * 60)
print(f"Output file: {OUTPUT_FILE}")
print(f"Records: {len(final_df):,}")
print(f"Payams with conflict: {final_df['wardcode'].nunique():,}")
print(f"Date range: {final_df['year'].min()}-{final_df['month'].min():02d} to {final_df['year'].max()}-{final_df['month'].max():02d}")
print(f"Total fatalities: {final_df['ACLED_BRD_total'].sum():,.0f}")
print("\nYou can now refresh the Streamlit dashboard to see payam-level conflict data.")
print("=" * 60)

