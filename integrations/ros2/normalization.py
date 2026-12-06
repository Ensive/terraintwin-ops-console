"""Frame, clock and position-quality normalization shared by actual ROS and Gazebo sources."""

from dataclasses import dataclass
import math
import uuid
from geo import to_geo


@dataclass(frozen=True)
class Sample:
    stamp_ms: int
    xyz: tuple
    quaternion: tuple
    velocity: tuple

    @classmethod
    def from_odometry(cls, msg):
        if msg.header.frame_id != "map":
            raise ValueError(f"Unsupported odometry frame {msg.header.frame_id!r}")
        stamp = msg.header.stamp
        p = msg.pose.pose.position
        q = msg.pose.pose.orientation
        v = msg.twist.twist.linear
        return cls(
            stamp.sec * 1000 + stamp.nanosec // 1_000_000,
            (p.x, p.y, p.z),
            (q.x, q.y, q.z, q.w),
            (v.x, v.y, v.z),
        )


class Clock:
    def __init__(self):
        self.raw_ms = None
        self.epoch = str(uuid.uuid4())
        self.resets = 0

    def observe(self, raw_ms):
        if raw_ms < 0:
            raise ValueError("Negative ROS clock")
        if self.raw_ms is not None and raw_ms < self.raw_ms:
            self.epoch = str(uuid.uuid4())
            self.resets += 1
        self.raw_ms = raw_ms


def normalize(state, site, asset, sample, clock, battery_pct=None):
    """Preserve message event time; persist offset, epoch and last valid fix with the outbox."""
    if clock.raw_ms is None:
        return []
    if sample.stamp_ms < 0 or abs(sample.stamp_ms - clock.raw_ms) > 2000:
        raise ValueError("Odometry stamp outside the active ROS clock window")
    if not all(
        math.isfinite(x) for x in (*sample.xyz, *sample.quaternion, *sample.velocity)
    ):
        raise ValueError("Non-finite odometry")
    norm = math.hypot(*sample.quaternion)
    if norm < 1e-6:
        raise ValueError("Invalid odometry quaternion")
    east, north, up = sample.xyz
    g = site.spec["grid"]
    if not (
        g["east_min"] <= east <= g["east_min"] + (g["cols"] - 1) * g["step_m"]
        and g["north_min"] <= north <= g["north_min"] + (g["rows"] - 1) * g["step_m"]
    ):
        raise ValueError("Odometry is outside the site grid")

    if state.get("source_epoch") != clock.epoch:
        previous = state.get("raw_clock_ms")
        # Bridge restart with continuing source clock retains elapsed simulation time.
        if previous is None or sample.stamp_ms < previous or clock.resets:
            state["offset_ms"] = (
                state["time"] + (1 if previous is not None else 0) - sample.stamp_ms
            )
        else:
            state["offset_ms"] = max(
                state["offset_ms"], state["time"] + 1 - sample.stamp_ms
            )
        state["epoch_floor_ms"] = state["time"] + (1 if previous is not None else 0)
        state["source_epoch"] = clock.epoch
        state["source_stamps"] = {}
    if sample.stamp_ms <= state["source_stamps"].get(asset, -1):
        return []
    tm = state["offset_ms"] + sample.stamp_ms
    if tm < state["epoch_floor_ms"]:
        return []
    state["raw_clock_ms"] = clock.raw_ms
    state["source_stamps"][asset] = sample.stamp_ms
    state["event_time_ms"] = tm
    state["time"] = max(state["time"], tm)
    state["samples"] += 1
    flags = state["run"]["scenario_flags"]
    connected = not flags["link_down"]
    events = []
    if state["last_link"] != connected:
        events.append(("link_state", None, {"connected": connected}))
        state["last_link"] = connected
    degraded = flags["gnss_degraded"]
    per_asset_quality = state.setdefault("quality", {})
    quality = "degraded" if degraded else "nominal"
    if per_asset_quality.get(asset) != quality:
        events.append(
            (
                "sensor_quality",
                asset,
                {"quality": quality, "uncertainty_m": 4.0 if degraded else 1.5},
            )
        )
        per_asset_quality[asset] = quality
    if not degraded:
        qx, qy, qz, qw = (v / norm for v in sample.quaternion)
        yaw = math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
        state["last_fix"][asset] = {
            "position": to_geo(east, north, site.origin),
            "agl_m": round(max(0.0, up - site.surface(east, north)), 3),
            "origin_height_m": round(up, 3),
            "heading_deg": round((90 - math.degrees(yaw)) % 360, 4),
            "speed_mps": round(math.hypot(*sample.velocity), 4),
            "measurement_time_ms": tm,
        }
    if asset not in state["last_fix"]:
        return events
    fix = state["last_fix"][asset]
    uncertainty = (
        min(180.0, 4.0 + max(0, tm - fix["measurement_time_ms"]) * 0.008)
        if degraded
        else 1.5
    )
    payload = {
        **fix,
        "battery_pct": battery_pct,
        "position_source": "last_known" if degraded else "estimated",
        "uncertainty_m": round(uncertainty, 3),
    }
    events.append(("pose", asset, payload))
    return events
