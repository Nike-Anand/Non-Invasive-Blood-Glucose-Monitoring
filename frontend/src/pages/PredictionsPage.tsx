import { useState } from 'react'
import { Activity, Clock3 } from 'lucide-react'

import type { Resource } from '../hooks/useDashboardData'
import type { HistoryFilters, Prediction } from '../types/api'
import { formatNumber } from '../utils/format'
import { PredictionTrendChart } from '../components/Charts'
import { FilterBar, PageHeader, Panel, ResourceState, StatusBadge, SyntheticTag, Timestamp } from '../components/Shared'

export function PredictionsPage({
  resource,
  latest,
  onLoad,
}: {
  resource: Resource<Prediction[]>
  latest: Resource<Prediction>
  onLoad: (filters: HistoryFilters) => Promise<void>
}) {
  const [filters, setFilters] = useState<HistoryFilters>({ deviceId: 'SIM-DEVICE-001', limit: 100 })
  const apply = async (next: HistoryFilters) => {
    setFilters(next)
    await onLoad(next)
  }

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="Model output"
        title="Glucose predictions"
        description="Review synthetic glucose estimates generated from rolling sensor windows. These are model outputs, not measurements."
      />
      <div className="prediction-disclaimer"><Activity size={16} /><span><strong>Estimated values only.</strong> Prediction results are synthetic and are not clinical measurements or treatment guidance.</span></div>
      <FilterBar onApply={apply} onRefresh={() => void onLoad(filters)} loading={resource.loading} />

      <Panel title="Latest prediction" subtitle="Most recent model estimate returned by the API" action={<SyntheticTag>MODEL-GENERATED ESTIMATE</SyntheticTag>}>
        <ResourceState resource={latest} emptyTitle="No prediction available" emptyDescription="The model has not returned a latest estimate." retry={() => void onLoad(filters)}>
          {(prediction) => (
            <div className="latest-prediction-layout">
              <div className="big-estimate">
                <span>Estimated glucose</span>
                <strong>
                  {prediction.estimated_glucose_mg_dl === null
                    ? 'Unavailable'
                    : <>{formatNumber(prediction.estimated_glucose_mg_dl, 1)} <small>mg/dL</small></>}
                </strong>
                <span className="big-estimate-note">
                  {prediction.estimated_glucose_mg_dl === null
                    ? 'Inference failed · no numeric estimate was stored'
                    : 'Synthetic model output · not an actual glucose reading'}
                </span>
              </div>
              <div className="prediction-facts">
                <div><span>Status</span><StatusBadge status={prediction.prediction_status} /></div>
                <div><span>Timestamp</span><strong><Timestamp value={prediction.timestamp} /> UTC</strong></div>
                <div><span>Model version</span><strong>{prediction.model_version}</strong></div>
                <div><span>Input quality</span><strong>{prediction.input_quality}%</strong></div>
                <div><span>Window ID</span><strong className="break-value">{prediction.window_id}</strong></div>
                <div><span>Input readings</span><strong>{prediction.reading_ids.length} sensor records</strong></div>
              </div>
            </div>
          )}
        </ResourceState>
      </Panel>

      <Panel title="Prediction trend" subtitle="Estimated glucose (mg/dL) · model-generated estimates only">
        <ResourceState resource={resource} emptyTitle="No prediction history" emptyDescription="Try a different device or time range to find predictions." retry={() => void onLoad(filters)}>
          {(predictions) => <PredictionTrendChart predictions={predictions} />}
        </ResourceState>
      </Panel>

      <Panel title="Prediction history" subtitle={`${resource.data?.length ?? 0} synthetic estimates returned · timestamp in UTC`}>
        <ResourceState resource={resource} emptyTitle="No prediction history" emptyDescription="No predictions match the selected filters." retry={() => void onLoad(filters)}>
          {(predictions) => predictions.length === 0 ? (
            <div className="compact-empty"><Clock3 size={18} /><span>No estimates match the current filters.</span></div>
          ) : (
            <div className="table-scroll">
              <table className="data-table predictions-table">
                <thead><tr><th>Timestamp (UTC)</th><th>Estimated glucose</th><th>Status</th><th>Input quality</th><th>Model</th><th>Window ID</th><th>Input readings</th></tr></thead>
                <tbody>
                  {predictions.map((prediction) => (
                    <tr key={prediction.prediction_id}>
                      <td><Timestamp value={prediction.timestamp} /></td>
                      <td>
                        <strong className="estimate-value">
                          {prediction.estimated_glucose_mg_dl === null
                            ? 'Unavailable'
                            : `${formatNumber(prediction.estimated_glucose_mg_dl, 1)} mg/dL`}
                        </strong>
                        <small className="cell-caption">
                          {prediction.estimated_glucose_mg_dl === null
                            ? 'No estimate'
                            : 'Estimated · synthetic'}
                        </small>
                      </td>
                      <td><StatusBadge status={prediction.prediction_status} /></td>
                      <td>{prediction.input_quality}%</td>
                      <td>{prediction.model_version}</td>
                      <td><span className="device-value">{prediction.window_id}</span></td>
                      <td>{prediction.reading_ids.length}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </ResourceState>
      </Panel>
    </div>
  )
}
