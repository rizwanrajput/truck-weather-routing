import PauseRounded from '@mui/icons-material/PauseRounded'
import PlayArrowRounded from '@mui/icons-material/PlayArrowRounded'
import Box from '@mui/material/Box'
import FormControlLabel from '@mui/material/FormControlLabel'
import IconButton from '@mui/material/IconButton'
import Paper from '@mui/material/Paper'
import Slider from '@mui/material/Slider'
import Stack from '@mui/material/Stack'
import Switch from '@mui/material/Switch'
import Typography from '@mui/material/Typography'
import {
  LngLatBounds, Map as MapLibreMap, Marker, NavigationControl, Popup, setWorkerUrl,
  type ExpressionSpecification, type GeoJSONSource, type MapLayerMouseEvent,
} from 'maplibre-gl'
import type { FeatureCollection } from 'geojson'
import 'maplibre-gl/dist/maplibre-gl.css'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import { useEffect, useMemo, useRef, useState } from 'react'
import { formatDuration, formatMiles, formatTimeWithZone } from '../format'
import { LEVEL_COLORS, LEVEL_LABELS, UNKNOWN_COLOR, levelColor } from '../risk'
import type { Checkpoint, Heatmap, Plan, Route } from '../types'

setWorkerUrl(workerUrl)

const MAP_STYLE = import.meta.env.VITE_MAP_STYLE ?? 'https://tiles.openfreemap.org/styles/positron'
const PLAY_HOURS_PER_SECOND = 4
const EMPTY: FeatureCollection = { type: 'FeatureCollection', features: [] }

export interface CheckpointFocus {
  routeId: string
  index: number
  nonce: number      // changes on every click so the same row can be focused twice
}

interface Props {
  plan: Plan | null
  selectedId: string | null
  focus: CheckpointFocus | null
  onSelect: (id: string) => void
}

const LEVEL_COLOR_EXPR: ExpressionSpecification = [
  'match', ['get', 'level'],
  0, LEVEL_COLORS[0], 1, LEVEL_COLORS[1], 2, LEVEL_COLORS[2], 3, LEVEL_COLORS[3], 4, LEVEL_COLORS[4],
  UNKNOWN_COLOR,
]

// ---- GeoJSON builders -------------------------------------------------------

function routeLines(routes: Route[]): FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: routes.map((route) => ({
      type: 'Feature',
      properties: { id: route.id },
      geometry: { type: 'LineString', coordinates: route.coords },
    })),
  }
}

/** The selected route cut into pieces, one per checkpoint, carrying its risk level. */
function riskSegments(route: Route | undefined): FeatureCollection {
  if (!route) return EMPTY
  return {
    type: 'FeatureCollection',
    features: route.segments.map((segment) => ({
      type: 'Feature',
      properties: { level: segment.level ?? -1 },
      geometry: { type: 'LineString', coordinates: route.coords.slice(segment.from, segment.to + 1) },
    })),
  }
}

function checkpointPoints(routes: Route[]): FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: routes.flatMap((route) => route.checkpoints.map((cp) => ({
      type: 'Feature' as const,
      properties: { routeId: route.id, index: cp.index, level: cp.level ?? -1 },
      geometry: { type: 'Point' as const, coordinates: [cp.lon, cp.lat] },
    }))),
  }
}

/** One point per grid cell with a property per forecast hour (h0, h1, ...). */
function heatmapPoints(heatmap: Heatmap): FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: heatmap.points.map((coordinates, i) => {
      const properties: Record<string, number> = {}
      heatmap.levels[i].forEach((level, hour) => { properties[`h${hour}`] = level })
      return { type: 'Feature', properties, geometry: { type: 'Point', coordinates } }
    }),
  }
}

/** Heatmap weight (0..1) at a fractional hour, blending the two nearest hours. */
function heatWeight(hour: number, maxHour: number): ExpressionSpecification {
  const lo = Math.min(Math.floor(hour), maxHour)
  const hi = Math.min(lo + 1, maxHour)
  const t = hour - lo
  return ['/', ['+', ['*', ['get', `h${lo}`], 1 - t], ['*', ['get', `h${hi}`], t]], 4]
}

/**
 * Radius in pixels that keeps neighbouring grid points blended at every zoom.
 * Ground distance per pixel halves with each zoom level, so the radius doubles.
 */
