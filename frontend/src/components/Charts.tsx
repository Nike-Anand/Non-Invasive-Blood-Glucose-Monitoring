import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  Bar,
  BarChart,
} from 'recharts'

import type { Prediction, Reading, RegressionMetrics } from '../types/api'

function timeLabel(value: string): string {
  const date = new Date(value)
  return Number.isFinite(date.getTime())
    ? new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', timeZone: 'UTC' }).format(date)
    : value
}

function ChartEmpty({ text }: { text: string }) {
  return <div className="chart-empty">{text}</div>
}

function ChartLegend({ label, tone }: { label: string; tone: 'quality' | 'estimate' | 'metric' }) {
  return (
    <div className="chart-legend">
      <span className={`chart-legend-key ${tone}`} aria-hidden="true" />
      {label}
    </div>
  )
}

export function ReadingQualityChart({ readings }: { readings: Reading[] }) {
  const data = [...readings]
    .sort((left, right) => Date.parse(left.timestamp) - Date.parse(right.timestamp))
    .map((reading) => ({
      timestamp: reading.timestamp,
      quality: reading.signal_quality,
    }))
  if (data.length === 0) return <ChartEmpty text="No sensor quality data for this range." />

  return (
    <>
      <div className="chart-container" role="img" aria-label="Sensor signal quality over time">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: -20 }}>
            <CartesianGrid stroke="#edf1ed" strokeDasharray="3 4" vertical={false} />
            <XAxis dataKey="timestamp" tickFormatter={timeLabel} tickLine={false} axisLine={false} minTickGap={28} tick={{ fill: '#8b9890', fontSize: 10 }} />
            <YAxis domain={[0, 100]} tickLine={false} axisLine={false} tick={{ fill: '#8b9890', fontSize: 10 }} />
            <Tooltip
              labelFormatter={(value) => `${timeLabel(String(value))} UTC`}
              formatter={(value) => [`${value}%`, 'Signal quality']}
              contentStyle={{ border: '1px solid #e5ebe5', borderRadius: 8, fontSize: 11 }}
            />
            <Line type="monotone" dataKey="quality" stroke="#71924c" strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <ChartLegend label="Signal quality (%)" tone="quality" />
    </>
  )
}

export function PredictionTrendChart({ predictions }: { predictions: Prediction[] }) {
  const data = [...predictions]
    .filter((prediction) => prediction.estimated_glucose_mg_dl !== null)
    .sort((left, right) => Date.parse(left.timestamp) - Date.parse(right.timestamp))
    .map((prediction) => ({
      timestamp: prediction.timestamp,
      glucose: prediction.estimated_glucose_mg_dl,
    }))
  if (data.length === 0) return <ChartEmpty text="No prediction estimates for this range." />

  return (
    <>
      <div className="chart-container" role="img" aria-label="Model-estimated glucose values over time">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 14, bottom: 0, left: -10 }}>
            <CartesianGrid stroke="#edf1ed" strokeDasharray="3 4" vertical={false} />
            <XAxis dataKey="timestamp" tickFormatter={timeLabel} tickLine={false} axisLine={false} minTickGap={28} tick={{ fill: '#8b9890', fontSize: 10 }} />
            <YAxis unit=" mg/dL" tickLine={false} axisLine={false} tick={{ fill: '#8b9890', fontSize: 10 }} width={68} />
            <Tooltip
              labelFormatter={(value) => `${timeLabel(String(value))} UTC`}
              formatter={(value) => [`${value} mg/dL`, 'Estimated glucose']}
              contentStyle={{ border: '1px solid #e5ebe5', borderRadius: 8, fontSize: 11 }}
            />
            <Line type="monotone" dataKey="glucose" stroke="#557c91" strokeWidth={2} dot={{ r: 2, strokeWidth: 0, fill: '#557c91' }} activeDot={{ r: 4 }} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <ChartLegend label="Estimated glucose (mg/dL) · synthetic" tone="estimate" />
    </>
  )
}

export function SessionMaeChart({ sessions }: { sessions: Record<string, RegressionMetrics> }) {
  const data = Object.entries(sessions).map(([session, metrics]) => ({
    session: session.length > 12 ? `${session.slice(0, 5)}…${session.slice(-4)}` : session,
    mae: metrics.mae,
  }))
  if (data.length === 0) return <ChartEmpty text="Per-session test metrics are unavailable." />

  return (
    <>
      <div className="chart-container session-chart" role="img" aria-label="Test mean absolute error per held-out session">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 8, right: 12, bottom: 5, left: -14 }}>
            <CartesianGrid stroke="#edf1ed" strokeDasharray="3 4" vertical={false} />
            <XAxis dataKey="session" tickLine={false} axisLine={false} tick={{ fill: '#8b9890', fontSize: 9 }} />
            <YAxis unit=" mg/dL" tickLine={false} axisLine={false} tick={{ fill: '#8b9890', fontSize: 10 }} />
            <Tooltip
              formatter={(value) => [`${value} mg/dL`, 'MAE']}
              contentStyle={{ border: '1px solid #e5ebe5', borderRadius: 8, fontSize: 11 }}
            />
            <Bar dataKey="mae" fill="#789456" radius={[4, 4, 0, 0]} maxBarSize={38} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <ChartLegend label="Test MAE (mg/dL) · by session" tone="metric" />
    </>
  )
}
