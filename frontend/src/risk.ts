import type { Level, LevelKey } from './types'

export const LEVEL_LABELS = ['Low', 'Moderate', 'High', 'Severe', 'No Travel'] as const
export const LEVEL_KEYS: LevelKey[] = ['low', 'moderate', 'high', 'severe', 'no_travel']
export const LEVEL_COLORS = ['#2f9e62', '#e0b000', '#f08423', '#d62839', '#6f2dbd'] as const
export const UNKNOWN_COLOR = '#9aa3ad'

export function levelColor(level: Level | null): string {
  return level === null ? UNKNOWN_COLOR : LEVEL_COLORS[level]
}

export function levelLabel(level: Level | null): string {
  return level === null ? 'No data' : LEVEL_LABELS[level]
}
