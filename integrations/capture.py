"""Create or resume an isolated local simulator capture using the authenticated operator API."""
import argparse
import http.cookiejar
import json
import os
import time
import urllib.request


class Client:
    def __init__(self, mode):
        self.mode = mode
        self.url = "http://127.0.0.1:" + os.getenv("DEMO_PORT", "4180")
        self.http = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.api("/session", {"role": "operator"})

    def api(self, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + "/api" + path, data=data,
                                     headers={"Content-Type": "application/json"})
        with self.http.open(req, timeout=10) as response:
            return json.load(response)

    def locate(self, create=False):
        name = "Riverside Bridge · " + ("ROS 2" if self.mode == "ros2" else "Gazebo") + " capture"
        mission = next((m for m in self.api("/missions") if m["name"] == name), None)
        if not mission:
            if not create:
                raise RuntimeError("Start this profile before requesting its capture.")
            mission = self.api("/missions", {"name": name})
        base = "/missions/" + mission["id"] + "/runs"
        for run in self.api(base):
            if run["config"]["source_mode"] == self.mode and (run["state"] == "running" or not create):
                return run
        if not create:
            raise RuntimeError("No matching source recording.")
        return self.api(base, {"source_mode": self.mode})

    def link(self, run):
        return f"{self.url}/missions/{run['mission_id']}?run={run['id']}"

    def wait(self, run):
        for _ in range(120):
            snapshot = self.api("/runs/" + run["id"] + "/snapshot")
            if {event["asset_id"] for event in snapshot["assets"]} == {"uav-01", "ugv-01"}:
                return snapshot
            time.sleep(1)
        raise TimeoutError("Both odometry feeds did not arrive within 120 s. Inspect recording service logs.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["ros2", "gazebo"])
    parser.add_argument("action", choices=["start", "wait", "finish"])
    args = parser.parse_args()
    client = Client(args.mode)
    run = client.locate(create=args.action == "start")
    if args.action == "wait":
        client.wait(run)
    elif args.action == "finish":
        client.api("/runs/" + run["id"] + "/finish-capture", {})
    print(client.link(run))
