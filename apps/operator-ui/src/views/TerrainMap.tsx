import { memo, useEffect, useMemo, useState } from 'react'
import {
  Circle,
  CircleMarker,
  ImageOverlay,
  MapContainer,
  Marker,
  Polygon,
  Polyline,
  ScaleControl,
  Tooltip,
  useMap,
} from 'react-leaflet'
import L from 'leaflet'
import { siteAsset } from '../features/sites'
import 'leaflet/dist/leaflet.css'
import { Crosshair, Layers3, Minus, Plus } from 'lucide-react'
import { fromLeaflet, toLeaflet } from '../geo'
import type { Finding, Point, Site } from '../features/models'
import { lastKnown } from '../data/model'
import type { useTelemetry } from '../data/telemetry'

type Assets = ReturnType<typeof useTelemetry>['assets']
export interface TerrainProps {
  replayMs?: number
  site: Site
  route: Point[]
  assets: Assets
  findings: Finding[]
  selected: string
  findingId: string | null
  onAsset: (id: string) => void
  onFinding: (id: string) => void
  edit?: (index: number, pos: Point) => void
}
const wpIcons = new Map<number, L.DivIcon>()
function waypointIcon(index: number) {
  let icon = wpIcons.get(index)
  if (!icon) {
    icon = L.divIcon({
      className: 'waypoint-icon',
      html: '<span>' + String(index + 1).padStart(2, '0') + '</span>',
      iconSize: [18, 18],
      iconAnchor: [9, 9],
    })
    wpIcons.set(index, icon)
  }
  return icon
}
const symbol = (html: string | HTMLElement, cls: string) =>
  L.divIcon({ className: cls, html, iconSize: [26, 26], iconAnchor: [13, 13] })
const findingsIcon = symbol('<b>!</b>', 'finding-icon')
const selectedFindingIcon = symbol('<b>!</b>', 'finding-icon selected')
const aircraft = '<svg viewBox="0 0 24 24"><path d="M12 2 21 21l-9-5-9 5Z" fill="currentColor"/></svg>'
const rover =
  '<svg viewBox="0 0 24 24"><path d="M6 4h12v16H6z" fill="currentColor"/><path d="M3 5v5m0 4v5m18-14v5m0 4v5" stroke="currentColor" stroke-width="2"/></svg>'
function AssetPin({
  asset,
  selected,
  onAsset,
}: {
  asset: Assets[string]
  selected: boolean
  onAsset: (id: string) => void
}) {
  const stale = lastKnown(asset)
  const icon = useMemo(() => {
    const glyph = document.createElement('span')
    glyph.innerHTML = asset.id === 'uav-01' ? aircraft : rover
    glyph.style.transform = `rotate(${asset.heading}deg)`
    return symbol(
      glyph,
      'asset-icon ' +
        (asset.id === 'uav-01' ? 'air' : 'ground') +
        (selected ? ' selected' : '') +
        (stale ? ' last-known' : ''),
    )
  }, [asset.id, selected, asset.heading, stale])
  return (
    <>
      <Circle
        center={toLeaflet(asset.position)}
        radius={asset.uncertainty}
        interactive={false}
        pathOptions={{
          color: !stale && asset.quality === 'gnss' ? '#d8fb86' : '#f3bf70',
          fillOpacity: 0.13,
          weight: 1,
        }}
      />
      <Marker
        position={toLeaflet(asset.position)}
        icon={icon}
        eventHandlers={{ click: () => onAsset(asset.id) }}
        zIndexOffset={selected ? 900 : 500}
        title={asset.id.toUpperCase()}
      >
        <Tooltip direction="right">
          {asset.id.toUpperCase()} · {stale ? 'last known' : asset.quality}
        </Tooltip>
      </Marker>
    </>
  )
}
export function LastPositions({ assets }: { assets: Assets }) {
  const affected = Object.values(assets).filter(lastKnown)
  if (!affected.length) return null
  return (
    <div className="last-positions">Last known · {affected.map((a) => a.id.toUpperCase()).join(' / ')}</div>
  )
}

