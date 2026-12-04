import Alert from '@mui/material/Alert'
import Box from '@mui/material/Box'
import LinearProgress from '@mui/material/LinearProgress'
import Stack from '@mui/material/Stack'
import Typography from '@mui/material/Typography'
import { useCallback, useMemo, useRef, useState } from 'react'
import { planTrip } from './api'
import MapPanel, { type CheckpointFocus } from './components/MapPanel'
import RouteCard from './components/RouteCard'
import TripForm from './components/TripForm'
import type { Plan, PlanRequest } from './types'

export default function App() {
  const [plan, setPlan] = useState<Plan | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [focus, setFocus] = useState<CheckpointFocus | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const latestRequest = useRef(0)

  const submit = useCallback(async (request: PlanRequest) => {
    const requestId = ++latestRequest.current
    setLoading(true)
    setError(null)
    try {
      const result = await planTrip(request)
      if (requestId !== latestRequest.current) return      // a newer search replaced this one
      setPlan(result)
      setSelectedId(result.recommended_route_id)
      setFocus(null)
    } catch (err) {
      if (requestId !== latestRequest.current) return
      setError(err instanceof Error ? err.message : 'Something went wrong.')
    } finally {
      if (requestId === latestRequest.current) setLoading(false)
    }
  }, [])

  const focusCheckpoint = useCallback((routeId: string, index: number) => {
    setFocus({ routeId, index, nonce: Date.now() })
  }, [])

  const rankedRoutes = useMemo(
    () => (plan ? [...plan.routes].sort((a, b) => a.rank - b.rank) : []),
    [plan],
  )

  return (
    <Box sx={{
      display: 'grid', height: '100dvh',
      gridTemplateColumns: { xs: 'minmax(0, 1fr)', md: '420px minmax(0, 1fr)' },
      gridTemplateRows: { xs: '48dvh auto', md: '1fr' },
    }}>
      <Box sx={{
        order: { xs: 2, md: 1 }, minWidth: 0, overflowY: { md: 'auto' }, bgcolor: 'background.paper',
        borderRight: { md: 1 }, borderColor: { md: 'divider' },
      }}>
        <Box sx={{ px: 2.5, py: 2, bgcolor: 'primary.main', color: 'primary.contrastText' }}>
          <Typography variant="h6" component="h1">Weather-Aware Truck Routing</Typography>
          <Typography variant="body2" sx={{ opacity: 0.85 }}>
            Compare three routes by forecast wind, rain and snow at the time you will be there.
          </Typography>
        </Box>
        {loading && <LinearProgress />}

        <Stack spacing={2} sx={{ p: 2.5 }}>
          <TripForm loading={loading} onSubmit={submit} />
          {error && <Alert severity="error" onClose={() => setError(null)}>{error}</Alert>}

          {plan && (
            <>
              {plan.advisory && <Alert severity="warning">{plan.advisory}</Alert>}
              {plan.trip.profile === 'car' && (
                <Alert severity="info">
                  Truck routing was not available for this trip, so routes follow standard roads.
                </Alert>
              )}
              <Alert severity="success" icon={false} sx={{ '& .MuiAlert-message': { width: '100%' } }}>
                <Typography variant="subtitle2">Recommended: Route {plan.recommended_route_id}</Typography>
                <Typography variant="body2">{plan.recommendation_reason}</Typography>
              </Alert>
              <Stack spacing={1.25}>
                {rankedRoutes.map((route) => (
                  <RouteCard
                    key={route.id}
                    route={route}
                    selected={route.id === selectedId}
                    recommended={route.id === plan.recommended_route_id}
                    onSelect={setSelectedId}
                    onFocusCheckpoint={focusCheckpoint}
                  />
                ))}
              </Stack>
              <Typography variant="caption" color="text.secondary">
                Times are shown in your local time zone. Weather is checked every{' '}
                {plan.trip.interval_miles} miles at the estimated arrival time.
                Forecast data by Open-Meteo, routing by TomTom.
              </Typography>
            </>
          )}
        </Stack>
      </Box>

      <Box sx={{ order: { xs: 1, md: 2 }, minWidth: 0 }}>
        <MapPanel plan={plan} selectedId={selectedId} focus={focus} onSelect={setSelectedId} />
      </Box>
    </Box>
  )
}
