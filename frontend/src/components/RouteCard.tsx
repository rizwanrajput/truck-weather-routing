import StarRounded from '@mui/icons-material/StarRounded'
import Box from '@mui/material/Box'
import Chip from '@mui/material/Chip'
import Collapse from '@mui/material/Collapse'
import Paper from '@mui/material/Paper'
import Stack from '@mui/material/Stack'
import Tooltip from '@mui/material/Tooltip'
import Typography from '@mui/material/Typography'
import { memo } from 'react'
import { formatDuration, formatMiles, formatTime } from '../format'
import { LEVEL_COLORS, LEVEL_KEYS, LEVEL_LABELS, UNKNOWN_COLOR, levelColor, levelLabel } from '../risk'
import type { Checkpoint, Route } from '../types'

interface Props {
  route: Route
  selected: boolean
  recommended: boolean
  onSelect: (id: string) => void
  onFocusCheckpoint: (routeId: string, index: number) => void
}

/** Stacked bar: share of the route's miles at each risk level. */
function RiskBar({ route }: { route: Route }) {
  const parts: { miles: number; color: string; label: string }[] = LEVEL_KEYS.map((key, level) => ({
    miles: route.miles_by_level[key], color: LEVEL_COLORS[level], label: LEVEL_LABELS[level],
  }))
  parts.push({ miles: route.unknown_miles, color: UNKNOWN_COLOR, label: 'No data' })
  return (
    <Box sx={{ display: 'flex', height: 8, borderRadius: 4, overflow: 'hidden', bgcolor: 'grey.200' }}>
      {parts.filter((p) => p.miles > 0).map((p) => (
        <Tooltip key={p.label} title={`${p.label}: ${formatMiles(p.miles)}`}>
          <Box sx={{ flexGrow: p.miles, flexBasis: 0, bgcolor: p.color }} />
        </Tooltip>
      ))}
    </Box>
  )
}

function weatherText(cp: Checkpoint): string {
  if (cp.level === null) return 'No forecast'
  const parts = [`${Math.round(cp.wind_mph ?? 0)} mph`]
  if ((cp.rain_in_hr ?? 0) >= 0.01) parts.push(`rain ${cp.rain_in_hr!.toFixed(2)}"`)
  if ((cp.snow_in_hr ?? 0) >= 0.05) parts.push(`snow ${cp.snow_in_hr!.toFixed(1)}"`)
  return parts.join(' · ')
}

function RouteCard({ route, selected, recommended, onSelect, onFocusCheckpoint }: Props) {
  const worst = LEVEL_KEYS
    .map((key, level) => ({ level, miles: route.miles_by_level[key] }))
    .filter((p) => p.level >= 2 && p.miles > 0)
    .reverse()

  return (
    <Paper
      variant="outlined"
      sx={{
        borderColor: selected ? 'primary.main' : 'divider',
        borderWidth: selected ? 2 : 1,
        m: selected ? 0 : '1px',
        overflow: 'hidden',
        transition: 'border-color 120ms',
      }}
    >
      <Box
        role="button"
        tabIndex={0}
        aria-pressed={selected}
        onClick={() => onSelect(route.id)}
        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelect(route.id) } }}
        sx={{ p: 1.5, cursor: 'pointer', '&:hover': { bgcolor: 'action.hover' } }}
      >
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center', mb: 0.75 }}>
          <Typography variant="subtitle2">Route {route.id}</Typography>
          {recommended && (
            <Chip size="small" color="primary" icon={<StarRounded />} label="Recommended" />
          )}
          <Box sx={{ flexGrow: 1 }} />
          <Chip
            size="small"
            label={`Worst: ${levelLabel(route.max_level)}`}
            sx={{ bgcolor: levelColor(route.max_level), color: '#fff', fontWeight: 600 }}
          />
        </Stack>
        <Stack direction="row" spacing={2} sx={{ alignItems: 'baseline', mb: 1 }}>
          <Typography variant="h6" component="span">{formatDuration(route.duration_seconds)}</Typography>
          <Typography variant="body2" color="text.secondary">{formatMiles(route.distance_miles)}</Typography>
          <Typography variant="body2" color="text.secondary">Arrive {formatTime(route.arrival)}</Typography>
        </Stack>
        <RiskBar route={route} />
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.75 }}>
          {worst.length
            ? worst.map((p) => `${LEVEL_LABELS[p.level]} ${formatMiles(p.miles)}`).join(' · ')
            : 'No High, Severe or No Travel miles'}
        </Typography>
      </Box>

      <Collapse in={selected} unmountOnExit>
        <Box sx={{ borderTop: 1, borderColor: 'divider', maxHeight: 260, overflowY: 'auto' }}>
          {route.checkpoints.map((cp) => (
            <Box
              key={cp.index}
              role="button"
              tabIndex={0}
              onClick={() => onFocusCheckpoint(route.id, cp.index)}
              onKeyDown={(e) => { if (e.key === 'Enter') onFocusCheckpoint(route.id, cp.index) }}
              sx={{
                display: 'grid', gridTemplateColumns: '10px 50px 88px minmax(0, 1fr)', gap: 1,
                alignItems: 'center', px: 1.5, py: 0.6, cursor: 'pointer', fontSize: 13,
                '&:hover': { bgcolor: 'action.hover' },
              }}
            >
              <Box sx={{ width: 10, height: 10, borderRadius: '50%', bgcolor: levelColor(cp.level) }} />
              <span>{Math.round(cp.mile)} mi</span>
              <Box component="span" sx={{ color: 'text.secondary' }}>{formatTime(cp.eta)}</Box>
              <Box component="span" sx={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                <b>{cp.label}</b> <Box component="span" sx={{ color: 'text.secondary' }}>{weatherText(cp)}</Box>
              </Box>
            </Box>
          ))}
        </Box>
      </Collapse>
    </Paper>
  )
}

export default memo(RouteCard)
