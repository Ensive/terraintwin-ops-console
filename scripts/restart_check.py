"""Run on the local demo after a terminal run. Verify its acknowledged history survives process restarts."""
import argparse
import hashlib
import http.cookiejar
import json
import subprocess
import time
import urllib.request
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:4180")
    parser.add_argument("--run", required=True)
    parser.add_argument("--cycle-stack", action="store_true", help="Exercise make down and make demo with retained volumes")
    parser.add_argument("--output", type=Path, default=Path("docs/evidence/restart.json"))
    args = parser.parse_args()
    client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(args.url + "/api" + path, data=data, headers={"Content-Type": "application/json"})
        with client.open(req, timeout=5) as response:
            return json.load(response)

    def proof():
        base = "/runs/" + args.run
        run = call(base)
        if run["state"] not in ("aborted", "completed"):
            raise ValueError("Select a terminal run for the immutable-history comparison")
        cursor, digest = 0, hashlib.sha256()
        while cursor < run["cursor"]:
            result = call(f"{base}/events?after={cursor}&revision={run['cursor']}&limit=500")
            for event in result["events"]:
                assert event["cursor"] == cursor + 1
                cursor += 1
                digest.update(json.dumps(event, sort_keys=True).encode())
        media = [m for f in call(base + "/findings") for m in f["media"] if m["status"] == "ready"]
        with client.open(args.url + media[0]["thumbnail_url"], timeout=5) as obj:
            thumbnail = hashlib.sha256(obj.read()).hexdigest()
        return dict(state=run["state"], cursor=cursor, canonical_sha256=digest.hexdigest(),
                    thumbnail_sha256=thumbnail, revision=run["config"]["revision"])

    call("/session", {"role": "viewer"})
    before = proof()
    if args.cycle_stack:
        subprocess.run(["make", "down"], check=True)
        subprocess.run(["make", "demo"], check=True)
    else:
        subprocess.run(["docker", "compose", "-p", "terraintwin", "restart", "api", "worker", "edge"], check=True)
    for _ in range(60):
        try:
            if call("/ready")["ok"]:
                break
        except OSError:
            time.sleep(1)
    after = proof()
    assert before == after, (before, after)
    args.output.write_text(json.dumps({"run": args.run, "cycle": "down/demo" if args.cycle_stack else "process restart", "before": before, "after": after}, indent=2) + "\n")
    print("Verified", before["cursor"], "canonical events and a stored thumbnail across service restarts")


if __name__ == "__main__":
    main()
