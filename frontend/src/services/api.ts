import type {
  EvaluationResponse,
  HealthResponse,
  HistoryFilters,
  LatestReading,
  ModelEvaluation,
  Prediction,
  PredictionStatus,
  Reading,
  RegressionMetrics,
} from '../types/api'

const DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000/api/v1'
const API_TIMEOUT_MS = 10_000
const READING_ID_PATTERN = /^READING-[A-Z0-9-]+$/
const DEVICE_ID_PATTERN = /^SIM-[A-Z0-9-]+$/
const UTC_TIMESTAMP_PATTERN =
  /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?Z$/
const READING_FIELDS = [
  'reading_id',
  'device_id',
  'timestamp',
  'nir_intensity',
  'ppg_red',
  'ppg_ir',
  'temperature_c',
  'motion_x',
  'motion_y',
  'motion_z',
  'contact_pressure',
  'signal_quality',
]
const PREDICTION_FIELDS = [
  'prediction_id',
  'timestamp',
  'window_id',
  'reading_ids',
  'estimated_glucose_mg_dl',
  'model_version',
  'input_quality',
  'prediction_status',
  'synthetic_data_indicator',
]

export class ApiError extends Error {
  readonly code: string
  readonly requestId: string | null
  readonly status: number | null

  constructor(
    code: string,
    message: string,
    requestId: string | null = null,
    status: number | null = null,
  ) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.requestId = requestId
    this.status = status
  }
}

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL?.trim()
  return (configured || DEFAULT_API_BASE_URL).replace(/\/+$/, '')
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function hasExactFields(value: Record<string, unknown>, fields: string[]): boolean {
  return fields.length === Object.keys(value).length && fields.every((field) => field in value)
}

function requireString(value: unknown, field: string): string {
  if (typeof value !== 'string' || value.length === 0) {
    throw new Error(`${field} must be a non-empty string`)
  }
  return value
}

function requireNumber(
  value: unknown,
  field: string,
  minimum: number,
  maximum: number,
): number {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < minimum || value > maximum) {
    throw new Error(`${field} is outside the expected numeric range`)
  }
  return value
}

function requireInteger(
  value: unknown,
  field: string,
  minimum: number,
  maximum: number,
): number {
  const number = requireNumber(value, field, minimum, maximum)
  if (!Number.isInteger(number)) {
    throw new Error(`${field} must be an integer`)
  }
  return number
}

function requireUtcTimestamp(value: unknown, field: string): string {
  if (typeof value !== 'string') {
    throw new Error(`${field} must be an ISO-8601 UTC timestamp`)
  }
  const match = UTC_TIMESTAMP_PATTERN.exec(value)
  if (!match || match[0] !== value) {
    throw new Error(`${field} must be an ISO-8601 UTC timestamp`)
  }
  const [, yearText, monthText, dayText, hourText, minuteText, secondText] = match
  const year = Number(yearText)
  const month = Number(monthText)
  const day = Number(dayText)
  const hour = Number(hourText)
  const minute = Number(minuteText)
  const second = Number(secondText)
  const daysPerMonth = [
    31,
    year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0) ? 29 : 28,
    31,
    30,
    31,
    30,
    31,
    31,
    30,
    31,
    30,
    31,
  ]
  if (
    year < 1 ||
    month < 1 ||
    month > 12 ||
    day < 1 ||
    day > daysPerMonth[month - 1] ||
    hour > 23 ||
    minute > 59 ||
    second > 59
  ) {
    throw new Error(`${field} must be an ISO-8601 UTC timestamp`)
  }
  return value
}

function requireIndicator(value: unknown, field: string): 'SIMULATED_ESTIMATE' {
  if (value !== 'SIMULATED_ESTIMATE') {
    throw new Error(`${field} must identify synthetic data`)
  }
  return value
}

function isPredictionStatus(value: unknown): value is PredictionStatus {
  return value === 'ok' || value === 'low_quality' || value === 'error'
}

