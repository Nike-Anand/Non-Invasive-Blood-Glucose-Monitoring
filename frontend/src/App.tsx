import { useState } from 'react'
import {
  Activity,
  ChartNoAxesCombined,
  LayoutDashboard,
  Radio,
  Sparkles,
} from 'lucide-react'

import { useDashboardData } from './hooks/useDashboardData'
import { EvaluationPage } from './pages/EvaluationPage'
import { OverviewPage } from './pages/OverviewPage'
import { PredictionsPage } from './pages/PredictionsPage'
import { ReadingsPage } from './pages/ReadingsPage'
import './components/shared.css'
import './App.css'

export type Section = 'overview' | 'readings' | 'predictions' | 'evaluation'

const navigation: { id: Section; label: string; icon: typeof LayoutDashboard }[] = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'readings', label: 'Readings', icon: Radio },
  { id: 'predictions', label: 'Predictions', icon: Activity },
  { id: 'evaluation', label: 'Model evaluation', icon: ChartNoAxesCombined },
]

const sectionTitles: Record<Section, string> = {
  overview: 'Overview',
  readings: 'Sensor readings',
  predictions: 'Glucose predictions',
  evaluation: 'Model evaluation',
}

function App() {
  const [section, setSection] = useState<Section>('overview')
  const dashboard = useDashboardData()
  const healthError = dashboard.health.error

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a
          className="brand"
          href="#overview"
          onClick={(event) => {
            event.preventDefault()
            setSection('overview')
          }}
          aria-label="PulseLab dashboard home"
        >
          <span className="brand-mark"><Activity size={21} strokeWidth={2.5} /></span>
          <span className="brand-copy">
            <strong>PulseLab</strong>
            <small>RESEARCH DASHBOARD</small>
          </span>
        </a>

        <div className="nav-caption">WORKSPACE</div>
        <nav className="primary-nav" aria-label="Dashboard sections">
          {navigation.map(({ id, label, icon: Icon }) => (
            <button
              className={`nav-item ${section === id ? 'active' : ''}`}
              key={id}
              type="button"
              onClick={() => setSection(id)}
              aria-current={section === id ? 'page' : undefined}
            >
              <Icon size={18} aria-hidden="true" />
              <span>{label}</span>
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="sidebar-status">
            <span className={`connection-dot ${dashboard.health.data ? 'online' : healthError ? 'offline' : ''}`} />
            <div>
              <strong>{dashboard.health.data ? 'Mock API available' : healthError ? 'API unavailable' : 'Checking API'}</strong>
              <small>Local development service</small>
            </div>
          </div>
          <p>Prototype for research and integration testing.</p>
        </div>
      </aside>

      <main className="main-shell">
        <header className="topbar">
          <div className="breadcrumb"><span>Workspace</span><span className="breadcrumb-separator">/</span><strong>{sectionTitles[section]}</strong></div>
          <div className="topbar-right">
            <span className="environment-tag"><Sparkles size={14} /> SYNTHETIC ENVIRONMENT</span>
            <span className="avatar" aria-hidden="true">R</span>
          </div>
        </header>

        <div className="page-content">
          <div className="disclaimer-banner" role="note">
            <span className="disclaimer-icon"><Activity size={16} aria-hidden="true" /></span>
            <strong>Synthetic data only — not a clinically validated glucose meter.</strong>
            <span>For research and integration testing.</span>
          </div>
          {section === 'overview' && <OverviewPage data={dashboard} onRefresh={() => void dashboard.refreshAll()} />}
          {section === 'readings' && (
            <ReadingsPage
              resource={dashboard.readings}
              filters={dashboard.readingFilters}
              onLoad={(filters) => dashboard.loadReadings(filters)}
            />
          )}
          {section === 'predictions' && (
            <PredictionsPage
              resource={dashboard.predictions}
              latest={dashboard.latestPrediction}
              onLoad={(filters) => dashboard.loadPredictions(filters)}
            />
          )}
          {section === 'evaluation' && <EvaluationPage resource={dashboard.evaluation} onRetry={() => void dashboard.refreshAll()} />}
          <footer className="page-footer">
            <span>PulseLab · non-invasive glucose monitoring prototype</span>
            <span>Values shown are synthetic and not for clinical use</span>
          </footer>
        </div>
      </main>
    </div>
  )
}

export default App
