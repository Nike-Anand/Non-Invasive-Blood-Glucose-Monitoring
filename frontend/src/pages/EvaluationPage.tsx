import { useState } from 'react'
import { BarChart3, Database, Info, ShieldAlert } from 'lucide-react'

import type { Resource } from '../hooks/useDashboardData'
import type { EvaluationResponse } from '../types/api'
import { formatMetricName, formatNumber } from '../utils/format'
import { SessionMaeChart } from '../components/Charts'
import { MetricCard, PageHeader, Panel, ResourceState, SyntheticTag } from '../components/Shared'

const REQUIRED_EVALUATION_FIELDS = new Set([
  'model_version',
  'preprocessing_version',
  'held_out_test_session_ids',
  'validation_session_ids',
  'train_session_ids',
  'synthetic_data_disclaimer',
  'synthetic_data_indicator',
  'models',
])

function metricCards(metrics: {
  mae: number
  rmse: number
  mape: number
  r2: number
  sample_count: number
}) {
  return [
    { name: 'MAE', value: `${formatNumber(metrics.mae, 3)} mg/dL`, description: 'Mean absolute error' },
    { name: 'RMSE', value: `${formatNumber(metrics.rmse, 3)} mg/dL`, description: 'Root mean squared error' },
    { name: 'MAPE', value: `${formatNumber(metrics.mape, 3)}%`, description: 'Mean absolute percentage error' },
    { name: 'R²', value: formatNumber(metrics.r2, 4), description: 'Coefficient of determination' },
    { name: 'Samples', value: formatNumber(metrics.sample_count, 0), description: 'Evaluation samples' },
  ]
}

function sessionList(title: string, ids: string[]) {
  return (
    <div className="split-column">
      <div className="split-title"><span>{title}</span><strong>{ids.length}</strong></div>
      {ids.length > 0 ? (
        <div className="session-id-list">{ids.map((id) => <code key={id}>{id}</code>)}</div>
      ) : (
        <p className="empty-caption">No session IDs supplied.</p>
      )}
    </div>
  )
}

function EvaluationContent({ evaluation }: { evaluation: EvaluationResponse }) {
  const modelNames = Object.keys(evaluation.models)
  const [selected, setSelected] = useState(modelNames[0] ?? '')
  const modelName = modelNames.includes(selected) ? selected : modelNames[0]
  const model = modelName ? evaluation.models[modelName] : null
  const metadata = Object.fromEntries(
    Object.entries(evaluation).filter(([key]) => !REQUIRED_EVALUATION_FIELDS.has(key)),
  )

  return (
    <>
      <div className="evaluation-meta-strip">
        <div><span>Model version</span><strong>{evaluation.model_version}</strong></div>
        <div><span>Preprocessing</span><strong>{evaluation.preprocessing_version}</strong></div>
        <div><span>Models reported</span><strong>{modelNames.length}</strong></div>
        <SyntheticTag>ARTIFACT-DERIVED METRICS</SyntheticTag>
      </div>

      <div className="evaluation-caution"><ShieldAlert size={17} /><span><strong>Research metrics, not clinical validation.</strong> Results are computed on synthetic data and do not establish clinical accuracy or medical reliability.</span></div>

      {model && (
        <>
          <Panel
            title="Test-set regression metrics"
            subtitle={`Evaluation results for ${modelName} · from the backend evaluation artifact`}
            action={modelNames.length > 1 ? (
              <label className="model-select-label">Model
                <select value={modelName} onChange={(event) => setSelected(event.target.value)} aria-label="Select model">
                  {modelNames.map((name) => <option key={name} value={name}>{formatMetricName(name)}</option>)}
                </select>
              </label>
            ) : <SyntheticTag>{formatMetricName(modelName)}</SyntheticTag>}
          >
            <div className="evaluation-metric-grid">
              {metricCards(model.test).map((metric) => (
                <MetricCard key={metric.name} label={metric.name} value={metric.value} detail={metric.description} icon={<BarChart3 size={16} />} tone="green" />
              ))}
            </div>
            <div className="metrics-compare">
              <span>Validation MAE: <strong>{formatNumber(model.validation.mae, 3)} mg/dL</strong></span>
              <span>Validation RMSE: <strong>{formatNumber(model.validation.rmse, 3)} mg/dL</strong></span>
              <span>Validation samples: <strong>{formatNumber(model.validation.sample_count, 0)}</strong></span>
            </div>
          </Panel>

          <div className="evaluation-chart-grid">
            <Panel title="Held-out test sessions" subtitle="Mean absolute error by test session · mg/dL">
              <SessionMaeChart sessions={model.test_per_session} />
            </Panel>
            <Panel title="Test metrics by scenario" subtitle="Artifact-derived regression metrics grouped by scenario">
              {Object.keys(model.test_per_scenario).length > 0 ? (
                <div className="scenario-list">
                  {Object.entries(model.test_per_scenario).map(([scenario, metrics]) => (
                    <div className="scenario-row" key={scenario}>
                      <div><strong>{formatMetricName(scenario)}</strong><small>{metrics.sample_count} samples</small></div>
                      <span>MAE <strong>{formatNumber(metrics.mae, 2)}</strong></span>
                      <span>RMSE <strong>{formatNumber(metrics.rmse, 2)}</strong></span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="compact-empty"><Info size={18} /><span>No per-scenario metrics are available.</span></div>
              )}
            </Panel>
          </div>
        </>
      )}
      {!model && (
        <Panel title="No model metrics" subtitle="The evaluation response contains no model records.">
          <div className="compact-empty"><BarChart3 size={18} /><span>No model evaluation metrics were supplied by the backend.</span></div>
        </Panel>
      )}

      <Panel title="Dataset split" subtitle="Session IDs reported by the model evaluation artifact">
        <div className="split-grid">
          {sessionList('Training sessions', evaluation.train_session_ids)}
          {sessionList('Validation sessions', evaluation.validation_session_ids)}
          {sessionList('Held-out test sessions', evaluation.held_out_test_session_ids)}
        </div>
      </Panel>

      {Object.keys(metadata).length > 0 && (
        <details className="metadata-details">
          <summary><Database size={15} /> Additional artifact metadata</summary>
          <p>Unmodeled top-level fields are preserved from the evaluation artifact and shown without interpreting them as clinical results.</p>
          <pre>{JSON.stringify(metadata, null, 2)}</pre>
        </details>
      )}
      <p className="evaluation-disclaimer">{evaluation.synthetic_data_disclaimer}</p>
    </>
  )
}

export function EvaluationPage({ resource, onRetry }: { resource: Resource<EvaluationResponse>; onRetry: () => void }) {
  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="Artifact-based assessment"
        title="Model evaluation"
        description="Inspect regression metrics and session splits published by the local evaluation endpoint."
      />
      <ResourceState
        resource={resource}
        emptyTitle="Evaluation data unavailable"
        emptyDescription="The backend returned no evaluation artifact. Metrics are not fabricated or substituted."
        retry={onRetry}
      >
        {(evaluation) => <EvaluationContent evaluation={evaluation} />}
      </ResourceState>
    </div>
  )
}
