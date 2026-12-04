import Autocomplete from '@mui/material/Autocomplete'
import TextField from '@mui/material/TextField'
import { useEffect, useState } from 'react'
import { searchPlaces } from '../api'
import type { Place } from '../types'

interface Props {
  label: string
  value: Place | null
  onChange: (place: Place | null) => void
}

const DEBOUNCE_MS = 300

/** Address box with server-side type-ahead. */
export default function PlaceInput({ label, value, onChange }: Props) {
  const [text, setText] = useState('')
  const [options, setOptions] = useState<Place[]>([])
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    const query = text.trim()
    if (query.length < 3 || query === value?.label) {
      setOptions([])
      setLoading(false)
      return
    }
    const controller = new AbortController()
    setLoading(true)
    const timer = setTimeout(() => {
      searchPlaces(query, controller.signal)
        .then((places) => { setOptions(places); setLoading(false) })
        .catch((error) => {
          if (error.name !== 'AbortError') { setOptions([]); setLoading(false) }
        })
    }, DEBOUNCE_MS)
    return () => { clearTimeout(timer); controller.abort() }
  }, [text, value])

  return (
    <Autocomplete
      fullWidth
      size="small"
      options={options}
      value={value}
      loading={loading}
      filterOptions={(x) => x}
      getOptionLabel={(option) => option.label}
      getOptionKey={(option) => `${option.label}|${option.lat}|${option.lon}`}
      isOptionEqualToValue={(a, b) => a.lat === b.lat && a.lon === b.lon}
      noOptionsText={text.trim().length < 3 ? 'Type at least 3 characters' : 'No matches'}
      onChange={(_, place) => onChange(place)}
      onInputChange={(_, input) => setText(input)}
      renderInput={(params) => <TextField {...params} label={label} required />}
    />
  )
}
