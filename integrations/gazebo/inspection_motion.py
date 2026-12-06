"""Gazebo model system: prescribe a route pose in simulator time."""

import os
from pathlib import Path
from gz.math7 import Pose3d
from gz.sim8 import Model

from fixture import Riverside


class InspectionMotion:
    def configure(self, entity, sdf, ecm, events):
        self.model = Model(entity)
        self.name = self.model.name(ecm)
        self.fixture = Riverside(Path(os.environ.get("SITE_DIR", "/site")))

    def pre_update(self, info, ecm):
        if not info.paused:
            pose = self.fixture.pose(self.name, info.sim_time.total_seconds())
            self.model.set_world_pose_cmd(ecm, Pose3d(*pose))


def get_system():
    return InspectionMotion()
