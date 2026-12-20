export interface Reading {
  reading_id: string
  device_id: string
  timestamp: string
  nir_intensity: number
  ppg_red: number
  ppg_ir: number
  temperature_c: number
  motion_x: number
  motion_y: number
  motion_z: number
  contact_pressure: number
  signal_quality: number
}

export type PredictionStatus = 'ok' | 'low_quality' | 'error'

export interface Prediction {
  prediction_id: string
  timestamp: string
  window_id: string
  reading_ids: string[]
  estimated_glucose_mg_dl: number | null
  model_version: string
  input_quality: number
  prediction_status: PredictionStatus
  synthetic_data_indicator: 'SIMULATED_ESTIMATE'
}

export interface LatestReading {
  device_id: string
  reading_id: string
  timestamp: string
  reading: Reading
  prediction: Prediction | null
  synthetic_data_indicator: 'SIMULATED_ESTIMATE'
}

export interface HealthResponse {
  status: 'ok' | 'degraded'
  aws_connected: boolean
  ml_inference_connected: boolean
  synthetic_data_indicator: 'SIMULATED_ESTIMATE'
}

export interface RegressionMetrics {
  mae: number
  rmse: number
  mape: number
  r2: number
  sample_count: number
}

export interface ModelEvaluation {
  validation: RegressionMetrics
  test: RegressionMetrics
  test_per_scenario: Record<string, RegressionMetrics>
  test_per_session: Record<string, RegressionMetrics>
}

export interface EvaluationResponse {
  model_version: string
  preprocessing_version: string
  held_out_test_session_ids: string[]
  validation_session_ids: string[]
  train_session_ids: string[]
  synthetic_data_disclaimer: string
  synthetic_data_indicator: 'SIMULATED_ESTIMATE'
  models: Record<string, ModelEvaluation>
  [metadata: string]: unknown
}

export interface HistoryFilters {
  deviceId: string
  start?: string
  end?: string
  limit: number
}

export interface ApiErrorBody {
  code: string
  message: string
  request_id: string
}