export function parseReading(value: unknown): Reading {
  if (!isRecord(value) || !hasExactFields(value, READING_FIELDS)) {
    throw new Error('Reading response does not match the sensor schema')
  }
  const readingId = requireString(value.reading_id, 'reading_id')
  const deviceId = requireString(value.device_id, 'device_id')
  if (
    readingId.length > 128 ||
    deviceId.length > 64 ||
    !READING_ID_PATTERN.test(readingId) ||
    !DEVICE_ID_PATTERN.test(deviceId)
  ) {
    throw new Error('Reading identifiers do not match the sensor schema')
  }

  return {
    reading_id: readingId,
    device_id: deviceId,
    timestamp: requireUtcTimestamp(value.timestamp, 'timestamp'),
    nir_intensity: requireNumber(value.nir_intensity, 'nir_intensity', 0, 1),
    ppg_red: requireNumber(value.ppg_red, 'ppg_red', 0, 1),
    ppg_ir: requireNumber(value.ppg_ir, 'ppg_ir', 0, 1),
    temperature_c: requireNumber(value.temperature_c, 'temperature_c', 20, 45),
    motion_x: requireNumber(value.motion_x, 'motion_x', -16, 16),
    motion_y: requireNumber(value.motion_y, 'motion_y', -16, 16),
    motion_z: requireNumber(value.motion_z, 'motion_z', -16, 16),
    contact_pressure: requireNumber(value.contact_pressure, 'contact_pressure', 0, 1),
    signal_quality: requireInteger(value.signal_quality, 'signal_quality', 0, 100),
  }
}

export function parsePrediction(value: unknown): Prediction {
  if (!isRecord(value) || !hasExactFields(value, PREDICTION_FIELDS)) {
    throw new Error('Prediction response does not match the ML output schema')
  }
  const readingIds = value.reading_ids
  if (
    !Array.isArray(readingIds) ||
    readingIds.length !== 60 ||
    !readingIds.every(
      (id): id is string => typeof id === 'string' && READING_ID_PATTERN.test(id),
    ) ||
    new Set(readingIds).size !== 60
  ) {
    throw new Error('Prediction must reference 60 unique reading IDs')
  }
  if (!isPredictionStatus(value.prediction_status)) {
    throw new Error('Prediction status is not supported')
  }
  const modelVersion = requireString(value.model_version, 'model_version')
  if (!/^v\d+\.\d+\.\d+$/.test(modelVersion)) {
    throw new Error('model_version does not match the expected version format')
  }
  const estimate = value.estimated_glucose_mg_dl
  let parsedEstimate: number | null
  if (value.prediction_status === 'error') {
    if (estimate !== null) {
      throw new Error('Error predictions must not include a glucose estimate')
    }
    parsedEstimate = null
  } else {
    parsedEstimate = requireNumber(estimate, 'estimated_glucose_mg_dl', 40, 400)
  }

  return {
    prediction_id: requireString(value.prediction_id, 'prediction_id'),
    timestamp: requireUtcTimestamp(value.timestamp, 'timestamp'),
    window_id: requireString(value.window_id, 'window_id'),
    reading_ids: readingIds,
    estimated_glucose_mg_dl: parsedEstimate,
    model_version: modelVersion,
    input_quality: requireInteger(value.input_quality, 'input_quality', 0, 100),
    prediction_status: value.prediction_status,
    synthetic_data_indicator: requireIndicator(
      value.synthetic_data_indicator,
      'synthetic_data_indicator',
    ),
  }
}

function parseLatestReading(value: unknown): LatestReading {
  if (
    !isRecord(value) ||
    !hasExactFields(value, [
      'device_id',
      'reading_id',
      'timestamp',
      'reading',
      'prediction',
      'synthetic_data_indicator',
    ])
  ) {
    throw new Error('Latest reading response must be an object')
  }
  const reading = parseReading(value.reading)
  const deviceId = requireString(value.device_id, 'device_id')
  const readingId = requireString(value.reading_id, 'reading_id')
  const timestamp = requireUtcTimestamp(value.timestamp, 'timestamp')
  const prediction = value.prediction === null ? null : parsePrediction(value.prediction)
  if (
    deviceId !== reading.device_id ||
    readingId !== reading.reading_id ||
    timestamp !== reading.timestamp
  ) {
    throw new Error('Latest reading wrapper does not match its nested reading')
  }
  return {
    device_id: deviceId,
    reading_id: readingId,
    timestamp,
    reading,
    prediction,
    synthetic_data_indicator: requireIndicator(
      value.synthetic_data_indicator,
      'synthetic_data_indicator',
    ),
  }
}

