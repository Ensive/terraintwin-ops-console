import {
  memo,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from 'react'
import { Canvas, useLoader, useThree, type CanvasProps } from '@react-three/fiber'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import {
  BufferGeometry,
  Quaternion,
  Color,
  Float32BufferAttribute,
  SRGBColorSpace,
  TextureLoader,
  Vector3,
} from 'three'
import { useQuery } from '@tanstack/react-query'
import { siteAsset } from '../features/sites'
import { localData } from '../features/api'
import { sceneYaw, terrainHeight, toLocal, toScene } from '../geo'
import type { Point } from '../features/models'
import { lastKnown } from '../data/model'
import { LastPositions, type TerrainProps } from './TerrainMap'
import { Ruler } from 'lucide-react'

declare global {
  interface Window {
    __terrainGPU?: () => { geometries: number; textures: number; calls: number }
  }
}
type OrbitCleanup = RefObject<(() => void) | null>

const Orbit = memo(function Orbit({ cleanup }: { cleanup: OrbitCleanup }) {
  const { camera, gl, invalidate } = useThree()
  useEffect(() => {
    window.__terrainGPU = () => ({
      geometries: gl.info.memory.geometries,
      textures: gl.info.memory.textures,
      calls: gl.info.render.calls,
    })
    const controls = new OrbitControls(camera, gl.domElement)
    controls.target.set(0, 0, 0)
    controls.minDistance = 40
    controls.maxDistance = 2000
    controls.maxPolarAngle = Math.PI * 0.48
    function redraw() {
      invalidate()
    }
    controls.addEventListener('change', redraw)
    controls.update()
    function disconnect() {
      if (cleanup.current !== disconnect) return
      cleanup.current = null
      controls.removeEventListener('change', redraw)
      controls.dispose()
      delete window.__terrainGPU
    }
    cleanup.current = disconnect
    return disconnect
  }, [camera, gl, invalidate, cleanup])
  return null
})
const Edge = memo(function Edge({
  a,
  b,
  color,
  width = 2,
}: {
  a: Vector3
  b: Vector3
  color: string
  width?: number
}) {
  const direction = b.clone().sub(a)
  return (
    <mesh
      position={a.clone().lerp(b, 0.5)}
      quaternion={useMemo(() => {
        const up = new Vector3(0, 1, 0)
        return new Quaternion().setFromUnitVectors(up, direction.clone().normalize())
      }, [a, b])}
    >
      <cylinderGeometry args={[width, width, direction.length(), 5]} />
      <meshBasicMaterial color={color} />
    </mesh>
  )
})
const Surface = memo(function Surface({
  site,
  heights,
  onMeasure,
}: {
  site: TerrainProps['site']
  heights: number[][]
  onMeasure?: (p: Vector3) => void
}) {
  const { grid } = site
  const raster = '/site/' + siteAsset(site, 'terrain.jpg')
  const texture = useLoader(TextureLoader, raster)
  const geometry = useMemo(() => {
    const points: number[] = [],
      uv: number[] = [],
      idx: number[] = []
    for (let n = 0; n < grid.rows; n++)
      for (let e = 0; e < grid.cols; e++) {
        points.push(grid.east_min + e * grid.step_m, heights[n][e], -(grid.north_min + n * grid.step_m))
        uv.push(e / (grid.cols - 1), n / (grid.rows - 1))
        const here = n * grid.cols + e
        if (n + 1 < grid.rows && e + 1 < grid.cols)
          idx.push(here, here + 1, here + grid.cols, here + 1, here + grid.cols + 1, here + grid.cols)
      }
    const g = new BufferGeometry()
    g.setAttribute('position', new Float32BufferAttribute(points, 3))
    g.setAttribute('uv', new Float32BufferAttribute(uv, 2))
    g.setIndex(idx)
    g.computeVertexNormals()
    return g
  }, [grid, heights])
  useEffect(() => {
    texture.colorSpace = SRGBColorSpace
    return () => {
      geometry.dispose()
      texture.dispose()
      useLoader.clear(TextureLoader, raster)
    }
  }, [geometry, texture, raster])
  return (
    <mesh
      geometry={geometry}
      onClick={(e) => {
        if (e.delta < 4) onMeasure?.(e.point.clone())
      }}
    >
      <meshBasicMaterial map={texture} />
    </mesh>
  )
})

type Site = TerrainProps['site']
function groundPoint(position: Point, site: Site, heights: number[][], lift: number) {
  const [east, north] = toLocal(position, site.origin)
  return new Vector3(...toScene(east, north, terrainHeight(east, north, site.grid, heights) + lift))
}

const RoutePath = memo(function RoutePath({
  site,
  heights,
  route,
}: {
  site: Site
  heights: number[][]
  route: Point[]
}) {
  const vertices = route.map((p) => groundPoint(p, site, heights, 2))
  return vertices.slice(1).map((b, i) => <Edge key={i} a={vertices[i]} b={b} color="#d5ef83" />)
})

interface MarkerProps {
  id: string
  lon: number
  lat: number
  selected: boolean
  onSelect: (id: string) => void
}

// Worker messages are structured clones. Scalar props preserve the mesh bailout even when an
// unchanged asset arrives in a new object with a different measurement age or chart sample.
const AssetMesh = memo(function AssetMesh({
  id,
  lon,
  lat,
  up,
  stale,
  heading,
  origin,
  selected,
  onSelect,
}: MarkerProps & { stale: boolean; up: number; heading: number; origin: Point }) {
  const [east, north] = toLocal([lon, lat], origin)
  return (
    <mesh
      position={toScene(east, north, up)}
      rotation={[0, sceneYaw(heading), 0]}
      onClick={(event) => {
        event.stopPropagation()
        onSelect(id)
      }}
    >
      <boxGeometry args={id.startsWith('uav') ? [12, 4, 20] : [9, 7, 14]} />
      <meshBasicMaterial color={stale ? '#ffbf68' : selected ? '#e4ff91' : '#88dce4'} />
      <mesh position={[0, 0, -10]} rotation={[Math.PI / -2, 0, 0]}>
        <coneGeometry args={[5, 10, 4]} />
        <meshBasicMaterial color="#fff" />
      </mesh>
    </mesh>
  )
})

const FindingMesh = memo(function FindingMesh({
  id,
  lon,
  lat,
  selected,
  site,
  heights,
  onSelect,
}: MarkerProps & { site: Site; heights: number[][] }) {
  return (
    <mesh
      position={groundPoint([lon, lat], site, heights, 6)}
      onClick={(event) => {
        event.stopPropagation()
        onSelect(id)
      }}
    >
      <octahedronGeometry args={[selected ? 12 : 7]} />
      <meshBasicMaterial color="#ffbc73" />
    </mesh>
  )
})

const Measurement = memo(function Measurement({ points }: { points: Vector3[] }) {
  return (
    <>
      {points.map((p, i) => (
        <mesh key={i} position={p}>
          <sphereGeometry args={[4]} />
          <meshBasicMaterial color="white" />
        </mesh>
      ))}
      {points.length === 2 && <Edge a={points[0]} b={points[1]} color="white" />}
    </>
  )
})

const camera: CanvasProps['camera'] = { position: [480, 640, 610], fov: 51, near: 1, far: 4000 }
const dpr: CanvasProps['dpr'] = [1, 1.5]
const gl = { antialias: true }
const setBackground: NonNullable<CanvasProps['onCreated']> = ({ scene }) => {
  scene.background = new Color('#142625')
}
function ScenePaint({ time }: { time: number }) {
  const { scene, gl, invalidate } = useThree()
  useLayoutEffect(() => {
    const node = gl.domElement.closest<HTMLElement>('.scene-canvas')
    const previous = scene.onAfterRender
    let token = 0
    scene.onAfterRender = (...args) => {
      previous.call(scene, ...args)
      if (!token && node)
        token = requestAnimationFrame(() => {
          node.dataset.renderMs = String(time)
        })
    }
    invalidate()
    return () => {
      scene.onAfterRender = previous
      cancelAnimationFrame(token)
    }
  }, [scene, gl, time, invalidate])
  return null
}

export default function TerrainScene({
  replayMs,
  site,
  route,
  assets,
  selected,
  findingId,
  findings,
  onAsset,
  onFinding,
}: TerrainProps) {
  const cleanup = useRef<(() => void) | null>(null)
  // OrbitControls uses getRootNode() to unregister its document listener.
  // Dispose in the DOM parent's layout cleanup, while the canvas is still attached.
  useLayoutEffect(() => () => cleanup.current?.(), [])

  const { data: heights, error } = useQuery({
    queryKey: ['heightmap', site.id, site.version],
    queryFn: () => localData<number[][]>(siteAsset(site, 'heightmap.json')),
    staleTime: Infinity,
  })
  const [measuring, setMeasuring] = useState(false),
    [points, setPoints] = useState<Vector3[]>([])
  const measure = useCallback(
    (p: Vector3) => setPoints((prev) => (prev.length === 1 ? [prev[0], p] : [p])),
    [],
  )
  if (error) throw error
  if (!heights) return <div className="loading">Loading elevation grid…</div>
  return (
    <div className="terrain-scene scene-canvas">
      <Canvas frameloop="demand" dpr={dpr} camera={camera} gl={gl} onCreated={setBackground}>
        <Orbit cleanup={cleanup} />
        <Surface site={site} heights={heights} onMeasure={measuring ? measure : undefined} />
        <RoutePath site={site} heights={heights} route={route} />
        {Object.values(assets).map((asset) => (
          <AssetMesh
            key={asset.id}
            id={asset.id}
            lon={asset.position[0]}
            lat={asset.position[1]}
            origin={site.origin}
            stale={lastKnown(asset)}
            up={asset.originHeight}
            heading={asset.heading}
            selected={asset.id === selected}
            onSelect={onAsset}
          />
        ))}
        {findings.map((finding) => (
          <FindingMesh
            key={finding.id}
            id={finding.id}
            lon={finding.position[0]}
            lat={finding.position[1]}
            site={site}
            heights={heights}
            selected={finding.id === findingId}
            onSelect={onFinding}
          />
        ))}
        <Measurement points={points} />
        {replayMs !== undefined && <ScenePaint time={replayMs} />}
      </Canvas>
      <LastPositions assets={assets} />
      <button
        className="measure"
        aria-pressed={measuring}
        onClick={() => {
          setMeasuring(!measuring)
          setPoints([])
        }}
      >
        <Ruler size={14} />
        {measuring
          ? points.length === 2
            ? points[0].distanceTo(points[1]).toFixed(1) +
              ' m · Δh ' +
              (points[1].y - points[0].y).toFixed(1) +
              ' m'
            : 'Pick two terrain points'
          : 'Measure model'}
      </button>
    </div>
  )
}
