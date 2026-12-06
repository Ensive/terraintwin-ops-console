# Final integrated core acceptance

The December 6, 2026 run used the production web build, FastAPI, PostgreSQL/PostGIS, SeaweedFS S3, media worker and deterministic edge in the independent `terraintwin-verify` Compose project. The run created fresh database, object and edge volumes. Readiness returned `{"ok":true,"schema":"0004"}` at `http://127.0.0.1:4181/api/ready`.

The verification command ran from the repository root.

```bash
make verify > /private/tmp/terraintwin-core-acceptance-0004.log 2>&1
```

| Check | Observed result |
|---|---|
| Ruff on API, tests and migrations | Passed |
| API contracts, access, fixtures, PostGIS, media, command receipts and observer recording admission | 23 pytest tests passed in 24.50 s |
| Deterministic simulator and SQLite outbox | 11 pytest tests passed in 0.83 s |
| ROS message normalization, clock restart, missing values, cutoff and bounded local history | 5 pytest tests passed in 0.44 s |
| Operator UI | ESLint and strict TypeScript passed. Vite production bundling completed in 2.97 s. |
| Browser domain and shared UI components | 11 Vitest tests passed across 3 files |
| Storybook | Static build completed |
| Chrome journeys with the real services | All 4 Playwright tests passed in 28.9 s using one worker |
| Teardown | Compose removed the verification containers, network and three volumes. The command exited with code 0. |

**54 tests passed.** The Playwright journeys exercised route revision through reviewed media and export, the mobile keyboard path and WebGL fallback, replay equivalence after refresh and network disconnection, and picking actual 3D terrain to measure distance and height difference. The local environment used Node 22.23.3, npm 10.9.9, Docker Compose 2.7.0 and headless Chrome.

After the final selective-rendering change, `make verify > /private/tmp/terraintwin-release-0004.log 2>&1` again exited successfully on a fresh stack. The run passed all 54 tests, including the four real Chrome journeys in 43.0 seconds. A separate Chrome session rendered and checked all seven examples in the built Storybook. [Storybook results](storybook-render.json)

The production build reported a 531.00 kB entry bundle and a 921.80 kB lazy terrain bundle before gzip. Vite emitted chunk-size warnings, and the Starlette test client emitted an AnyIO deprecation warning.

GitHub Actions invokes the same `make verify` entrypoint on Ubuntu 24.04 with a 25-minute limit. This evidence comes from local execution. The normalization suite uses deterministic input and runs in ordinary CI. Actual middleware, Gazebo, and longer throughput/profile experiments run separately. See the [API verification](api-verification.md), [ROS 2 capture](ros2-capture.json) and [Gazebo capture](gazebo-capture.json).