function parseHealth(value: unknown): HealthResponse {
  if (
    !isRecord(value) ||
    !hasExactFields(value, [
      'status',
      'aws_connected',
      'ml_inference_connected',
      'synthetic_data_indicator',
    ]) ||
    (value.status !== 'ok' && value.status !== 'degraded') ||
    typeof value.aws_connected !== 'boolean' ||
    typeof value.ml_inference_connected !== 'boolean'
  ) {
    throw new Error('Health response does not match the API contract')
  }
  return {
    status: value.status,
    aws_connected: value.aws_connected,
    ml_inference_connected: value.ml_inference_connected,
    synthetic_data_indicator: requireIndicator(
      value.synthetic_data_indicator,
      'synthetic_data_indicator',
    ),
  }
}

function parseRegressionMetrics(value: unknown): RegressionMetrics {
  if (!isRecord(value) || !hasExactFields(value, ['mae', 'rmse', 'mape', 'r2', 'sample_count'])) {
    throw new Error('Evaluation metrics do not match the evaluation schema')
  }
  return {
    mae: requireNumber(value.mae, 'mae', -Number.MAX_VALUE, Number.MAX_VALUE),
    rmse: requireNumber(value.rmse, 'rmse', 0, Number.MAX_VALUE),
    mape: requireNumber(value.mape, 'mape', -Number.MAX_VALUE, Number.MAX_VALUE),
    r2: requireNumber(value.r2, 'r2', -Number.MAX_VALUE, Number.MAX_VALUE),
    sample_count: requireInteger(value.sample_count, 'sample_count', 1, Number.MAX_SAFE_INTEGER),
  }
}

function parseModelEvaluation(value: unknown): ModelEvaluation {
  if (
    !isRecord(value) ||
    !hasExactFields(value, ['validation', 'test', 'test_per_scenario', 'test_per_session']) ||
    !isRecord(value.test_per_scenario) ||
    !isRecord(value.test_per_session)
  ) {
    throw new Error('Model evaluation does not match the evaluation schema')
  }
  return {
    validation: parseRegressionMetrics(value.validation),
    test: parseRegressionMetrics(value.test),
    test_per_scenario: Object.fromEntries(
      Object.entries(value.test_per_scenario).map(([name, metrics]) => [
        name,
        parseRegressionMetrics(metrics),
      ]),
    ),
    test_per_session: Object.fromEntries(
      Object.entries(value.test_per_session).map(([name, metrics]) => [
        name,
        parseRegressionMetrics(metrics),
      ]),
    ),
  }
}

function parseEvaluation(value: unknown): EvaluationResponse {
  const modelVersion = isRecord(value)
    ? requireString(value.model_version, 'model_version')
    : ''
  if (
    !isRecord(value) ||
    !/^v\d+\.\d+\.\d+$/.test(modelVersion) ||
    typeof value.preprocessing_version !== 'string' ||
    !Array.isArray(value.held_out_test_session_ids) ||
    !value.held_out_test_session_ids.every((id) => typeof id === 'string') ||
    !Array.isArray(value.validation_session_ids) ||
    !value.validation_session_ids.every((id) => typeof id === 'string') ||
    !Array.isArray(value.train_session_ids) ||
    !value.train_session_ids.every((id) => typeof id === 'string') ||
    typeof value.synthetic_data_disclaimer !== 'string' ||
    !isRecord(value.models)
  ) {
    throw new Error('Evaluation response does not match the evaluation schema')
  }
  const models = Object.fromEntries(
    Object.entries(value.models).map(([name, model]) => [name, parseModelEvaluation(model)]),
  )
  return {
    ...value,
    model_version: modelVersion,
    preprocessing_version: value.preprocessing_version,
    held_out_test_session_ids: value.held_out_test_session_ids,
    validation_session_ids: value.validation_session_ids,
    train_session_ids: value.train_session_ids,
    synthetic_data_disclaimer: value.synthetic_data_disclaimer,
    synthetic_data_indicator: requireIndicator(
      value.synthetic_data_indicator,
      'synthetic_data_indicator',
    ),
    models,
  }
}

