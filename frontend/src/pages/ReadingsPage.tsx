import { Radio } from 'lucide-react'

import type { Resource } from '../hooks/useDashboardData'
import type { HistoryFilters, Reading } from '../types/api'
import { formatNumber } from '../utils/format'
import { ReadingQualityChart } from '../components/Charts'
import { FilterBar, PageHeader, Panel, ResourceState, SyntheticTag, Timestamp } from '../components/Shared'

export function ReadingsPage({
  resource,
  filters,
  onLoad,
}: {
  resource: Resource<Reading[]>
  filters: HistoryFilters
  onLoad: (filters: HistoryFilters) => Promise<void>
}) {
  const displayedResource = resource.error ? { ...resource, data: null } : resource

  const apply = async (next: HistoryFilters) => {
    await onLoad(next)
  }

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="Sensor telemetry"
        title="Reading history"
        description="Explore the simulated optical, motion, temperature, pressure, and quality signals collected by a device."
      />
      <FilterBar initialFilters={filters} onApply={apply} onRefresh={() => void onLoad(filters)} loading={displayedResource.loading} />
      <Panel
        title="Sensor signal quality"
        subtitle="Quality indicator from simulated sensor readings; this is not a glucose value."
        action={<SyntheticTag>SIMULATED SENSOR DATA</SyntheticTag>}
      >
        <ResourceState resource={displayedResource} emptyTitle="No readings found" emptyDescription="Try a different device or widen the selected time range." retry={() => void onLoad(filters)}>
          {(readings) => <ReadingQualityChart readings={readings} />}
        </ResourceState>
      </Panel>
      <Panel
        title="Reading records"
        subtitle={displayedResource.data !== null ? `${displayedResource.data.length} readings returned · ordered by the backend` : undefined}
        action={displayedResource.data !== null ? <span className="record-count"><Radio size={13} /> {displayedResource.data.length} records</span> : undefined}
      >
        <ResourceState resource={displayedResource} emptyTitle="No readings found" emptyDescription="No sensor records match the current filters." retry={() => void onLoad(filters)}>
          {(readings) => readings.length === 0 ? (
            <div className="compact-empty"><Radio size={18} /><span>No records match the current filters.</span></div>
          ) : (
            <div className="table-scroll">
              <table className="data-table readings-table">
                <thead>
                  <tr>
                    <th>Timestamp (UTC)</th><th>Device</th><th>NIR</th><th>PPG red</th><th>PPG IR</th><th>Temperature</th><th>Motion x / y / z</th><th>Pressure</th><th>Signal quality</th>
                  </tr>
                </thead>
                <tbody>
                  {readings.map((reading) => (
                    <tr key={reading.reading_id}>
                      <td><Timestamp value={reading.timestamp} /></td>
                      <td><span className="device-value">{reading.device_id}</span></td>
                      <td>{formatNumber(reading.nir_intensity, 3)}</td>
                      <td>{formatNumber(reading.ppg_red, 3)}</td>
                      <td>{formatNumber(reading.ppg_ir, 3)}</td>
                      <td>{formatNumber(reading.temperature_c, 1)} °C</td>
                      <td>{formatNumber(reading.motion_x, 2)} / {formatNumber(reading.motion_y, 2)} / {formatNumber(reading.motion_z, 2)}</td>
                      <td>{formatNumber(reading.contact_pressure, 3)}</td>
                      <td><span className="quality-value">{reading.signal_quality}%</span></td>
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
