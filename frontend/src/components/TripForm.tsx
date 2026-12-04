import Button from '@mui/material/Button'
import InputAdornment from '@mui/material/InputAdornment'
import Stack from '@mui/material/Stack'
import TextField from '@mui/material/TextField'
import ToggleButton from '@mui/material/ToggleButton'
import ToggleButtonGroup from '@mui/material/ToggleButtonGroup'
import Typography from '@mui/material/Typography'
import { useState, type FormEvent } from 'react'
import { toLocalInputValue } from '../format'
import type { Place, PlanRequest } from '../types'
import PlaceInput from './PlaceInput'

interface Props {
  loading: boolean
  onSubmit: (request: PlanRequest) => void
}

const INTERVALS = [10, 25, 50]
const MAX_LOAD_LB = 80000

function nextHour(): Date {
  const date = new Date()
  date.setMinutes(0, 0, 0)
  date.setHours(date.getHours() + 1)
  return date
}

export default function TripForm({ loading, onSubmit }: Props) {
  const [origin, setOrigin] = useState<Place | null>(null)
  const [destination, setDestination] = useState<Place | null>(null)
  const [departure, setDeparture] = useState(() => toLocalInputValue(nextHour()))
  const [load, setLoad] = useState('40000')
  const [interval, setIntervalMiles] = useState(25)

  const loadNumber = Number(load)
  const loadValid = load !== '' && loadNumber >= 0 && loadNumber <= MAX_LOAD_LB
  const ready = origin && destination && departure && loadValid

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!origin || !destination || !loadValid) return
    onSubmit({
      origin,
      destination,
      departure: new Date(departure).toISOString(),   // local wall time -> UTC
      load_weight_lb: loadNumber,
      interval_miles: interval,
    })
  }

  return (
    <Stack component="form" spacing={1.75} onSubmit={submit}>
      <PlaceInput label="Origin" value={origin} onChange={setOrigin} />
      <PlaceInput label="Destination" value={destination} onChange={setDestination} />
      <Stack direction="row" spacing={1.5}>
        <TextField
          fullWidth
          required
          size="small"
          type="datetime-local"
          label="Departure"
          value={departure}
          onChange={(e) => setDeparture(e.target.value)}
          slotProps={{ inputLabel: { shrink: true } }}
        />
        <TextField
          required
          size="small"
          type="number"
          label="Load weight"
          value={load}
          error={!loadValid}
          helperText={loadValid ? undefined : `0 to ${MAX_LOAD_LB.toLocaleString()} lb`}
          onChange={(e) => setLoad(e.target.value)}
          sx={{ width: 170, flexShrink: 0 }}
          slotProps={{
            input: { endAdornment: <InputAdornment position="end">lb</InputAdornment> },
            htmlInput: { min: 0, max: MAX_LOAD_LB, step: 500 },
          }}
        />
      </Stack>
      <Stack direction="row" spacing={1.5} sx={{ alignItems: 'center', justifyContent: 'space-between' }}>
        <Typography variant="body2" color="text.secondary">Check weather every</Typography>
        <ToggleButtonGroup
          exclusive
          size="small"
          color="primary"
          value={interval}
          onChange={(_, next) => next && setIntervalMiles(next)}
          aria-label="Weather checkpoint spacing"
        >
          {INTERVALS.map((miles) => (
            <ToggleButton key={miles} value={miles} sx={{ px: 1.75 }}>{miles} mi</ToggleButton>
          ))}
        </ToggleButtonGroup>
      </Stack>
      <Button type="submit" variant="contained" size="large" disableElevation
        disabled={!ready} loading={loading}>
        Find safest route
      </Button>
    </Stack>
  )
}