function MapPaint({ time }: { time?: number }) {
  const map = useMap()
  useEffect(() => {
    if (time === undefined) return
    const node = map.getContainer()
    // Leaflet applies marker updates in passive effects. Allow a paint
    // after they have all committed before acknowledging this replay seek.
    let id = requestAnimationFrame(() => {
      id = requestAnimationFrame(() => {
        node.dataset.renderMs = String(time)
      })
    })
    return () => cancelAnimationFrame(id)
  }, [map, time])
  return null
}
function MapTools({ site }: { site: Site }) {
  const map = useMap()
  useEffect(() => {
    const resize = new ResizeObserver(() => map.invalidateSize())
    resize.observe(map.getContainer())
    return () => resize.disconnect()
  }, [map])
  return (
    <div className="map-tools">
      <button aria-label="Zoom in" onClick={() => map.zoomIn()}>
        <Plus size={16} />
      </button>
      <button aria-label="Zoom out" onClick={() => map.zoomOut()}>
        <Minus size={16} />
      </button>
      <button
        aria-label="Fit site to map"
        onClick={() =>
          map.fitBounds(L.latLngBounds(site.geofence.map(toLeaflet)), {
            padding: [16, 16],
          })
        }
      >
        <Crosshair size={16} />
      </button>
    </div>
  )
}
const Labels = memo(function Labels({ site }: { site: Site }) {
  if (!site.bridge) return null
  const center = site.origin
  const labels: [string, Point, string][] = [
    [
      'RIVERSIDE BRIDGE',
      [(site.bridge[0][0] + site.bridge[1][0]) / 2, (site.bridge[0][1] + site.bridge[1][1]) / 2 - 0.0004],
      'bridge',
    ],
    ['ALDER RIVER', [center[0] + 0.0011, center[1] + 0.00225], 'river'],
    ['EAST ACCESS ROAD', [center[0] + 0.0035, center[1] - 0.0019], 'road'],
  ]
  return labels.map(([label, point, cls]) => (
    <Marker
      key={label}
      interactive={false}
      keyboard={false}
      position={toLeaflet(point)}
      icon={L.divIcon({
        className: 'carto-label ' + cls,
        html: label,
        iconSize: [120, 14],
        iconAnchor: [60, 7],
      })}
    />
  ))
})
export default memo(function TerrainMap({
  site,
  route,
  assets,
  findings,
  selected,
  findingId,
  onAsset,
  onFinding,
  edit,
  replayMs,
}: TerrainProps) {
  const [layerMenu, setLayerMenu] = useState(false)
  const [layers, setLayers] = useState({
    route: true,
    fence: true,
    zones: true,
    points: false,
    labels: true,
  })
  const bounds = useMemo(() => L.latLngBounds(site.geofence.map(toLeaflet)), [site])
  const rasterBounds = useMemo(() => L.latLngBounds(site.bounds.map(toLeaflet)), [site])
  return (
    <div className="terrain-map">
      <MapContainer
        key={site.version}
        bounds={bounds}
        boundsOptions={{ padding: [16, 16] }}
        minZoom={14}
        maxZoom={20}
        zoomSnap={0.1}
        zoomDelta={0.5}
        zoomControl={false}
        attributionControl={false}
        scrollWheelZoom={false}
      >
        <ImageOverlay url={'/site/' + siteAsset(site, 'terrain.jpg')} bounds={rasterBounds} />
        {site.structures?.map((s) => (
          <Polygon key={s.name} positions={s.footprint.map(toLeaflet)} pathOptions={{ color: '#ffd78e' }}>
            <Tooltip>{s.name}</Tooltip>
          </Polygon>
        ))}
        {layers.points &&
          site.findings.map((point, index) => (
            <CircleMarker
              key={point.key}
              center={toLeaflet(point.position)}
              radius={7}
              pathOptions={{ color: '#a9dce6', fillOpacity: 0, weight: 2 }}
            >
              <Tooltip>Planned inspection point {index + 1}</Tooltip>
            </CircleMarker>
          ))}
        {layers.labels && <Labels site={site} />}
        {layers.zones &&
          site.zones.map((z) => (
            <Polygon
              key={z.name}
              positions={z.polygon.map(toLeaflet)}
              pathOptions={{
                color: '#dfb376',
                weight: 1,
                dashArray: '4 5',
                fillColor: '#efaf57',
                fillOpacity: 0.09,
              }}
            >
              <Tooltip>{z.name} · synthetic low link</Tooltip>
            </Polygon>
          ))}
        {layers.fence && (
          <Polygon
            positions={site.geofence.map(toLeaflet)}
            interactive={false}
            pathOptions={{
              color: '#bef1c2',
              dashArray: '6 6',
              weight: 1.5,
              fill: false,
              opacity: 0.65,
            }}
          />
        )}
        {layers.route && (
          <>
            <Polyline
              positions={route.map(toLeaflet)}
              pathOptions={{ color: '#283116', weight: 5, opacity: 0.65 }}
            />
            <Polyline
              positions={route.map(toLeaflet)}
              pathOptions={{ color: '#d8fa7a', weight: 2.5, dashArray: '7 5' }}
            />
            {route.map((p, i) => (
              <Marker
                key={i}
                position={toLeaflet(p)}
                icon={waypointIcon(i)}
                draggable={!!edit}
                title={'Waypoint ' + (i + 1)}
                eventHandlers={
                  edit
                    ? {
                        dragend: (e) => {
                          const ll = e.target.getLatLng()
                          edit(i, fromLeaflet(ll))
                        },
                      }
                    : {}
                }
              />
            ))}
          </>
        )}
        {findings.map((f) => (
          <Marker
            key={f.id}
            position={toLeaflet(f.position)}
            zIndexOffset={f.id === findingId ? 950 : 400}
            title={f.title}
            icon={f.id === findingId ? selectedFindingIcon : findingsIcon}
            eventHandlers={{ click: () => onFinding(f.id) }}
          >
            <Tooltip>{f.title}</Tooltip>
          </Marker>
        ))}
        {Object.values(assets).map((asset) => (
          <AssetPin key={asset.id} asset={asset} selected={asset.id === selected} onAsset={onAsset} />
        ))}
        <ScaleControl position="bottomleft" imperial={false} />
        <MapTools site={site} />
        <MapPaint time={replayMs} />
      </MapContainer>
      <LastPositions assets={assets} />
      <div className="map-layers">
        <button aria-expanded={layerMenu} onClick={() => setLayerMenu(!layerMenu)}>
          <Layers3 size={14} />
          Layers
        </button>
        {layerMenu && (
          <fieldset>
            <legend>Visible layers</legend>
            {(Object.keys(layers) as (keyof typeof layers)[]).map((k) => (
              <label key={k}>
                <input
                  type="checkbox"
                  checked={layers[k]}
                  onChange={(e) => setLayers({ ...layers, [k]: e.target.checked })}
                />
                {
                  {
                    route: 'Inspection route',
                    fence: 'Geofence',
                    zones: 'Synthetic low link',
                    points: 'Planned inspection points',
                    labels: 'Place labels',
                  }[k]
                }
              </label>
            ))}
            <p>Low-link areas use fixed scenario polygons.</p>
          </fieldset>
        )}
      </div>
      <div className="north" aria-label="North up">
        <span>N</span>
        <i />
      </div>
      <div className="map-coordinates">
        {site.origin[1].toFixed(4)}° N &nbsp; {Math.abs(site.origin[0]).toFixed(4)}° W
      </div>
    </div>
  )
})
