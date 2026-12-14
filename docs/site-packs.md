# Valley Forge inspection rehearsals

The location is [Valley Forge National Historical Park, Pennsylvania](https://www.nps.gov/vafo/planyourvisit/parking.htm). Its [wooded paths and meadows](https://home.nps.gov/vafo/planyourvisit/trails.htm) provide a recognizable backdrop. Exercise infrastructure, routes across the landscape, poses, link zones and inspections are fictional. Neither the route nor a reported defect describes an actual park condition. These scenarios have no operational or navigation use.

## Source ledger

| Layer | Archive identity, extent and dates | Distribution |
| --- | --- | --- |
| USGS 3DEP 1 m bare earth | [USGS_1M_18_x46y444_PA_17County_D24.tif](https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/1m/Projects/PA_17County_D24/TIFF/USGS_1M_18_x46y444_PA_17County_D24.tif), 10,012 × 10,012. [Tile metadata](https://thor-f5.er.usgs.gov/ngtoc/metadata/waf/elevation/1_meter/geotiff/PA_17County_D24/USGS_1M_18_x46y444_PA_17County_D24.xml) gives the period 2024-04-14 through 2025-04-02 and publication on 2026-10-23. | [USGS public domain collection](https://data.usgs.gov/datacatalog/data/USGS%3A77ae0551-c61e-4979-aedd-d797abdcde0e). Attribution retained. The derivative includes cropping, reprojection, downsampling and a modeled crossing. No agency endorsement or accuracy warranty. |
| USDA Farm Service Agency NAIP, 0.6 m | [pa_m_4007561_nw_18_060_20220517](https://planetarycomputer.microsoft.com/api/stac/v1/collections/naip/items/pa_m_4007561_nw_18_060_20220517), [source GeoTIFF](https://naipeuwest.blob.core.windows.net/naip/v002/pa/2022/pa_060cm_2022/40075/m_4007561_nw_18_060_20220517.tif), 9,610 × 12,280. Acquired 2022-05-17. | [USDA public domain policy](https://www.fpacbc.usda.gov/geospatial-services/customer-services) and [NAIP collection rights](https://catalog.data.gov/dataset/national-agriculture-imagery-program-naip-imagery). Only the historical RGB bands are reprojected and JPEG encoded. |

The DEM metadata gives a project time range. As an independent acquisition check, the first 100,000 points of [overlapping lidar tile 18TVK461438](https://rockyweb.usgs.gov/vdelivery/Datasets/Staged/Elevation/LPC/Projects/PA_17County_D24/PA_17Co_5_D24/LAZ/USGS_LPC_PA_17County_D24_18TVK461438.laz) carry adjusted GPS timestamps on 2024-12-17 UTC. The point sample covers only part of the tile. The archive has no single confirmed flight day for every elevation pixel. The LAZ is supplementary and the builder requires only the two complete GeoTIFFs.

The source SHA-256 values were computed over the downloaded bytes. See the [machine-readable footprints, checksums and six spot checks](evidence/site-packs.json).

| Input | SHA-256 |
| --- | --- |
| dem.tif | `013ac8efaba9991b5bb71fd949a550049ade55f5de0769b47c066cbcf5ec361f` |
| naip.tif | `58757bf9fd03ceccfac1a6599bce0275273aa0baa5915d760a6b442649ce4c8c` |

Both TIFFs use NAD83 / UTM zone 18N, EPSG:26918. Their overlap includes all three complete crops. Longitudes precede latitudes in WGS84. Footprints below are rounded to seven decimal places. Exact bounds, geometry and asset roles are in each site.json.

| Pack | West, south, east, north | Origin NAVD88 m | Seed | Installed bytes |
| --- | --- | ---: | ---: | ---: |
| trail-v1 | −75.4525229, 40.0923315, −75.4454771, 40.0960685 | 60.625134 | 4101 | 410,016 |
| trail-v2 | −75.4520229, 40.0923315, −75.4449771, 40.0960685 | 57.896156 | 4102 | 402,248 |
| culvert-v1 | −75.4525228, 40.0918315, −75.4454772, 40.0955685 | 63.178768 | 7101 | 407,927 |

## Build and installation

The release already contains these packs. A browser uses local static assets on the application origin and needs no provider credential or external tile service. Run the optional build on a development machine with Python 3.12.7 and at least 1 GiB of scratch space. A cold build obtains a temporary read token for the public NAIP collection. Rebuilds can use the offline cache.

```bash
work=$(mktemp -d)
python3.12 -m venv "$work/build"
"$work/build/bin/pip" install rasterio==1.4.3 pillow==11.3.0 numpy==2.2.6
"$work/build/bin/python" scripts/build_valley_forge.py "$work/cache" "$work/rebuilt"
diff -qr "$work/rebuilt/trail" apps/operator-ui/public/site/trail
diff -qr "$work/rebuilt/culvert" apps/operator-ui/public/site/culvert
```

The measured rebuild from the two cached sources matched all 15 assets byte for byte with the macOS arm64 wheels. Different GDAL or JPEG libraries can change output digests. The budget of 768 KiB per pack includes its raster, 151 × 105 terrain mesh, manifest and generated images. The three exercise directories together occupy 1,220,191 bytes. Only one site needs to be rendered at a time. Full source TIFFs stay off the single-VM release.

The [asset inventory](../apps/operator-ui/public/site/packs.json) binds a globally unique terrain version to its site ID and per-file SHA-256 values. Install future versions in sibling directories, add new inventory and picker entries and release the same checked-in tree to the web image, API, worker and edge. Keep prior directories with the release and its backups. Never reassign version strings. Runs snapshot the ID, version, digests and mission settings. Missing or corrupt data requires restoration from that exact release. Legacy Riverside recordings resolve to the original root files. ROS and Gazebo recordings continue to use Riverside.

## Measurement model

The builder rejects a footprint containing source NoData, including a five-metre halo. The DEM sentinel is −999999. No gaps are filled with nominal elevations. GDAL bilinearly warps into the existing local east/north frame, with 4 m mesh spacing and half-cell expansion for vertex alignment. The orthophoto covers the same outer vertices. The origin height is subtracted from the NAVD88 orthometric elevations in metres. The edge adds vehicle AGL to this local surface. Adding the origin value restores the modeled NAVD88 height. No ellipsoidal height conversion is implied.

Leaflet receives latitude then longitude. Three.js uses east, up and negative north. Both code paths and the edge use the same local tangent-plane approximation described in [architecture](architecture.md). Tests allow 1 mm for coordinate round trips and 0.2 m difference between the resampled terrain and nearest native pixel at two specified nodes. Those are implementation checks. Source measurement accuracy, survey quality, datum transformation uncertainty and elevations away from those points have no such guarantee.

| trail-v1 WGS84 | East, north m | Native DEM pixel m | Mesh m |
| --- | --- | ---: | ---: |
| −75.45017428891288, 40.093840673886355 | −100, −40 | 69.15344 | 69.083134 |
| −75.44782571108712, 40.09455932611365 | 100, 40 | 55.18522 | 55.089134 |

The culvert crossing uses a synthetic deck at 64.524 m NAVD88 over local east −12 to 12 m and north −4 to 4 m. The builder raises that grid explicitly, draws its footprint on the map and uses the resulting mesh for driving and rendering. The Riverside generator retains its analytical bridge deck. The trail exercise requires no bridge.

## Deterministic edge check

Running the fixed-step simulation directly with each installed route yielded these mission times. This exercises the 50 ms kinematics and fixture triggers without network delays or operator holds. Both trail versions intentionally share the same local track on different terrain crops. The two-run browser test interrupts the route after the decision.

| Seed | Aerial observation | Blocked ground view | Route endpoint |
| --- | ---: | ---: | ---: |
| 4101, 4102 | 3.20 s | 6.00 s | 58.55 s |
| 7101 | 2.85 s | 6.05 s | 45.90 s |

## Two-run rehearsal

1. Start `make demo`, open the mission library, enter a name and select **Post-storm recreational trail** or **Rural drainage culvert**. Open the briefing and waypoint list. The route planner can change the scenario without changing the site.
2. Select **New run**, **Start simulation** and **Split**. Kestrel surveys the upper trail tread or downstream outlet. Rover checks access at the lower trail or the inlet. The marked observations are generated from the pack seed using drawing primitives and noise. The aerial base has a separate historical date.
3. At approximately six mission seconds, inspect the obstructed view. On the trail, identify which segment needs ground follow-up. At the culvert, compare inlet visibility with the outlet. Enter a rationale. Defer for handover or close incomplete. A repeat asks a fixed simulated camera for another capture and the obstruction remains unresolved. The default trail exercise loses GNSS between 8 and 20 seconds. The default culvert exercise interrupts the link between 12 and 18 seconds.
4. Abort after the decision or let the run finish. Replay and export. Each exercise needs two processed images and a measured GNSS pose at each capture within 13 m of that checkpoint, accounting for the edge's 12 m capture radius and the geographic distance calculation. The export independently records missing captures and obscured views. Route completion alone grants no coverage.
5. Refresh, compare the revision and the two captures, then return to live and start a new run from the same plan. Choose another outcome. Capture times repeat for matching seed, path, scenario and controls. In a separate mission, install or select trail-v2 and reopen the first v1 bookmark. It should retain the earlier origin, images and mesh.

`make verify` includes the database upgrade exercise, edge and renderer control points, and the real-browser [two-run test](../apps/operator-ui/tests/site-packs.spec.ts). To run just the browser test on an isolated local stack, set DEMO_URL to that stack and run `npm --prefix apps/operator-ui run e2e -- site-packs.spec.ts`. Production measurements remain a separate release check.
