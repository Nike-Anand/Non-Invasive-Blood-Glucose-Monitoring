import { Activity, CheckCircle2, Clock3, Gauge, LoaderCircle, Radio, RefreshCw, Thermometer } from 'lucide-react'

import type { DashboardData } from '../hooks/useDashboardData'
import { formatNumber } from '../utils/format'
import { ReadingQualityChart, PredictionTrendChart } from '../components/Charts'
import {
  DataLegend,
  InlineError,
  MetricCard,
  PageHeader,
  Panel,
  ResourceState,
  StatusBadge,
  SyntheticTag,
  Timestamp,
} from '../components/Shared'

export function OverviewPage({
  data,
  onRefresh,
}: {
  data: DashboardData
  onRefresh: () => void
}) {
  const latestReading = data.latestReading.data
  const reading = latestReading?.reading
  const standalonePrediction = data.latestPrediction.data
  const standaloneDeviceId =
    standalonePrediction &&
    'device_id' in standalonePrediction &&
    typeof standalonePrediction.device_id === 'string'
      ? standalonePrediction.device_id
      : null
  const canUseStandalonePrediction =
    standalonePrediction !== null &&
    standaloneDeviceId !== null &&
    standaloneDeviceId === latestReading?.device_id
  const prediction =
    latestReading?.prediction ??
    (canUseStandalonePrediction ? standalonePrediction : null)
  const predictionLoading =
    prediction === null &&
    (data.latestReading.loading || data.latestPrediction.loading)
  const predictionError =
    prediction === null
      ? data.latestPrediction.error ?? data.latestReading.error
      : null
  const unmatchedStandalonePrediction =
    prediction === null && standalonePrediction !== null && !canUseStandalonePrediction
  const predictionUnavailable =
    prediction === null &&
    !predictionLoading &&
    predictionError === null &&
    !unmatchedStandalonePrediction
  const predictionUnavailableMessage = standalonePrediction
    ? standaloneDeviceId !== null && latestReading !== null
      ? 'This estimate belongs to a different device and was omitted.'
      : 'The prediction device cannot be matched to the latest reading, so the estimate was omitted.'
    : 'No prediction is available for the latest reading.'
  const predictionSummaryValue = prediction
    ? prediction.estimated_glucose_mg_dl === null
      ? 'No estimate'
      : `${formatNumber(prediction.estimated_glucose_mg_dl, 1)} mg/dL`
    : predictionLoading
      ? 'Loading…'
      : unmatchedStandalonePrediction
        ? 'Unverified'
        : 'Unavailable'
  const predictionSummaryDetail = prediction
    ? prediction.prediction_status === 'error'
      ? 'Inference failed · no numeric estimate was stored'
      : 'Model output · synthetic estimate'
    : predictionLoading
      ? 'Loading latest prediction…'
      : unmatchedStandalonePrediction
        ? 'Estimate omitted until its device can be matched'
        : predictionError
          ? 'Prediction unavailable due to an API error'
          : 'No prediction available'
  const predictionStatusValue = prediction
    ? prediction.prediction_status.replace('_', ' ')
    : predictionLoading
      ? 'Loading…'
      : unmatchedStandalonePrediction
        ? 'Unverified'
        : 'Unavailable'
  const predictionStatusDetail = prediction
    ? `Input quality ${prediction.input_quality}%`
    : predictionSummaryDetail
  const refreshAction = (
    <button className="button" type="button" onClick={onRefresh} disabled={data.refreshing}>
      <RefreshCw size={14} className={data.refreshing ? 'spin' : ''} />
      {data.refreshing ? 'Refreshing' : 'Refresh'}
    </button>
  )

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="Sensor telemetry"
        title="Monitoring overview"
        description="A snapshot of the latest simulated sensor input and model-generated estimates from the configured backend."
        actions={refreshAction}
      />

      <div className="legend-strip" role="group" aria-label="Data categories">
        <DataLegend label="Simulated sensor input" />
        <DataLegend label="Model-estimated glucose" />
        <span className="reference-note">Synthetic reference labels are not returned by the current dashboard endpoints.</span>
      </div>

      <div className="metric-grid">
        <MetricCard
          label="Latest estimate"
          value={predictionSummaryValue}
          detail={predictionSummaryDetail}
          icon={<Activity size={17} />}
          tone="blue"
        />
        <MetricCard
          label="Prediction status"
          value={predictionStatusValue}
          detail={predictionStatusDetail}
          icon={<CheckCircle2 size={17} />}
          tone={prediction?.prediction_status === 'ok' ? 'green' : 'amber'}
        />
        <MetricCard
          label="Sensor signal quality"
          value={reading ? `${reading.signal_quality}%` : 'Unavailable'}
          detail="Simulated sensor quality indicator"
          icon={<Gauge size={17} />}
          tone="green"
        />
        <MetricCard
          label="Sensor temperature"
          value={reading ? `${formatNumber(reading.temperature_c, 1)} °C` : 'Unavailable'}
          detail="Available sensor input"
          icon={<Thermometer size={17} />}
          tone="amber"
        />
      </div>

      <Panel title="Service health" subtitle="Connection flags reported by the configured backend">
        <ResourceState
          resource={data.health}
          emptyTitle="Health status unavailable"
          emptyDescription="The backend health endpoint did not return status data."
          retry={onRefresh}
        >
          {(health) => (
            <div className="service-health-grid">
              <div><span className="health-mark healthy" /><span>Backend API</span><strong>{health.status === 'ok' ? 'Available' : health.status}</strong></div>
              <div><span className={`health-mark ${health.aws_connected ? 'healthy' : 'inactive'}`} /><span>AWS connection</span><strong>{health.aws_connected ? 'Connected' : 'Not connected'}</strong></div>
              <div><span className={`health-mark ${health.ml_inference_connected ? 'healthy' : 'inactive'}`} /><span>ML inference service</span><strong>{health.ml_inference_connected ? 'Connected' : 'Not connected'}</strong></div>
            </div>
          )}
        </ResourceState>
      </Panel>

      <div className="overview-detail-grid">
        <Panel
          title="Latest sensor reading"
          subtitle="Simulated sensor inputs · not a glucose measurement"
          action={<SyntheticTag>SIMULATED INPUT</SyntheticTag>}
          className="latest-panel"
        >
          <ResourceState
            resource={data.latestReading}
            emptyTitle="No reading available"
            emptyDescription="A reading will appear when the API returns one."
            retry={onRefresh}
          >
            {(latest) => (
              <>
                <div className="latest-reading-head">
                  <div className="sensor-symbol"><Radio size={20} /></div>
                  <div className="latest-reading-id">
                    <strong>{latest.device_id}</strong>
                    <span>{latest.reading_id}</span>
                  </div>
                  <div className="latest-time"><Clock3 size={13} /><Timestamp value={latest.timestamp} /> UTC</div>
                </div>
                <div className="sensor-values">
                  <div><span>NIR intensity</span><strong>{formatNumber(latest.reading.nir_intensity, 3)}</strong></div>
                  <div><span>PPG red</span><strong>{formatNumber(latest.reading.ppg_red, 3)}</strong></div>
                  <div><span>PPG infrared</span><strong>{formatNumber(latest.reading.ppg_ir, 3)}</strong></div>
                  <div><span>Contact pressure</span><strong>{formatNumber(latest.reading.contact_pressure, 3)}</strong></div>
                  <div><span>Motion (x / y / z)</span><strong>{formatNumber(latest.reading.motion_x, 2)} / {formatNumber(latest.reading.motion_y, 2)} / {formatNumber(latest.reading.motion_z, 2)}</strong></div>
                  <div><span>Signal quality</span><strong>{latest.reading.signal_quality}%</strong></div>
                </div>
              </>
            )}
          </ResourceState>
        </Panel>

        <Panel
          title="Latest model estimate"
          subtitle="Synthetic prediction · not an actual glucose reading"
          action={<SyntheticTag>MODEL OUTPUT</SyntheticTag>}
          className="latest-panel prediction-summary"
        >
          {prediction ? (
            <>
              <div className="prediction-value-block">
                <strong>
                  {prediction.estimated_glucose_mg_dl === null
                    ? 'Unavailable'
                    : formatNumber(prediction.estimated_glucose_mg_dl, 1)}
                </strong>
                <span>
                  {prediction.estimated_glucose_mg_dl === null
                    ? 'No estimate was produced'
                    : 'mg/dL estimated glucose'}
                </span>
              </div>
              <div className="prediction-summary-row">
                <span>Status</span><StatusBadge status={prediction.prediction_status} />
              </div>
              <div className="prediction-summary-row">
                <span>Prediction timestamp</span><strong><Timestamp value={prediction.timestamp} /> UTC</strong>
              </div>
              <div className="prediction-summary-row">
                <span>Model version</span><strong>{prediction.model_version}</strong>
              </div>
              <div className="prediction-summary-row">
                <span>Input quality</span><strong>{prediction.input_quality}%</strong>
              </div>
              <p className="small-note">Estimated value from synthetic sensor data. This prototype is not a medical device.</p>
            </>
          ) : predictionLoading ? (
            <div className="compact-empty" role="status">
              <LoaderCircle className="spin" size={19} aria-hidden="true" />
              <strong>Loading latest prediction</strong>
            </div>
          ) : predictionError ? (
            <InlineError error={predictionError} />
          ) : unmatchedStandalonePrediction ? (
            <div className="compact-empty" role="status">
              <Activity size={19} aria-hidden="true" />
              <strong>Prediction omitted</strong>
              <span>{predictionUnavailableMessage}</span>
            </div>
          ) : (
            predictionUnavailable && (
              <div className="compact-empty"><Activity size={19} /><strong>No prediction available</strong><span>The backend has not returned a prediction for the latest reading.</span></div>
            )
          )}
        </Panel>
      </div>

      <div className="chart-grid">
        <Panel title="Sensor quality trend" subtitle="Signal quality (%) · simulated sensor inputs">
          <ResourceState
            resource={data.readings}
            emptyTitle="No reading history"
            emptyDescription="No readings are available for the current history query."
            retry={onRefresh}
          >
            {(readings) => <ReadingQualityChart readings={readings} />}
          </ResourceState>
        </Panel>
        <Panel title="Estimated glucose trend" subtitle="Model output (mg/dL) · synthetic estimates">
          <ResourceState
            resource={data.predictions}
            emptyTitle="No prediction history"
            emptyDescription="No predictions are available for the current history query."
            retry={onRefresh}
          >
            {(predictions) => <PredictionTrendChart predictions={predictions} />}
          </ResourceState>
        </Panel>
      </div>

      <div className="overview-detail-grid recent-grid">
        <Panel
          title="Recent readings"
          subtitle={
            data.readings.data === null
              ? data.readings.loading
                ? 'Loading reading history…'
                : data.readings.error
                  ? 'Reading history unavailable'
                  : 'No reading history returned'
              : `${data.readings.data.length} records in the current history result`
          }
        >
          <ResourceState
            resource={data.readings}
            emptyTitle="No reading history"
            emptyDescription="No readings are available for the current history query."
            retry={onRefresh}
          >
            {(readings) => readings.length > 0 ? (
              <div className="recent-list">
                {readings.slice(0, 5).map((item) => (
                  <div className="recent-row" key={item.reading_id}>
                    <span className="recent-icon sensor"><Radio size={15} /></span>
                    <span className="recent-main"><strong>{item.device_id}</strong><small><Timestamp value={item.timestamp} /> UTC</small></span>
                    <span className="recent-side"><strong>{item.signal_quality}%</strong><small>signal</small></span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="compact-empty"><Radio size={18} /><span>No readings returned for the current history query.</span></div>
            )}
          </ResourceState>
        </Panel>
        <Panel
          title="Recent predictions"
          subtitle={
            data.predictions.data === null
              ? data.predictions.loading
                ? 'Loading prediction history…'
                : data.predictions.error
                  ? 'Prediction history unavailable'
                  : 'No prediction history returned'
              : `${data.predictions.data.length} model estimates in the current history result`
          }
        >
          <ResourceState
            resource={data.predictions}
            emptyTitle="No prediction history"
            emptyDescription="No predictions are available for the current history query."
            retry={onRefresh}
          >
            {(predictions) => predictions.length > 0 ? (
              <div className="recent-list">
                {predictions.slice(0, 5).map((item) => (
                  <div className="recent-row" key={item.prediction_id}>
                    <span className="recent-icon estimate"><Activity size={15} /></span>
                    <span className="recent-main"><strong>{item.estimated_glucose_mg_dl === null ? 'No estimate' : `${formatNumber(item.estimated_glucose_mg_dl, 1)} mg/dL est.`}</strong><small><Timestamp value={item.timestamp} /> UTC</small></span>
                    <StatusBadge status={item.prediction_status} />
                  </div>
                ))}
              </div>
            ) : (
              <div className="compact-empty"><Activity size={18} /><span>No predictions returned for the current history query.</span></div>
            )}
          </ResourceState>
        </Panel>
      </div>
    </div>
  )
}
