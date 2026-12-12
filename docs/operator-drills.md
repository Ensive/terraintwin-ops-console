# Control and degraded-evidence rehearsal

Run the Chrome checks in a disposable local workspace. The scripts create missions and recordings. The fault drill stops and restarts the isolated project's edge, so reserve that project before starting. Use an unused loopback port and confirm the project has no unrelated runs. On machines with multiple Docker engines, verify that the browser's readiness response and the selected Compose project both show schema 0008.

```sh
npm ci --prefix apps/operator-ui
export DEMO_PORT=4196
docker compose -p terrain-delivery up --build -d
python3 scripts/ready.py 127.0.0.1:4196
cd apps/operator-ui
DRILL_PROJECT=terrain-delivery node tests/degradation-drill.mjs
DEMO_URL=http://127.0.0.1:4196 npm run e2e -- control.spec.ts
```

## Read the independent indicators

The device link uses the freshest capture timestamp from a received device batch that advances the durable run cursor. It is **Available** for less than five seconds, **Stale** beyond that window, and **Unknown** before a report. An idle simulator checks in each second through the control poll with the matching local version. That poll updates contact without extending recording history. API liveness, scenario switches and browser WebSocket heartbeats do not update this clock. The browser stream indicator reports its own connection. Device contact can continue during a browser stream interruption. The last reported queue depth can be unknown. It never substitutes the simulator's private SQLite queue depth.

A fix is last known from the moment the source reports a frozen coordinate, from three seconds of age, or within a permanent missing interval. The browser uses the larger of elapsed mission time since measurement and the source-reported age plus elapsed wall time since capture. The single-host demo assumes synchronized client and device clocks. A delayed batch retains the original capture time. Replay uses mission time only. Both views identify affected assets in amber. The selected asset's text shows the reported source, age and uncertainty separately. The altitude label uses the actual latest measurement even when the trace retains just extrema.

On replay, choose a **Permanent gap** button below the scrubber to pause at the first missing millisecond. The time range is inclusive. A source may retain sparse records inside a loss interval. An interval identifies incomplete evidence for the source and any specified asset. The timeline shows the interval from its start. The chart inserts path breaks across it. Opening a linked finding checks membership in the loaded recording revision, pauses playback and seeks the capture before showing the dialog. Review metadata and operator attachments remain current editorial records.

## Exercise control and history

Create or duplicate a mission in **Mission library**. Search by name and filter by site version or latest run state. The history icon opens paginated runs, including older active runs. Select **Open run** for live controls or **Replay** for read-only inspection. In **Edit plan**, change a waypoint or scenario. Launch stays disabled until the draft validates and saves. Compare frozen and saved versions and read the last outcome before launching. If another planner writes first, load the latest revision and reapply the proposal.

A command binds its actor, session epoch, expected version, UUID and eight-second expiry at the click. A disconnected browser discards the action. Reconnect and explicitly click again. After an uncertain submission, **Retry original request** sends exactly the same payload. Inspect command history for the definitive simulator outcome. A stale report or interrupted simulator link makes the channel unavailable. An accepted command remains unconfirmed until a durable receipt arrives. Retrying identical upload bytes for the same finding also reuses the attachment identity.

The control regression records zero command POSTs through a 9,040 ms reconnect observation, loses the first real command response after commit, retries the original payload, and checks one control-version advance. A separate upload test drops a committed response, re-selects the file and checks the same media ID and usable thumbnails. The mobile journey validates out-of-bounds feedback, two revisions, hold/resume, keyboard launch and viewer permissions. The old-bookmark test uses 101 closed local observer recordings to avoid generating 101 live device streams.
