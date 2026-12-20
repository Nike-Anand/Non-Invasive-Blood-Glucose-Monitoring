import { useCallback, useEffect, useRef, useState } from 'react'

import { ApiError, api } from '../services/api'
import type {
  EvaluationResponse,
  HealthResponse,
  HistoryFilters,
  LatestReading,
  Prediction,
  Reading,
} from '../types/api'

export interface Resource<T> {
  data: T | null
  loading: boolean
  error: ApiError | null
}

export interface DashboardData {
  health: Resource<HealthResponse>
  latestReading: Resource<LatestReading>
  latestPrediction: Resource<Prediction>
  readings: Resource<Reading[]>
  readingFilters: HistoryFilters
  predictions: Resource<Prediction[]>
  evaluation: Resource<EvaluationResponse>
  refreshing: boolean
  refreshedAt: Date | null
  refreshAll: () => Promise<void>
  loadReadings: (filters: HistoryFilters) => Promise<void>
  loadPredictions: (filters: HistoryFilters) => Promise<void>
}

const DEFAULT_FILTERS: HistoryFilters = {
  deviceId: 'SIM-DEVICE-001',
  limit: 100,
}

function initialResource<T>(): Resource<T> {
  return { data: null, loading: true, error: null }
}

function applyResult<T>(
  result: PromiseSettledResult<T | null>,
  setter: (update: (current: Resource<T>) => Resource<T>) => void,
): void {
  if (result.status === 'fulfilled') {
    setter(() => ({ data: result.value, loading: false, error: null }))
    return
  }
  const error =
    result.reason instanceof ApiError
      ? result.reason
      : new ApiError('UNEXPECTED_ERROR', 'An unexpected error occurred.')
  setter((current) => ({ ...current, loading: false, error }))
}

function setLoading<T>(setter: (update: (current: Resource<T>) => Resource<T>) => void): void {
  setter((current) => ({ ...current, loading: true, error: null }))
}

export function useDashboardData(): DashboardData {
  const [health, setHealth] = useState<Resource<HealthResponse>>(initialResource)
  const [latestReading, setLatestReading] = useState<Resource<LatestReading>>(initialResource)
  const [latestPrediction, setLatestPrediction] = useState<Resource<Prediction>>(initialResource)
  const [readings, setReadings] = useState<Resource<Reading[]>>(initialResource)
  const [readingFilters, setReadingFilters] = useState<HistoryFilters>(DEFAULT_FILTERS)
  const [predictions, setPredictions] = useState<Resource<Prediction[]>>(initialResource)
  const [evaluation, setEvaluation] = useState<Resource<EvaluationResponse>>(initialResource)
  const [refreshing, setRefreshing] = useState(false)
  const [refreshedAt, setRefreshedAt] = useState<Date | null>(null)
  const refreshSequence = useRef(0)
  const readingSequence = useRef(0)
  const predictionSequence = useRef(0)
  const initialLoadStarted = useRef(false)
  const readingFiltersRef = useRef(readingFilters)
  const predictionFilters = useRef(DEFAULT_FILTERS)

  const refreshAll = useCallback(async () => {
    const sequence = ++refreshSequence.current
    const readingRequest = ++readingSequence.current
    const predictionRequest = ++predictionSequence.current
    setRefreshing(true)
    setLoading(setHealth)
    setLoading(setLatestReading)
    setLoading(setLatestPrediction)
    setLoading(setReadings)
    setLoading(setPredictions)
    setLoading(setEvaluation)

    const results = await Promise.allSettled([
      api.getHealth(),
      api.getLatestReading(readingFiltersRef.current.deviceId),
      api.getLatestPrediction(predictionFilters.current.deviceId),
      api.getReadingHistory(readingFiltersRef.current),
      api.getPredictionHistory(predictionFilters.current),
      api.getEvaluation(),
    ])

    if (sequence !== refreshSequence.current) return
    applyResult(results[0], setHealth)
    applyResult(results[1], setLatestReading)
    applyResult(results[2], setLatestPrediction)
    if (readingRequest === readingSequence.current) applyResult(results[3], setReadings)
    if (predictionRequest === predictionSequence.current) {
      applyResult(results[4], setPredictions)
    }
    applyResult(results[5], setEvaluation)
    setRefreshedAt(new Date())
    setRefreshing(false)
  }, [])

  const loadReadings = useCallback(async (filters: HistoryFilters) => {
    const appliedFilters = { ...filters }
    readingFiltersRef.current = appliedFilters
    setReadingFilters(appliedFilters)
    const sequence = ++readingSequence.current
    setLoading(setReadings)
    try {
      const data = await api.getReadingHistory(appliedFilters)
      if (sequence === readingSequence.current) {
        setReadings({ data, loading: false, error: null })
      }
    } catch (error) {
      if (sequence === readingSequence.current) {
        setReadings((current) => ({
          ...current,
          loading: false,
          error:
            error instanceof ApiError
              ? error
              : new ApiError('UNEXPECTED_ERROR', 'An unexpected error occurred.'),
        }))
      }
    }
  }, [])

  const loadPredictions = useCallback(async (filters: HistoryFilters) => {
    predictionFilters.current = filters
    const sequence = ++predictionSequence.current
    setLoading(setPredictions)
    try {
      const data = await api.getPredictionHistory(filters)
      if (sequence === predictionSequence.current) {
        setPredictions({ data, loading: false, error: null })
      }
    } catch (error) {
      if (sequence === predictionSequence.current) {
        setPredictions((current) => ({
          ...current,
          loading: false,
          error:
            error instanceof ApiError
              ? error
              : new ApiError('UNEXPECTED_ERROR', 'An unexpected error occurred.'),
        }))
      }
    }
  }, [])

  useEffect(() => {
    if (initialLoadStarted.current) return
    initialLoadStarted.current = true
    void refreshAll()
  }, [refreshAll])

  return {
    health,
    latestReading,
    latestPrediction,
    readings,
    readingFilters,
    predictions,
    evaluation,
    refreshing,
    refreshedAt,
    refreshAll,
    loadReadings,
    loadPredictions,
  }
}
