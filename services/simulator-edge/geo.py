"""Small-site tangent plane, metre units, spherical WGS84 approximation."""

import math

RADIUS_M = 6378137.0


def to_geo(east, north, origin):
    lon, lat = origin
    return [
        lon + math.degrees(east / (RADIUS_M * math.cos(math.radians(lat)))),
        lat + math.degrees(north / RADIUS_M),
    ]


def to_local(position, origin):
    lon, lat = origin
    return [
        math.radians(position[0] - lon) * RADIUS_M * math.cos(math.radians(lat)),
        math.radians(position[1] - lat) * RADIUS_M,
    ]


def terrain_height(east, north, grid, heights):
    x = min(grid["cols"] - 1, max(0, (east - grid["east_min"]) / grid["step_m"]))
    y = min(grid["rows"] - 1, max(0, (north - grid["north_min"]) / grid["step_m"]))
    col, row = int(x), int(y)
    c1, r1 = min(col + 1, grid["cols"] - 1), min(row + 1, grid["rows"] - 1)
    dx, dy = x - col, y - row
    # Match the scene's SE-to-NW diagonal and barycentric weights at all sub-cell positions.
    if dx + dy <= 1:
        return (
            (1 - dx - dy) * heights[row][col]
            + dx * heights[row][c1]
            + dy * heights[r1][col]
        )
    return (
        (dx + dy - 1) * heights[r1][c1]
        + (1 - dy) * heights[row][c1]
        + (1 - dx) * heights[r1][col]
    )


def heading(de, dn):
    return math.degrees(math.atan2(de, dn)) % 360


def to_scene(east, north, up):
    return [east, up, -north]