function parseErrorPayload(value: unknown, status: number): ApiError {
  if (
    isRecord(value) &&
    isRecord(value.error) &&
    typeof value.error.code === 'string' &&
    typeof value.error.message === 'string' &&
    typeof value.error.request_id === 'string'
  ) {
    return new ApiError(
      value.error.code,
      value.error.message,
      value.error.request_id,
      status,
    )
  }
  return new ApiError(
    status === 404 ? 'NOT_FOUND' : `HTTP_${status}`,
    `The API request failed with status ${status}.`,
    null,
    status,
  )
}

async function getJson<T>(
  path: string,
  parse: (value: unknown) => T,
  filters?: HistoryFilters | { deviceId: string },
): Promise<T> {
  const query = new URLSearchParams()
  if (filters) {
    query.set('device_id', filters.deviceId)
    if ('start' in filters && filters.start) query.set('start', filters.start)
    if ('end' in filters && filters.end) query.set('end', filters.end)
    if ('limit' in filters) query.set('limit', String(filters.limit))
  }
  const suffix = query.size > 0 ? `?${query.toString()}` : ''
  const controller = new AbortController()
  let timedOut = false
  const timeoutId = setTimeout(() => {
    timedOut = true
    controller.abort()
  }, API_TIMEOUT_MS)

  try {
    let response: Response
    try {
      response = await fetch(`${getApiBaseUrl()}/${path}${suffix}`, {
        headers: { Accept: 'application/json' },
        signal: controller.signal,
      })
    } catch {
      if (timedOut) {
        throw new ApiError('TIMEOUT', 'The API request timed out after 10 seconds.')
      }
      throw new ApiError(
        'NETWORK_ERROR',
        'Unable to reach the backend. Check that the API is running and try again.',
      )
    }

    let payload: unknown
    try {
      payload = await response.json()
    } catch {
      if (timedOut) {
        throw new ApiError('TIMEOUT', 'The API request timed out after 10 seconds.')
      }
      payload = null
    }
    if (timedOut) {
      throw new ApiError('TIMEOUT', 'The API request timed out after 10 seconds.')
    }
    if (!response.ok) {
      throw parseErrorPayload(payload, response.status)
    }
    if (payload === null) {
      throw new ApiError('INVALID_RESPONSE', 'The backend returned an unreadable response.')
    }
    try {
      return parse(payload)
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Unexpected response shape'
      throw new ApiError('INVALID_RESPONSE', `The backend returned invalid data: ${message}`)
    }
  } finally {
    clearTimeout(timeoutId)
  }
}

async function nullableOnNotFound<T>(request: Promise<T>): Promise<T | null> {
  try {
    return await request
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      return null
    }
    throw error
  }
}

export const api = {
  getHealth: () => getJson('health', parseHealth),
  getLatestReading: (deviceId = 'SIM-DEVICE-001') =>
    nullableOnNotFound(getJson('readings/latest', parseLatestReading, { deviceId })),
  getReadingHistory: (filters: HistoryFilters) =>
    getJson('readings/history', parseHistory(parseReading), filters),
  getLatestPrediction: (deviceId = 'SIM-DEVICE-001') =>
    nullableOnNotFound(getJson('predictions/latest', parsePrediction, { deviceId })),
  getPredictionHistory: (filters: HistoryFilters) =>
    getJson('predictions/history', parseHistory(parsePrediction), filters),
  getEvaluation: () => getJson('evaluation', parseEvaluation),
}

function parseHistory<T>(parseItem: (value: unknown) => T) {
  return (value: unknown): T[] => {
    if (!Array.isArray(value)) {
      throw new Error('History response must be an array')
    }
    return value.map(parseItem)
  }
}
