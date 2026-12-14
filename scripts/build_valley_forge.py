"""Reproject two checksum-pinned US public datasets and generate inspection fixtures."""

import argparse
import hashlib
import json
from pathlib import Path
import random
import shutil
import sys
import urllib.request

import numpy as np
from PIL import Image, ImageDraw
import rasterio
from rasterio.transform import from_bounds
from rasterio.warp import reproject, Resampling, transform_bounds, transform
from rasterio.windows import from_bounds as window_from_bounds

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/simulator-edge"))
from geo import to_geo  # noqa: E402

DEM = "https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/1m/Projects/PA_17County_D24/TIFF/USGS_1M_18_x46y444_PA_17County_D24.tif"
NAIP = "https://naipeuwest.blob.core.windows.net/naip/v002/pa/2022/pa_060cm_2022/40075/m_4007561_nw_18_060_20220517.tif"
SOURCES = {
    "dem": (DEM, "013ac8efaba9991b5bb71fd949a550049ade55f5de0769b47c066cbcf5ec361f"),
    "naip": (NAIP, "58757bf9fd03ceccfac1a6599bce0275273aa0baa5915d760a6b442649ce4c8c"),
}
PACKS = {
    "trail-v1": ([-75.449, 40.0942], 4101),
    "trail-v2": ([-75.4485, 40.0942], 4102),
    "culvert-v1": ([-75.449, 40.0937], 7101),
}
ATTRIBUTION = (
    "Valley Forge, PA · Historical USDA NAIP aerial 2022-05-17 · USGS 3DEP 1 m DEM "
    "(2024–25), resampled · Simulated route, structures, poses and generated defect images."
)


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def sources(cache):
    cache.mkdir(parents=True, exist_ok=True)
    for name, (url, digest) in SOURCES.items():
        path = cache / f"{name}.tif"
        if not path.exists():
            if name == "naip":
                with urllib.request.urlopen(
                    "https://planetarycomputer.microsoft.com/api/sas/v1/token/naip",
                    timeout=60,
                ) as response:
                    url += "?" + json.load(response)["token"]
            with (
                urllib.request.urlopen(url, timeout=180) as response,
                path.with_suffix(".part").open("wb") as file,
            ):
                shutil.copyfileobj(response, file)
            path.with_suffix(".part").rename(path)
        if sha(path) != digest:
            raise ValueError(
                f"{name} checksum mismatch. Inspect source before issuing a new pack version."
            )


def grid(cache, name, bounds, width, height):
    with rasterio.open(cache / f"{name}.tif") as src:
        resolution, bands = (1, 1) if name == "dem" else (0.6, 3)
        if src.crs.to_epsg() != 26918 or src.res != (resolution, resolution):
            raise ValueError("Unexpected projection or scale")
        west, south, east, north = transform_bounds("EPSG:4326", src.crs, *bounds)
        # Reject any missing source pixel in the footprint, including resampling halo.
        window = window_from_bounds(
            west - 5, south - 5, east + 5, north + 5, src.transform
        )
        raw = src.read(
            list(range(1, bands + 1)), window=window, boundless=True, masked=True
        )
        if np.ma.getmaskarray(raw).any():
            raise ValueError(
                "NoData intersects site. Choose a fully measured footprint."
            )
        result = np.empty((bands, height, width), dtype=raw.dtype)
        # Read directly from the native affine to avoid rounding fractional crop offsets.
        for band in range(bands):
            reproject(
                rasterio.band(src, band + 1),
                result[band],
                dst_transform=from_bounds(*bounds, width, height),
                dst_crs="EPSG:4326",
                resampling=Resampling.bilinear,
            )
        if not np.isfinite(result).all() or (
            src.nodata is not None and (result == src.nodata).any()
        ):
            raise ValueError("NoData on target grid")
        return result


def plate(path, seed, culvert, debris):
    """Generated evidence with fixed obstruction layouts. No source pixels."""
    rng = random.Random(seed)
    img = Image.new("RGB", (640, 420), "#586141")
    pen = ImageDraw.Draw(img)
    if culvert:
        pen.polygon([(0, 0), (640, 0), (640, 280), (0, 280)], "#918c80")
        pen.ellipse([140, 10, 500, 370], fill="#0f1719", outline="#625f59", width=28)
        pen.polygon([(170, 265), (470, 265), (628, 420), (2, 420)], "#525d55")
    else:
        pen.polygon([(178, 0), (390, 0), (640, 420), (35, 420)], "#b59872")
        pen.polygon(
            [
                (640, 85),
                (403, 177),
                (313, 201),
                (307, 215),
                (122, 275),
                (222, 270),
                (373, 241),
                (460, 315),
                (640, 335),
            ],
            "#4e392a",
        )
        pen.polygon([(640, 178), (338, 227), (640, 315)], "#715341")
    if debris:
        for _ in range(90):
            x, y = rng.randrange(120, 375), rng.randrange(190, 310)
            dx, dy = rng.randrange(100, 206), rng.randrange(-65, 66)
            pen.line((x, y, x + dx, y + dy), fill="#362d22", width=9)
            pen.line((x, y - 2, x + dx, y + dy - 2), fill="#937d58", width=3)
    values = np.asarray(img, dtype=np.int16)
    values += np.random.default_rng(seed).integers(
        -16, 17, size=(420, 640, 1), dtype=np.int16
    )
    Image.fromarray(np.clip(values, 0, 255).astype("uint8")).save(path, quality=80)