function heatRadius(heatmap: Heatmap): ExpressionSpecification {
  const lats = heatmap.points.map((p) => p[1])
  const midLat = lats.length ? (Math.min(...lats) + Math.max(...lats)) / 2 : 40
  const metersPerPixelAtZoom0 = 78271.5 * Math.cos((midLat * Math.PI) / 180)
  const radiusAtZoom0 = (heatmap.spacing_miles * 1609.344 * 1.5) / metersPerPixelAtZoom0
  return ['interpolate', ['exponential', 2], ['zoom'], 0, radiusAtZoom0, 14, radiusAtZoom0 * 2 ** 14]
}

// ---- Popups and labels (built with textContent, never innerHTML) -------------

function el(tag: string, text: string, style?: Partial<CSSStyleDeclaration>): HTMLElement {
  const node = document.createElement(tag)
  node.textContent = text
  if (style) Object.assign(node.style, style)
  return node
}

function checkpointPopup(route: Route, cp: Checkpoint): HTMLElement {
  const root = document.createElement('div')
  root.style.cssText = 'font: 13px/1.45 system-ui, sans-serif; min-width: 190px;'
  const head = el('div', `Route ${route.id} · mile ${Math.round(cp.mile)}`, { fontWeight: '700' })
  const badge = el('span', cp.label, {
    background: levelColor(cp.level), color: '#fff', borderRadius: '10px',
    padding: '1px 8px', marginLeft: '6px', fontSize: '12px', fontWeight: '600',
  })
  head.append(badge)
  root.append(head, el('div', `ETA ${formatTimeWithZone(cp.eta)}`, { color: '#586972' }))
  if (cp.level !== null) {
    const gust = cp.gust_mph !== null ? `, gusts ${Math.round(cp.gust_mph)}` : ''
    root.append(
      el('div', `Wind ${Math.round(cp.wind_mph ?? 0)} mph${gust}`),
      el('div', `Rain ${(cp.rain_in_hr ?? 0).toFixed(2)} in/hr · Snow ${(cp.snow_in_hr ?? 0).toFixed(1)} in/hr`),
    )
  }
  cp.reasons.forEach((reason) => root.append(el('div', reason, { color: '#586972', marginTop: '2px' })))
  return root
}

function routeLabel(route: Route, selected: boolean, recommended: boolean): HTMLElement {
  const text = `${recommended ? '★ ' : ''}${route.id} · ${formatDuration(route.duration_seconds)} · ${formatMiles(route.distance_miles)}`
  return el('button', text, {
    font: '600 12px system-ui, sans-serif', cursor: 'pointer', whiteSpace: 'nowrap',
    padding: '3px 9px', borderRadius: '12px',
    border: `2px solid ${levelColor(route.max_level)}`,
    background: selected ? '#0b4a5c' : '#fff', color: selected ? '#fff' : '#16242b',
    boxShadow: '0 1px 4px rgba(0,0,0,.25)',
  })
}

// ---- Component --------------------------------------------------------------

