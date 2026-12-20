import { useState, type FormEvent, type ReactNode } from 'react'
import { AlertCircle, Check, Clock3, LoaderCircle, RefreshCw } from 'lucide-react'

import type { Resource } from '../hooks/useDashboardData'
import type { ApiError } from '../services/api'
import type { HistoryFilters, PredictionStatus } from '../types/api'
import { formatDateTime, localDateTimeToUtc } from '../utils/format'

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow: string
  title: string
  description: string
  actions?: ReactNode
}) {
  return (
    <div className="page-header">
      <div>
        <p className="eyebrow">{eyebrow}</p>
        <h1>{title}</h1>
        <p className="page-description">{description}</p>
      </div>
      {actions && <div className="header-actions">{actions}</div>}
    </div>
  )
}

export function Panel({
  title,
  subtitle,
  action,
  className = '',
  children,
}: {
  title: string
  subtitle?: string
  action?: ReactNode
  className?: string
  children: ReactNode
}) {
  return (
    <section className={`panel ${className}`}>
      <div className="panel-heading">
        <div>
          <h2>{title}</h2>
          {subtitle && <p>{subtitle}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  )
}

export function MetricCard({
  label,
  value,
  detail,
  icon,
  tone = 'green',
}: {
  label: string
  value: string
  detail: string
  icon: ReactNode
  tone?: 'green' | 'blue' | 'amber' | 'lavender'
}) {
  return (
    <article className={`metric-card tone-${tone}`}>
      <div className="metric-top">
        <span className="metric-label">{label}</span>
        <span className="metric-icon">{icon}</span>
      </div>
      <strong className="metric-value">{value}</strong>
      <span className="metric-detail">{detail}</span>
    </article>
  )
}

export function StatusBadge({ status }: { status: PredictionStatus }) {
  const labels: Record<PredictionStatus, string> = {
    ok: 'OK',
    low_quality: 'Low quality',
    error: 'Error',
  }
  return <span className={`status-badge status-${status}`}>{labels[status]}</span>
}

export function SyntheticTag({ children }: { children: ReactNode }) {
  return <span className="synthetic-tag">{children}</span>
}

export function ResourceState<T>({
  resource,
  emptyTitle,
  emptyDescription,
  retry,
  children,
}: {
  resource: Resource<T>
  emptyTitle: string
  emptyDescription: string
  retry?: () => void
  children: (data: T) => ReactNode
}) {
  if (resource.loading && resource.data === null) {
    return (
      <div className="state-box" role="status">
        <LoaderCircle className="spin" size={20} aria-hidden="true" />
        <strong>Loading data</strong>
        <span>Connecting to the configured backend…</span>
      </div>
    )
  }
  if (resource.error && resource.data === null) {
    return <ErrorState error={resource.error} retry={retry} />
  }
  if (resource.data === null) {
    return (
      <div className="state-box empty-state">
        <span className="state-symbol"><Clock3 size={19} aria-hidden="true" /></span>
        <strong>{emptyTitle}</strong>
        <span>{emptyDescription}</span>
      </div>
    )
  }
  return (
    <>
      {resource.error && <InlineError error={resource.error} />}
      {resource.loading && <div className="inline-loading" role="status"><LoaderCircle className="spin" size={14} /> Updating results…</div>}
      {children(resource.data)}
    </>
  )
}

export function ErrorState({ error, retry }: { error: ApiError; retry?: () => void }) {
  return (
    <div className="state-box error-state" role="alert">
      <span className="state-symbol"><AlertCircle size={19} aria-hidden="true" /></span>
      <strong>{error.message}</strong>
      <span>
        {error.code}{error.requestId ? ` · Request ${error.requestId}` : ''}
      </span>
      {retry && <button className="button compact" type="button" onClick={retry}><RefreshCw size={13} /> Retry</button>}
    </div>
  )
}

export function InlineError({ error }: { error: ApiError }) {
  return (
    <div className="inline-error" role="alert">
      <AlertCircle size={15} aria-hidden="true" />
      <span>{error.message}</span>
      {error.requestId && <small>Request {error.requestId}</small>}
    </div>
  )
}

export function FilterBar({
  initialFilters,
  onApply,
  onRefresh,
  loading,
}: {
  initialFilters?: HistoryFilters
  onApply: (filters: HistoryFilters) => Promise<void>
  onRefresh: () => void
  loading: boolean
}) {
  const [deviceId, setDeviceId] = useState(initialFilters?.deviceId ?? 'SIM-DEVICE-001')
  const [start, setStart] = useState(() => utcDateTimeToLocal(initialFilters?.start))
  const [end, setEnd] = useState(() => utcDateTimeToLocal(initialFilters?.end))
  const [limit, setLimit] = useState(String(initialFilters?.limit ?? 100))
  const [validationError, setValidationError] = useState<string | null>(null)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const normalizedDeviceId = deviceId.trim()
    const parsedLimit = Number(limit)
    if (!normalizedDeviceId) {
      setValidationError('Device ID is required.')
      return
    }
    if (!Number.isInteger(parsedLimit) || parsedLimit < 1 || parsedLimit > 1000) {
      setValidationError('Limit must be a whole number from 1 to 1000.')
      return
    }
    setDeviceId(normalizedDeviceId)
    try {
      const filters: HistoryFilters = { deviceId: normalizedDeviceId, limit: parsedLimit }
      const utcStart = localDateTimeToUtc(start)
      const utcEnd = localDateTimeToUtc(end)
      if (utcStart) filters.start = utcStart
      if (utcEnd) filters.end = utcEnd
      setValidationError(null)
      await onApply(filters)
    } catch (error) {
      setValidationError(error instanceof Error ? error.message : 'Enter valid date and time values.')
    }
  }

  return (
    <form className="filter-bar" onSubmit={(event) => void submit(event)}>
      <label className="filter-field device-field">
        <span>Device ID</span>
        <input value={deviceId} onChange={(event) => setDeviceId(event.target.value)} placeholder="SIM-DEVICE-001" />
      </label>
      <label className="filter-field">
        <span>From</span>
        <input type="datetime-local" step="any" value={start} onChange={(event) => setStart(event.target.value)} />
      </label>
      <label className="filter-field">
        <span>To</span>
        <input type="datetime-local" step="any" value={end} onChange={(event) => setEnd(event.target.value)} />
      </label>
      <label className="filter-field limit-field">
        <span>Limit</span>
        <input type="number" min="1" max="1000" step="1" value={limit} onChange={(event) => setLimit(event.target.value)} />
      </label>
      <div className="filter-actions">
        <button className="button primary compact" type="submit" disabled={loading}><Check size={14} /> Apply</button>
        <button className="button compact" type="button" onClick={onRefresh} disabled={loading} aria-label="Refresh history">
          <RefreshCw size={14} className={loading ? 'spin' : ''} />
        </button>
      </div>
      {validationError && <p className="filter-error" role="alert">{validationError}</p>}
    </form>
  )
}

function utcDateTimeToLocal(value: string | undefined): string {
  if (!value) return ''
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return ''
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, -1)
}

export function Timestamp({ value }: { value: string | null | undefined }) {
  return <time dateTime={value ?? undefined} title={value ?? undefined}>{formatDateTime(value)}</time>
}

export function DataLegend({ label }: { label: string }) {
  return <span className="data-legend"><i aria-hidden="true" />{label}</span>
}