def build(cache, out, version, origin, seed):
    site_id = version.split("-")[0]
    culvert = site_id == "culvert"
    dest = out / site_id / version
    dest.mkdir(parents=True, exist_ok=True)

    def points(*pairs):
        return [to_geo(e, n, origin) for e, n in pairs]

    bounds = points((-300, -208), (300, 208))
    rgb = grid(cache, "naip", bounds[0] + bounds[1], 1000, 694)
    Image.fromarray(np.moveaxis(rgb, 0, 2)).save(dest / "terrain.jpg", quality=86)
    # Node centres must coincide with the texture corners, south row first.
    edges = points((-302, -210), (302, 210))
    terrain = grid(cache, "dem", edges[0] + edges[1], 151, 105)[0, ::-1].astype(float)
    ref = float(terrain[52, 75])
    structures = []
    if culvert:
        # Raised synthetic crossing. Both renderers and the Rover sample this deck.
        deck = float(terrain[51:54, 72:79].max()) + 0.6
        terrain[51:54, 72:79] = deck
        structures.append(
            dict(
                name="Simulated culvert deck",
                elevation_m=round(deck, 3),
                footprint=points((-12, -4), (12, -4), (12, 4), (-12, 4), (-12, -4)),
            )
        )
    heights = (terrain - ref).round(3).tolist()
    (dest / "heightmap.json").write_text(
        json.dumps(heights, separators=(",", ":")) + "\n"
    )
    route = (
        points((-30, 0), (0, 0), (24, 0), (58, 12), (104, 24))
        if culvert
        else points((-80, 12), (-50, 12), (-21, 18), (22, 28), (45, 42), (80, 70))
    )
    findings = []
    for key, index, asset, title, description in [
        (
            "debris",
            1,
            "ugv-01",
            "Inlet obscured by branches" if culvert else "Lower trail blocked",
            "Branches obscure the inlet. Check the upstream apron."
            if culvert
            else "Debris hides the edge of the washout. Treat the lower segment as inaccessible.",
        ),
        (
            "crack",
            2,
            "uav-01",
            "Downstream outlet" if culvert else "Upper trail erosion",
            "The downstream mouth is visible."
            if culvert
            else "A runoff channel cuts across the tread.",
        ),
    ]:
        plate(dest / (key + ".jpg"), seed, culvert, key == "debris")
        findings.append(
            dict(
                key=key,
                title=title,
                description="Generated simulation. " + description,
                position=route[index],
                asset_id=asset,
                image=key + ".jpg",
            )
        )
    spec = dict(
        id=site_id,
        version=version,
        seed=seed,
        name="Valley Forge",
        origin=origin,
        bounds=bounds,
        attribution=ATTRIBUTION,
        structures=structures,
        origin_navd88_m=round(ref, 6),
        roads=[],
        route=route,
        findings=findings,
        briefing=(
            "Does debris obscure the inlet after rain? Compare inlet and outlet."
            if culvert
            else "Which trail sections remain accessible after the storm? Compare lower and upper erosion."
        ),
        criteria="Both checkpoints need a fresh fix and a processed image. The blocked view needs a repeat and human review.",
        grid=dict(east_min=-300, north_min=-208, step_m=4, rows=105, cols=151),
        geofence=points((-150, -90), (150, -90), (150, 100), (-150, 100), (-150, -90)),
        zones=[
            dict(
                name="Woodland",
                polygon=points((15, -45), (90, -45), (90, 72), (15, 72), (15, -45)),
            )
        ],
        assets=[
            dict(
                id="uav-01",
                kind="UAV",
                name="Kestrel 01",
                role="Outlet survey" if culvert else "Upper tread survey",
            ),
            dict(
                id="ugv-01",
                kind="UGV",
                name="Rover 01",
                role="Inlet check" if culvert else "Lower trail check",
            ),
        ],
    )
    (dest / "site.json").write_text(
        json.dumps(spec, indent=2, ensure_ascii=False) + "\n"
    )
    print(version, bounds, ref)
    with rasterio.open(cache / "dem.tif") as native:
        # Fixed check nodes away from the simulated deck. Compare an independent
        # nearest native sample with the downsampled bilinear mesh at this point.
        for east, north in [(-100, -40), (100, 40)]:
            lon, lat = to_geo(east, north, origin)
            x, y = transform("EPSG:4326", native.crs, [lon], [lat])
            raw = float(next(native.sample([(x[0], y[0])]))[0])
            modeled = heights[52 + north // 4][75 + east // 4] + ref
            if abs(raw - modeled) >= 0.2:
                raise ValueError(f"{version} control point beyond tolerance")
            print(
                f"  {lon:.9f}, {lat:.9f}   native {raw:.5f} m   model {modeled:.5f} m"
            )
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    sources(args.cache)
    for version, (origin, seed) in PACKS.items():
        dest = build(args.cache, args.out, version, origin, seed)
        size = sum(p.stat().st_size for p in dest.iterdir())
        if size > 768 * 1024:
            raise ValueError("Pack exceeds 768 KiB budget")
        hashes = {p.name: sha(p) for p in sorted(dest.iterdir())}
        print(size, "bytes", hashes)
        inventory = json.loads(
            (ROOT / "apps/operator-ui/public/site/packs.json").read_text()
        )
        if hashes != inventory[version]["files"]:
            raise ValueError(
                f"Build differs from published {version}. Do not replace the pack."
            )
