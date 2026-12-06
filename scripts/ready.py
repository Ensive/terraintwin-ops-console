import os
import sys
import time
import urllib.request

url = f"http://127.0.0.1:{os.getenv('DEMO_PORT', '4180')}"
if len(sys.argv) > 1:
    url = "http://" + sys.argv[1]
for _ in range(90):
    try:
        with urllib.request.urlopen(url + "/api/ready", timeout=2) as response:
            print(response.read().decode(), url)
            break
    except OSError:
        time.sleep(2)
else:
    raise SystemExit("Readiness timed out. Inspect docker compose logs init api web.")
