# Terrain view lifecycle

A repeated switch from historical 3D terrain to the 2D map retained one 450,080-byte terrain mesh each time. The mesh contains two 123,420-byte position and normal arrays, an 82,280-byte UV array and a 120,960-byte index. Chrome's heap snapshot showed a document keydown listener retaining OrbitControls, its change callback, the renderer and the mesh.

OrbitControls looks up its event root from the canvas when it connects and disconnects. The passive scene cleanup ran after React detached the canvas, so the control tried to remove its listener from a different root. TerrainScene now disposes the controls in a parent layout cleanup while the canvas is attached. It unregisters the named change callback and also supports later repeated cleanup. [Implementation](../../apps/operator-ui/src/views/TerrainScene.tsx)

## Measured results

The original five-cycle investigation used headless Chrome 158.0.8127.108 on an Apple M1 Pro. By cycles 2 and 5, Chrome retained two and five entire mesh buffer sets and two and five document keydown listeners. The earlier headed rendering experiment also recorded 450,080 additional bytes per unmount. Absolute document size varies with the selected recording and findings. [Before measurements](resource-cycles-before.json) · [Headed rendering experiment](render-headed.json)

The fixed production build ran 32 consecutive complete mount/unmount cycles in headed Chrome 158.0.8127.108 on the same hardware at 1440 × 960 and DPR 1. The script entered replay with a viewer identity, paused a persisted terminal run at its midpoint, waited for real WebGL draw calls, let the view settle for 500 ms, returned to the 2D map, waited 1,400 ms for renderer disposal and forced a collection before each reading. All 32 loaded scenes had 14 geometries, one texture and 14 draw calls. After every unmount, Chrome reported 795 DOM nodes, 259 listeners, one document and zero live retired WebGL contexts. On the last cycle, 31 prior context wrappers had been collected and the remaining wrapper reported a lost context. There were zero browser errors. [Measurements by cycle](resource-cycles.json)

Native backing storage measured 1,933,444 bytes after both the first and last unload. Its range across all cycles was 15 bytes. Full GC snapshots at cycles 2, 16 and 32 each contained one terrain mesh buffer set. The latest unloaded scene therefore still has a bounded CPU-side cost. JS heap usage grew from 8.24 MB to 10.42 MB over the full experiment. V8's code category grew by 1.76 MB between snapshots 2 and 32. The combined shallow bytes of objects, arrays and closures went from 1,348,572 to 1,371,172 to 1,357,604. This sample demonstrates stable view-owned resource counts over the measured workload. The browser metrics do not measure graphics-driver allocations. [Heap snapshot aggregates](resource-heaps.json)

## Reproduce

Run the production Compose stack and complete or abort one run after it has recorded telemetry. The script chooses an existing terminal recording and uses read-only domain access. Set `DEMO_URL` to change the default origin at port 4180. Omit `HEADED=1` for a headless diagnostic. `HEAP_DIR` requests full DevTools snapshots for the second, middle and last cycles.

```bash
cd apps/operator-ui
HEADED=1 HEAP_DIR=/tmp/terraintwin-heaps CYCLES=32 node tests/resource-profile.mjs
```

In the snapshots, filter by `system / JSArrayBufferData` and the four backing-store sizes above to count independent terrain meshes. Re-run the 3D picking regression after lifecycle changes with `npx playwright test tests/spatial.spec.ts`. On this fixed production build the test passed in 4.2 seconds. [Profiling script](../../apps/operator-ui/tests/resource-profile.mjs) · [Spatial regression](../../apps/operator-ui/tests/spatial.spec.ts)
