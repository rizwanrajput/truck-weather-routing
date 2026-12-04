import type { Place, Plan, PlanRequest } from './types'

// Empty in development (requests go through the Vite proxy); the API's URL in production.
const BASE = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')

/** Turns DRF error bodies ({detail} or {field: [messages]}) into one readable line. */
function describeError(body: unknown, status: number): string {
  if (body && typeof body === 'object') {
    const record = body as Record<string, unknown>
    if (typeof record.detail === 'string') return record.detail
    const parts: string[] = []
    const walk = (value: unknown, path: string) => {
      if (typeof value === 'string') parts.push(path ? `${path}: ${value}` : value)
      else if (Array.isArray(value)) value.forEach((v) => walk(v, path))
      else if (value && typeof value === 'object') {
        for (const [key, v] of Object.entries(value)) {
          walk(v, key === 'non_field_errors' ? path : key.replace(/_/g, ' '))
        }
      }
    }
    walk(record, '')
    if (parts.length) return parts.join(' ')
  }
  return `Request failed (${status}).`
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${BASE}${path}`, init)
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new Error('Could not reach the server. Check your connection and try again.')
  }
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(describeError(body, response.status))
  return body as T
}

export function searchPlaces(query: string, signal: AbortSignal): Promise<Place[]> {
  return request<Place[]>(`/api/places/?q=${encodeURIComponent(query)}`, { signal })
}

interface WeatherRequest {
  url: string
  cells: [number, number][]
}

function postPlan(body: unknown): Promise<Plan | { weather_requests: WeatherRequest[] }> {
  return request('/api/plan/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

/**
 * Fetch forecasts straight from the weather service, one request at a time
 * (it rejects bursts). Used when the API server itself is being rate limited:
 * the free weather tier is limited per IP address and cloud hosts share theirs.
 */
async function fetchWeather(requests: WeatherRequest[]) {
  const results = []
  for (const { url, cells } of requests) {
    let response: Response
    try {
      response = await fetch(url)
    } catch {
      throw new Error('Could not reach the weather service. Check your connection and try again.')
    }
    if (!response.ok) {
      throw new Error('The weather service is rate limiting requests. Please try again in a minute.')
    }
    results.push({ cells, data: await response.json() })
  }
  return results
}

export async function planTrip(payload: PlanRequest): Promise<Plan> {
  let body: PlanRequest & { weather?: unknown } = payload
  for (let attempt = 0; attempt < 3; attempt++) {
    const result = await postPlan(body)
    if (!('weather_requests' in result)) return result
    body = { ...payload, weather: await fetchWeather(result.weather_requests) }
  }
  throw new Error('Weather data could not be loaded. Please try again.')
}
