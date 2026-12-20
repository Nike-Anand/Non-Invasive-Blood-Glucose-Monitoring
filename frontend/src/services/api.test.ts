import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError, api } from './api'

function makeReading(timestamp: string) {
  return {
    reading_id: 'READING-SIM-DEVICE-001-000001',
    device_id: 'SIM-DEVICE-001',
    timestamp,
    nir_intensity: 0.4,
    ppg_red: 0.5,
    ppg_ir: 0.6,
    temperature_c: 33,
    motion_x: 0,
    motion_y: 0,
    motion_z: 1,
    contact_pressure: 0.3,
    signal_quality: 92,
  }
}

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('backend API client', () => {
  it('sends history filters using the contract query parameter names', async () => {
    const fetchMock = vi.fn().mockImplementation(
      () => new Response(JSON.stringify([]), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const filters = {
      deviceId: 'SIM-DEVICE-002',
      start: '2026-12-18T10:00:00.000Z',
      end: '2026-12-18T11:00:00.000Z',
      limit: 25,
    }
    await api.getReadingHistory(filters)
    await api.getPredictionHistory(filters)

    const requestUrl = new URL(String(fetchMock.mock.calls[0][0]))
    expect(requestUrl.pathname).toBe('/api/v1/readings/history')
    expect(requestUrl.searchParams.get('device_id')).toBe('SIM-DEVICE-002')
    expect(requestUrl.searchParams.get('start')).toBe('2026-12-18T10:00:00.000Z')
    expect(requestUrl.searchParams.get('end')).toBe('2026-12-18T11:00:00.000Z')
    expect(requestUrl.searchParams.get('limit')).toBe('25')
    const predictionRequestUrl = new URL(String(fetchMock.mock.calls[1][0]))
    expect(predictionRequestUrl.pathname).toBe('/api/v1/predictions/history')
    expect(predictionRequestUrl.search).toBe(requestUrl.search)
  })

  it('uses the health endpoint path and validates its response', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({
        status: 'ok',
        aws_connected: false,
        ml_inference_connected: false,
        synthetic_data_indicator: 'SIMULATED_ESTIMATE',
      }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    await expect(api.getHealth()).resolves.toMatchObject({ status: 'ok' })
    expect(new URL(String(fetchMock.mock.calls[0][0])).pathname).toBe('/api/v1/health')
  })

  it('accepts a degraded cloud health response without claiming worker connectivity', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response(JSON.stringify({
        status: 'degraded',
        aws_connected: true,
        ml_inference_connected: false,
        synthetic_data_indicator: 'SIMULATED_ESTIMATE',
      }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    ))

    await expect(api.getHealth()).resolves.toMatchObject({
      status: 'degraded',
      aws_connected: true,
      ml_inference_connected: false,
    })
  })

  it('keeps evaluation 404 responses as structured ApiErrors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response(JSON.stringify({
        error: {
          code: 'NOT_FOUND',
          message: 'Model evaluation artifacts are unavailable',
          request_id: 'evaluation-request-404',
        },
      }), {
        status: 404,
        headers: { 'Content-Type': 'application/json' },
      }),
    ))

    await expect(api.getEvaluation()).rejects.toMatchObject({
      name: 'ApiError',
      code: 'NOT_FOUND',
      message: 'Model evaluation artifacts are unavailable',
      requestId: 'evaluation-request-404',
      status: 404,
    })
  })

  it('includes the device filter for latest endpoints and treats documented 404s as unavailable', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({
        error: {
          code: 'NOT_FOUND',
          message: 'No predictions found for device SIM-DEVICE-002',
          request_id: 'request-123',
        },
      }), {
        status: 404,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    await expect(api.getLatestReading('SIM-DEVICE-002')).resolves.toBeNull()
    await expect(api.getLatestPrediction('SIM-DEVICE-002')).resolves.toBeNull()
    expect(new URL(String(fetchMock.mock.calls[0][0])).pathname).toBe('/api/v1/readings/latest')
    expect(new URL(String(fetchMock.mock.calls[0][0])).searchParams.get('device_id')).toBe('SIM-DEVICE-002')
    expect(new URL(String(fetchMock.mock.calls[1][0])).pathname).toBe('/api/v1/predictions/latest')
    expect(new URL(String(fetchMock.mock.calls[1][0])).searchParams.get('device_id')).toBe('SIM-DEVICE-002')
  })

  it('requires the complete latest-reading wrapper while accepting a null prediction', async () => {
    const reading = {
      reading_id: 'READING-SIM-DEVICE-001-000001',
      device_id: 'SIM-DEVICE-001',
      timestamp: '2026-12-18T10:00:00Z',
      nir_intensity: 0.4,
      ppg_red: 0.5,
      ppg_ir: 0.6,
      temperature_c: 33,
      motion_x: 0,
      motion_y: 0,
      motion_z: 1,
      contact_pressure: 0.3,
      signal_quality: 92,
    }
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({
        device_id: reading.device_id,
        reading_id: reading.reading_id,
        timestamp: reading.timestamp,
        reading,
        prediction: null,
        synthetic_data_indicator: 'SIMULATED_ESTIMATE',
      }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        device_id: reading.device_id,
        reading_id: reading.reading_id,
        timestamp: reading.timestamp,
        reading,
        synthetic_data_indicator: 'SIMULATED_ESTIMATE',
      }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetchMock)

    await expect(api.getLatestReading()).resolves.toMatchObject({ prediction: null })
    await expect(api.getLatestReading()).rejects.toMatchObject({
      code: 'INVALID_RESPONSE',
      status: null,
    })
  })

  it('preserves structured backend errors and request IDs', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response(JSON.stringify({
        error: {
          code: 'VALIDATION_ERROR',
          message: 'start must be earlier than or equal to end',
          request_id: 'request-456',
        },
      }), {
        status: 422,
        headers: { 'Content-Type': 'application/json' },
      }),
    ))

    const request = api.getReadingHistory({ deviceId: 'SIM-DEVICE-001', limit: 100 })
    await expect(request).rejects.toMatchObject({
      name: 'ApiError',
      code: 'VALIDATION_ERROR',
      message: 'start must be earlier than or equal to end',
      requestId: 'request-456',
      status: 422,
    })
  })

  it('converts an aborted fetch after ten seconds into a TIMEOUT ApiError', async () => {
    vi.useFakeTimers()
    const fetchMock = vi.fn(
      (_input: RequestInfo | URL, init?: RequestInit): Promise<Response> =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener(
            'abort',
            () => reject(new DOMException('Aborted', 'AbortError')),
            { once: true },
          )
        }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const request = api.getHealth()
    const assertion = expect(request).rejects.toMatchObject({
      name: 'ApiError',
      code: 'TIMEOUT',
      status: null,
    })

    await vi.advanceTimersByTimeAsync(10_000)
    await assertion
    expect(fetchMock.mock.calls[0][1]?.signal?.aborted).toBe(true)
  })

  it('times out if response body parsing stalls after headers arrive', async () => {
    vi.useFakeTimers()
    let jsonStarted = false
    let requestSignal: AbortSignal | null | undefined
    const fetchMock = vi.fn((_input: RequestInfo | URL, init?: RequestInit) => {
      requestSignal = init?.signal
      const response = new Response('{}')
      vi.spyOn(response, 'json').mockImplementation(
        () =>
          new Promise((_resolve, reject) => {
            jsonStarted = true
            requestSignal?.addEventListener(
              'abort',
              () => reject(new DOMException('Aborted', 'AbortError')),
              { once: true },
            )
          }),
      )
      return Promise.resolve(response)
    })
    vi.stubGlobal('fetch', fetchMock)
    const request = api.getHealth()
    const assertion = expect(request).rejects.toMatchObject({
      name: 'ApiError',
      code: 'TIMEOUT',
      status: null,
    })

    await Promise.resolve()
    expect(jsonStarted).toBe(true)
    await vi.advanceTimersByTimeAsync(10_000)
    await assertion
    expect(requestSignal?.aborted).toBe(true)
  })

  it('preserves NETWORK_ERROR for failures unrelated to the timeout', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Network unavailable')))
    const request = api.getHealth()

    await expect(request).rejects.toBeInstanceOf(ApiError)
    await expect(request).rejects.toMatchObject({ code: 'NETWORK_ERROR', status: null })
  })

  it.each([
    ['invalid leap day', '2026-02-29T10:00:00Z'],
    ['invalid month', '2026-13-01T10:00:00Z'],
    ['invalid hour', '2026-12-18T24:00:00Z'],
    ['invalid minute', '2026-12-18T10:60:00Z'],
    ['invalid second', '2026-12-18T10:00:60Z'],
  ])('rejects an %s timestamp in a successful response', async (_label, timestamp) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response(JSON.stringify([makeReading(timestamp)]), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    ))

    await expect(api.getReadingHistory({ deviceId: 'SIM-DEVICE-001', limit: 1 }))
      .rejects.toMatchObject({ code: 'INVALID_RESPONSE', status: null })
  })

  it('accepts leap days and preserves UTC fractional-second precision', async () => {
    const timestamp = '2024-02-29T23:59:59.123456789Z'
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response(JSON.stringify([makeReading(timestamp)]), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    ))

    await expect(api.getReadingHistory({ deviceId: 'SIM-DEVICE-001', limit: 1 }))
      .resolves.toMatchObject([{ timestamp }])
  })

  it('rejects malformed successful responses instead of returning them to the UI', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify([{
        prediction_id: 'PREDICTION-001',
        timestamp: '2026-12-18T10:00:00Z',
        window_id: 'WINDOW-001',
        reading_ids: ['READING-001'],
        estimated_glucose_mg_dl: 110,
        model_version: 'v1.0.0',
        input_quality: 90,
        prediction_status: 'ok',
        synthetic_data_indicator: 'SIMULATED_ESTIMATE',
      }]), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    await expect(api.getPredictionHistory({ deviceId: 'SIM-DEVICE-001', limit: 10 }))
      .rejects.toMatchObject({ code: 'INVALID_RESPONSE', status: null })
  })

  it('accepts error predictions only with a null estimate', async () => {
    const prediction = {
      prediction_id: 'pred-v0.1.0-WINDOW-001',
      timestamp: '2026-12-18T10:04:55.000000Z',
      window_id: 'WINDOW-001',
      reading_ids: Array.from(
        { length: 60 },
        (_, index) => `READING-SIM-DEVICE-001-${String(index + 1).padStart(6, '0')}`,
      ),
      estimated_glucose_mg_dl: null,
      model_version: 'v0.1.0',
      input_quality: 92,
      prediction_status: 'error',
      synthetic_data_indicator: 'SIMULATED_ESTIMATE',
    }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response(JSON.stringify(prediction), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    ))

    await expect(api.getLatestPrediction()).resolves.toMatchObject({
      prediction_status: 'error',
      estimated_glucose_mg_dl: null,
    })
  })

  it('rejects error predictions that contain a fabricated numeric estimate', async () => {
    const prediction = {
      prediction_id: 'pred-v0.1.0-WINDOW-001',
      timestamp: '2026-12-18T10:04:55.000000Z',
      window_id: 'WINDOW-001',
      reading_ids: Array.from(
        { length: 60 },
        (_, index) => `READING-SIM-DEVICE-001-${String(index + 1).padStart(6, '0')}`,
      ),
      estimated_glucose_mg_dl: 110,
      model_version: 'v0.1.0',
      input_quality: 92,
      prediction_status: 'error',
      synthetic_data_indicator: 'SIMULATED_ESTIMATE',
    }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response(JSON.stringify(prediction), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    ))

    await expect(api.getLatestPrediction()).rejects.toMatchObject({
      code: 'INVALID_RESPONSE',
      status: null,
    })
  })

  it('accepts schema-compliant evaluation metrics and preserves artifact metadata', async () => {
    const metrics = { mae: 3.2, rmse: 4.1, mape: 4.5, r2: 0.91, sample_count: 12 }
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({
        model_version: 'v1.0.0',
        preprocessing_version: 'preprocess-1',
        held_out_test_session_ids: ['SESSION-TEST'],
        validation_session_ids: ['SESSION-VALIDATION'],
        train_session_ids: ['SESSION-TRAIN'],
        synthetic_data_disclaimer: 'Synthetic data only.',
        synthetic_data_indicator: 'SIMULATED_ESTIMATE',
        models: {
          baseline: {
            validation: metrics,
            test: metrics,
            test_per_scenario: {},
            test_per_session: {},
          },
        },
        training_config: { seed: 42 },
      }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    await expect(api.getEvaluation()).resolves.toMatchObject({
      models: { baseline: { test: metrics } },
      training_config: { seed: 42 },
    })
    expect(new URL(String(fetchMock.mock.calls[0][0])).pathname).toBe('/api/v1/evaluation')
  })
})
