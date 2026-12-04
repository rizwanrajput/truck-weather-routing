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

export function planTrip(payload: PlanRequest): Promise<Plan> {
  return request<Plan>('/api/plan/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}