export default function MapPanel({ plan, selectedId, focus, onSelect }: Props) {
  const container = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MapLibreMap | null>(null)
  const popupRef = useRef<Popup | null>(null)
  const planRef = useRef<Plan | null>(null)
  const onSelectRef = useRef(onSelect)
  const [ready, setReady] = useState(false)
  const [hour, setHour] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [showHeat, setShowHeat] = useState(true)

  planRef.current = plan
  onSelectRef.current = onSelect
  const maxHour = plan?.heatmap.hours ?? 48

  const showCheckpoint = (routeId: string, index: number, fly: boolean) => {
    const map = mapRef.current
    const route = planRef.current?.routes.find((r) => r.id === routeId)
    const cp = route?.checkpoints[index]
    if (!map || !route || !cp) return
    popupRef.current?.remove()
    popupRef.current = new Popup({ offset: 10, maxWidth: '280px' })
      .setLngLat([cp.lon, cp.lat]).setDOMContent(checkpointPopup(route, cp)).addTo(map)
    if (fly) map.easeTo({ center: [cp.lon, cp.lat], zoom: Math.max(map.getZoom(), 7), duration: 600 })
  }

  // Create the map once.
  useEffect(() => {
    const map = new MapLibreMap({
      container: container.current!, style: MAP_STYLE, center: [-96, 38.5], zoom: 3.4,
    })
    mapRef.current = map
    map.addControl(new NavigationControl({ showCompass: false }), 'top-right')

    map.on('load', () => {
      const firstLabel = map.getStyle().layers.find((layer) => layer.type === 'symbol')?.id
      for (const id of ['heat', 'routes', 'segments', 'checkpoints']) {
        map.addSource(id, { type: 'geojson', data: EMPTY })
      }
      // Heatmap sits under the basemap labels so place names stay readable.
      map.addLayer({
        id: 'heat', type: 'heatmap', source: 'heat',
        paint: {
          'heatmap-weight': heatWeight(0, 48),
          'heatmap-intensity': 1.1,
          'heatmap-radius': 30,
          'heatmap-opacity': 0.6,
          'heatmap-color': [
            'interpolate', ['linear'], ['heatmap-density'],
            0, 'rgba(0,0,0,0)', 0.1, 'rgba(224,176,0,0)', 0.22, LEVEL_COLORS[1],
            0.45, LEVEL_COLORS[2], 0.7, LEVEL_COLORS[3], 0.95, LEVEL_COLORS[4],
          ],
        },
      }, firstLabel)
      const round = { 'line-cap': 'round', 'line-join': 'round' } as const
      map.addLayer({ id: 'routes-hit', type: 'line', source: 'routes', layout: round,
        paint: { 'line-color': '#000', 'line-opacity': 0, 'line-width': 18 } })
      map.addLayer({ id: 'routes', type: 'line', source: 'routes', layout: round,
        paint: { 'line-color': '#6f8591', 'line-width': 4, 'line-opacity': 0.75 } })
      map.addLayer({ id: 'segments-casing', type: 'line', source: 'segments', layout: round,
        paint: { 'line-color': '#10242c', 'line-width': 9 } })
      map.addLayer({ id: 'segments', type: 'line', source: 'segments', layout: round,
        paint: { 'line-color': LEVEL_COLOR_EXPR, 'line-width': 6 } })
      map.addLayer({ id: 'checkpoints', type: 'circle', source: 'checkpoints',
        paint: {
          'circle-color': LEVEL_COLOR_EXPR,
          'circle-stroke-color': '#fff',
          'circle-stroke-width': 1.5,
          'circle-radius': ['interpolate', ['linear'], ['zoom'], 4, 3, 8, 6, 12, 8],
        } })

      map.on('click', 'checkpoints', (event: MapLayerMouseEvent) => {
        const props = event.features?.[0]?.properties
        if (!props) return
        onSelectRef.current(props.routeId)
        showCheckpoint(props.routeId, props.index, false)
      })
      map.on('click', 'routes-hit', (event: MapLayerMouseEvent) => {
        const hitCheckpoint = map.queryRenderedFeatures(event.point, { layers: ['checkpoints'] }).length > 0
        const id = event.features?.[0]?.properties?.id
        if (id && !hitCheckpoint) onSelectRef.current(id)
      })
      for (const layer of ['checkpoints', 'routes-hit']) {
        map.on('mouseenter', layer, () => { map.getCanvas().style.cursor = 'pointer' })
        map.on('mouseleave', layer, () => { map.getCanvas().style.cursor = '' })
      }
      setReady(true)
    })
    return () => { map.remove(); mapRef.current = null }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // New plan: load routes, checkpoints and heatmap, then frame the trip.
  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready) return
    popupRef.current?.remove()
    setPlaying(false)
    setHour(0)
    const source = (id: string) => map.getSource(id) as GeoJSONSource
    if (!plan) {
      for (const id of ['heat', 'routes', 'segments', 'checkpoints']) source(id).setData(EMPTY)
      return
    }
    source('routes').setData(routeLines(plan.routes))
    source('checkpoints').setData(checkpointPoints(plan.routes))
    source('heat').setData(heatmapPoints(plan.heatmap))
    map.setPaintProperty('heat', 'heatmap-radius', heatRadius(plan.heatmap))

    const bounds = new LngLatBounds()
    plan.routes.forEach((route) => route.coords.forEach((c) => bounds.extend(c)))
    map.fitBounds(bounds, { padding: { top: 60, bottom: 150, left: 50, right: 50 }, duration: 800 })
  }, [plan, ready])

  // Selection: colour the chosen route by risk, dim the others, refresh labels.
  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready) return
    const selected = plan?.routes.find((r) => r.id === selectedId)
    ;(map.getSource('segments') as GeoJSONSource).setData(riskSegments(selected))
    const isSelected: ExpressionSpecification = ['==', ['get', 'routeId'], selectedId ?? '']
    map.setPaintProperty('checkpoints', 'circle-opacity', ['case', isSelected, 1, 0.45])
    map.setPaintProperty('checkpoints', 'circle-stroke-opacity', ['case', isSelected, 1, 0.3])
    map.setLayoutProperty('checkpoints', 'circle-sort-key', ['case', isSelected, 1, 0])

    const markers = (plan?.routes ?? []).map((route, i) => {
      // Stagger labels along the routes so they do not stack where routes overlap.
      const at = route.coords[Math.floor(route.coords.length * (0.3 + 0.2 * i))] ?? route.coords[0]
      const label = routeLabel(route, route.id === selectedId, route.id === plan!.recommended_route_id)
      label.addEventListener('click', () => onSelectRef.current(route.id))
      return new Marker({ element: label, anchor: 'bottom', offset: [0, -8] }).setLngLat(at).addTo(map)
    })
    return () => markers.forEach((marker) => marker.remove())
  }, [plan, selectedId, ready])

  // A checkpoint picked in the side list.
  useEffect(() => {
    if (focus && ready) showCheckpoint(focus.routeId, focus.index, true)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focus, ready])

  // Heatmap time and visibility. Only a paint property changes, so scrubbing is cheap.
  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready) return
    map.setPaintProperty('heat', 'heatmap-weight', heatWeight(hour, maxHour))
  }, [hour, maxHour, ready])

  useEffect(() => {
    const map = mapRef.current
    if (!map || !ready) return
    map.setLayoutProperty('heat', 'visibility', showHeat ? 'visible' : 'none')
  }, [showHeat, ready])

  // Playback loop.
  useEffect(() => {
    if (!playing) return
    let frame = 0
    let last = performance.now()
    const tick = (now: number) => {
      const elapsed = (now - last) / 1000
      last = now
      setHour((h) => {
        const next = h + elapsed * PLAY_HOURS_PER_SECOND
        return next >= maxHour ? 0 : next
      })
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [playing, maxHour])

  const sliderTime = useMemo(() => {
    if (!plan) return ''
    const time = new Date(new Date(plan.heatmap.start).getTime() + Math.round(hour) * 3600_000)
    return formatTimeWithZone(time)
  }, [plan, hour])

  return (
    <Box sx={{ position: 'relative', width: '100%', height: '100%', minHeight: 320 }}>
      <Box ref={container} sx={{ position: 'absolute', inset: 0 }} />

      <Paper elevation={3} sx={{ position: 'absolute', top: 12, left: 12, px: 1.25, py: 0.75 }}>
        <Stack direction="row" spacing={1.25} sx={{ flexWrap: 'wrap', rowGap: 0.5 }}>
          {LEVEL_LABELS.map((label, level) => (
            <Stack key={label} direction="row" spacing={0.5} sx={{ alignItems: 'center' }}>
              <Box sx={{ width: 10, height: 10, borderRadius: '50%', bgcolor: LEVEL_COLORS[level] }} />
              <Typography variant="caption">{label}</Typography>
            </Stack>
          ))}
        </Stack>
      </Paper>

      {plan && (
        <Paper elevation={3} sx={{
          position: 'absolute', left: 12, right: 12, bottom: 28, mx: 'auto', maxWidth: 640,
          px: 2, pt: 1, pb: 2,
        }}>
          <Stack direction="row" sx={{ alignItems: 'center', justifyContent: 'space-between' }}>
            <Typography variant="body2">
              <b>Weather risk forecast</b>{' '}
              <Box component="span" sx={{ color: 'text.secondary' }}>
                +{Math.round(hour)} h · {sliderTime}
              </Box>
            </Typography>
            <FormControlLabel
              sx={{ mr: 0, flexShrink: 0 }}
              label={<Typography variant="caption">Heatmap</Typography>}
              control={<Switch size="small" checked={showHeat} onChange={(e) => setShowHeat(e.target.checked)} />}
            />
          </Stack>
          <Stack direction="row" spacing={1.5} sx={{ alignItems: 'center' }}>
            <IconButton size="small" color="primary" disabled={!showHeat}
              aria-label={playing ? 'Pause forecast' : 'Play forecast'}
              onClick={() => setPlaying((p) => !p)}>
              {playing ? <PauseRounded /> : <PlayArrowRounded />}
            </IconButton>
            <Slider
              size="small"
              min={0}
              max={maxHour}
              step={playing ? 0.01 : 1}
              value={hour}
              disabled={!showHeat}
              marks={[0, 12, 24, 36, 48].filter((h) => h <= maxHour).map((h) => ({ value: h, label: `${h}h` }))}
              onChange={(_, value) => { setPlaying(false); setHour(value as number) }}
              aria-label="Forecast hour after departure"
              sx={{ mr: 1.5 }}
            />
          </Stack>
        </Paper>
      )}
    </Box>
  )
}
