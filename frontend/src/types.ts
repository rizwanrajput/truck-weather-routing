export type Level = 0 | 1 | 2 | 3 | 4

export interface Place {
  label: string
  lat: number
  lon: number
}

export interface Checkpoint {
  index: number
  mile: number
  lat: number
  lon: number
  eta: string
  level: Level | null
  label: string
  reasons: string[]
  wind_mph: number | null
  gust_mph: number | null
  rain_in_hr: number | null
  snow_in_hr: number | null
}

export interface Segment {
  from: number
  to: number
  level: Level | null
}

export type LevelKey = 'low' | 'moderate' | 'high' | 'severe' | 'no_travel'

export interface Route {
  id: string
  rank: number
  distance_miles: number
  duration_seconds: number
  arrival: string
  miles_by_level: Record<LevelKey, number>
  unknown_miles: number
  avg_risk: number | null
  max_level: Level | null
  coords: [number, number][]
  segments: Segment[]
  checkpoints: Checkpoint[]
}

export interface Heatmap {
  start: string
  hours: number
  spacing_miles: number
  points: [number, number][]
  levels: number[][]
}

export interface Plan {
  trip: {
    origin: Place
    destination: Place
    departure: string
    load_weight_lb: number
    interval_miles: number
    profile: 'truck' | 'car'
  }
  recommended_route_id: string
  recommendation_reason: string
  advisory: string | null
  routes: Route[]
  heatmap: Heatmap
}

export interface PlanRequest {
  origin: Place
  destination: Place
  departure: string
  load_weight_lb: number
  interval_miles: number
}
