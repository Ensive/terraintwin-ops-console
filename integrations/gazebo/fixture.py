"""Generate the Riverside terrain mesh and model start poses for Gazebo Harmonic."""

import argparse
import bisect
import json
import math
import os
from pathlib import Path
from xml.etree import ElementTree as ET

from geo import terrain_height, to_local


class Riverside:
    def __init__(self, path):
        site = json.loads((path / "site.json").read_text())
        self.grid = site["grid"]
        self.heights = json.loads((path / "heightmap.json").read_text())
        if len(self.heights) != self.grid["rows"] or any(
            len(row) != self.grid["cols"] for row in self.heights
        ):
            raise ValueError("Heightmap dimensions must match the site grid")
        self.route = [to_local(p, site["origin"]) for p in site["route"]]
        self.lengths = [0.0]
        for a, b in zip(self.route, self.route[1:]):
            length = math.dist(a, b)
            if length <= 0:
                raise ValueError("Riverside route contains a zero-length segment")
            self.lengths.append(self.lengths[-1] + length)
        if len(self.route) < 2:
            raise ValueError("Riverside route needs at least two waypoints")

    def pose(self, asset, seconds):
        speed, agl = {"uav_01": (8.0, 32.0), "ugv_01": (3.0, 0.0)}[asset]
        one_way = self.lengths[-1]
        distance = seconds * speed % (one_way * 2)
        backwards = distance >= one_way
        along = 2 * one_way - distance if backwards else distance
        segment = min(len(self.route) - 2, bisect.bisect_right(self.lengths, along) - 1)
        a, b = self.route[segment : segment + 2]
        t = (along - self.lengths[segment]) / (self.lengths[segment + 1] - self.lengths[segment])
        de, dn = b[0] - a[0], b[1] - a[1]
        east, north = a[0] + de * t, a[1] + dn * t
        height = terrain_height(east, north, self.grid, self.heights) + agl
        yaw = math.atan2(-dn, -de) if backwards else math.atan2(dn, de)
        return east, north, height, 0, 0, yaw

    def write_mesh(self, dest):
        cols, step = self.grid["cols"], self.grid["step_m"]
        with dest.open("w") as out:
            out.write("mtllib terrain.mtl\no riverside_surface\nusemtl survey\n")
            for row, heights in enumerate(self.heights):
                for col, height in enumerate(heights):
                    east = self.grid["east_min"] + col * step
                    north = self.grid["north_min"] + row * step
                    out.write(f"v {east} {north} {height}\n")
            rows = self.grid["rows"]
            for row, heights in enumerate(self.heights):
                south, north = max(row - 1, 0), min(row + 1, rows - 1)
                for col in range(cols):
                    west, east = max(col - 1, 0), min(col + 1, cols - 1)
                    dx = (heights[east] - heights[west]) / ((east - west) * step)
                    dy = (self.heights[north][col] - self.heights[south][col]) / ((north - south) * step)
                    length = math.hypot(dx, dy, 1)
                    out.write(f"vn {-dx / length:.7f} {-dy / length:.7f} {1 / length:.7f}\n")
                    out.write(f"vt {col / (cols - 1):.7f} {row / (rows - 1):.7f}\n")
            # Counterclockwise from above. Each cell has the same SE-to-NW diagonal as Three.
            for row in range(self.grid["rows"] - 1):
                for col in range(cols - 1):
                    sw = 1 + row * cols + col
                    for face in [(sw, sw + 1, sw + cols), (sw + 1, sw + cols + 1, sw + cols)]:
                        out.write("f " + " ".join(f"{i}/{i}/{i}" for i in face) + "\n")


def generate(site_dir, output):
    site = Riverside(site_dir)
    output.mkdir(parents=True, exist_ok=True)
    mesh = output / "terrain.obj"
    site.write_mesh(mesh)
    raster = (site_dir / "terrain.jpg").resolve(strict=True)
    (output / "terrain.mtl").write_text(f"newmtl survey\nKd 1 1 1\nmap_Kd {raster}\n")
    tree = ET.parse(Path(__file__).with_name("riverside.sdf"))
    for uri in tree.findall(".//mesh/uri"):
        uri.text = mesh.resolve().as_uri()
    for model in tree.findall(".//model"):
        if model.get("name") in {"uav_01", "ugv_01"}:
            model.find("pose").text = " ".join(str(x) for x in site.pose(model.get("name"), 0))
    tree.write(output / "riverside.sdf", encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--site", default=os.environ.get("SITE_DIR", "/site"), type=Path)
    args = parser.parse_args()
    generate(args.site, args.output)
