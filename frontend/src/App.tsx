
import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useState,
} from 'react'
import type { ExecutiveModelMetrics } from './Analytics'
import './App.css'

const Analytics = lazy(() => import('./Analytics'))
const RouteComparison = lazy(() => import('./RouteComparison'))

const ROUTES_API = '/api/routes'
const RANKING_API = '/api/routes/ranking'
const COVERAGE_API = '/api/data/coverage'

// Historical route ranking uses Version 1 only.
// Version 2 is reserved for availability-aware forecasting.
const RANKING_DATASET_VERSION = '1'

type RankingSort =
  | 'rank'
  | 'average_hourly_boardings'
  | 'total_boardings'
  | 'completeness_percentage'

interface RouteSummary {
  route_id: string
  observation_rows: number
  total_boardings: number
  average_hourly_boardings: number | null
  zero_boarding_observations: number
  first_observation: string | null
  last_observation: string | null
}

interface RankingRow extends RouteSummary {
  rank: number
  expected_rows: number
  completeness_percentage: number
}

interface RankingResponse {
  status: string
  ranking_metric: string
  ranking_direction: string
  unit: string
  dataset: {
    dataset_version_id: number
    dataset_name: string
    timezone: string
    schema_version: string
  }
  availability_filter: {
    as_of_time: string | null
    applied: boolean
    policy_disclosure: string
  }
  expected_hourly_observations: number
  eligible_route_count: number
  excluded_route_count: number
  ranking: RankingRow[]
  excluded_routes: Array<{
    route_id: string
    observation_rows: number
    completeness_percentage: number
  }>
}

interface CoverageResponse {
  status: string
  datasets: Array<{
    dataset_version_id: number
    dataset_name: string
    timezone: string
    schema_version: string
    observation_start: string
    observation_end: string
  }>
  ridership: {
    observation_rows: number
    route_count: number
    first_observation: string
    last_observation: string
    missing_availability: number
  }
  forecasts: {
    forecast_rows: number
    route_count: number
    first_target: string
    last_target: string
    model_count: number
  }
  models: Array<{
    model_id: number
    model_name: string
    model_version: string
    algorithm: string
    training_dataset_version_id: number
  }>
  schedule_data: {
    database_persistence: boolean
    note: string
  }
}

function formatNumber(value: number | null | undefined) {
  if (value === null || value === undefined) return '—'
  return new Intl.NumberFormat('en-US', {
    maximumFractionDigits: 2,
  }).format(value)
}

function formatDate(value: string | null | undefined) {
  if (!value) return '—'
  return value.replace('T', ' ').slice(0, 16)
}

function App() {
  const [routes, setRoutes] = useState<RouteSummary[]>([])
  const [coverage, setCoverage] = useState<CoverageResponse | null>(null)
  const [ranking, setRanking] = useState<RankingResponse | null>(null)

  const [selectedRoutes, setSelectedRoutes] = useState<string[]>([])
  const [startDate, setStartDate] = useState('2025-01-01')
  const [endDate, setEndDate] = useState('2025-01-02')
  const [asOfTime, setAsOfTime] = useState('')
  const [minimumCompleteness, setMinimumCompleteness] = useState('0')

  const [rankingSearch, setRankingSearch] = useState('')
  const [rankingSort, setRankingSort] = useState<RankingSort>('rank')

  const [loading, setLoading] = useState(false)
  const [initialLoading, setInitialLoading] = useState(true)
  const [error, setError] = useState('')
  const [health, setHealth] = useState('Checking')

  // Historical model-performance metrics supplied by Analytics.tsx.
  const [modelMetrics, setModelMetrics] =
    useState<ExecutiveModelMetrics | null>(null)

  const handleModelMetricsChange = useCallback(
    (metrics: ExecutiveModelMetrics | null) => {
      setModelMetrics(metrics)
    },
    [],
  )

  useEffect(() => {
    async function loadDashboard() {
      setInitialLoading(true)
      setError('')

      try {
        const [healthResponse, coverageResponse, routesResponse] =
          await Promise.all([
            fetch('/health'),
            fetch(COVERAGE_API),
            fetch(`${ROUTES_API}?dataset_version_id=${RANKING_DATASET_VERSION}`),
          ])

        if (!healthResponse.ok) {
          throw new Error('Could not connect to the RouteRanker API.')
        }

        if (!coverageResponse.ok) {
          throw new Error('Could not load dataset coverage information.')
        }

        if (!routesResponse.ok) {
          throw new Error('Could not load the available routes.')
        }

        const healthData = await healthResponse.json()
        const coverageData: CoverageResponse =
          await coverageResponse.json()
        const routesData = await routesResponse.json()

        setHealth(
          healthData.status === 'healthy' ? 'Connected' : 'Unavailable',
        )

        setCoverage(coverageData)

        // Default route ranking to the complete Version 1 ridership period.
        setStartDate(
          coverageData.ridership.first_observation.slice(0, 10),
        )
        setEndDate(
          coverageData.ridership.last_observation.slice(0, 10),
        )

        setRoutes(routesData.routes ?? [])
        setSelectedRoutes(
          (routesData.routes ?? []).map(
            (route: RouteSummary) => route.route_id,
          ),
        )
      } catch (err) {
        setHealth('Unavailable')
        setError(
          err instanceof Error ? err.message : 'An unexpected error occurred.',
        )
      } finally {
        setInitialLoading(false)
      }
    }

    loadDashboard()
  }, [])

  async function runRanking() {
    setError('')
    setLoading(true)
    setRanking(null)
    setRankingSearch('')
    setRankingSort('rank')

    try {
      if (!startDate || !endDate) {
        throw new Error('Please select both a start date and an end date.')
      }

      if (startDate > endDate) {
        throw new Error('The start date cannot be after the end date.')
      }

      if (selectedRoutes.length === 0) {
        throw new Error('Please select at least one bus route.')
      }

      const completenessValue = Number(minimumCompleteness)

      if (
        !Number.isFinite(completenessValue) ||
        completenessValue < 0 ||
        completenessValue > 100
      ) {
        throw new Error('Minimum completeness must be between 0 and 100.')
      }

      const startTimestamp = `${startDate}T00:00:00`
      const endTimestamp = `${endDate}T23:00:00`

      const params = new URLSearchParams({
        start_date: startTimestamp,
        end_date: endTimestamp,
        dataset_version_id: RANKING_DATASET_VERSION,
        minimum_completeness: minimumCompleteness,
      })

      params.set('selected_routes', selectedRoutes.join(','))

      if (asOfTime) {
        params.set('as_of_time', asOfTime)
      }

      const response = await fetch(`${RANKING_API}?${params.toString()}`)
      const data = await response.json()

      if (!response.ok) {
        const detail =
          typeof data.detail === 'string'
            ? data.detail
            : data.detail?.message ?? 'Could not generate route rankings.'

        throw new Error(detail)
      }

      setRanking(data)
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Could not generate rankings.',
      )
    } finally {
      setLoading(false)
    }
  }

  function toggleRoute(routeId: string) {
    setSelectedRoutes((current) =>
      current.includes(routeId)
        ? current.filter((route) => route !== routeId)
        : [...current, routeId],
    )
  }

  function selectAllRoutes() {
    setSelectedRoutes(routes.map((route) => route.route_id))
  }

  function clearRoutes() {
    setSelectedRoutes([])
  }

  // These summary values use eligible routes only.
  const totalBoardings = ranking?.ranking.reduce(
    (total, route) => total + route.total_boardings,
    0,
  )

  const averageCompleteness =
    ranking && ranking.ranking.length > 0
      ? ranking.ranking.reduce(
        (total, route) => total + route.completeness_percentage,
        0,
      ) / ranking.ranking.length
      : null

  // Ranking insights preserve the original API rank, independently
  // of the sorting selected in the results table.
  const rankedRoutes = ranking
    ? [...ranking.ranking].sort((a, b) => a.rank - b.rank)
    : []

  const routesWithDemand = rankedRoutes.filter(
    (route) => route.average_hourly_boardings !== null,
  )

  const highestDemandRoute =
    routesWithDemand.length > 0
      ? routesWithDemand.reduce((highest, route) =>
        (route.average_hourly_boardings ?? -1) >
          (highest.average_hourly_boardings ?? -1)
          ? route
          : highest,
      )
      : null

  const lowestDemandRoute =
    routesWithDemand.length > 0
      ? routesWithDemand.reduce((lowest, route) =>
        (route.average_hourly_boardings ?? Infinity) <
          (lowest.average_hourly_boardings ?? Infinity)
          ? route
          : lowest,
      )
      : null

  const demandDifference =
    highestDemandRoute && lowestDemandRoute
      ? (highestDemandRoute.average_hourly_boardings ?? 0) -
      (lowestDemandRoute.average_hourly_boardings ?? 0)
      : null

  const maximumAverageBoardings =
    routesWithDemand.length > 0
      ? Math.max(
        ...routesWithDemand.map(
          (route) => route.average_hourly_boardings ?? 0,
        ),
      )
      : 0

  const displayedRanking = useMemo(() => {
    if (!ranking) return []

    const search = rankingSearch.trim().toLowerCase()

    const filtered = ranking.ranking.filter((route) =>
      route.route_id.toLowerCase().includes(search),
    )

    return [...filtered].sort((a, b) => {
      if (rankingSort === 'average_hourly_boardings') {
        return (
          (b.average_hourly_boardings ?? -1) -
          (a.average_hourly_boardings ?? -1)
        )
      }

      if (rankingSort === 'total_boardings') {
        return b.total_boardings - a.total_boardings
      }

      if (rankingSort === 'completeness_percentage') {
        return b.completeness_percentage - a.completeness_percentage
      }

      return a.rank - b.rank
    })
  }, [ranking, rankingSearch, rankingSort])

  const modelName = coverage?.models[0]?.model_name ?? 'Not available'
  const modelAlgorithm = coverage?.models[0]?.algorithm ?? 'Not available'

  const coveragePeriod = coverage
    ? `${formatDate(coverage.ridership.first_observation).slice(0, 10)} – ${formatDate(coverage.ridership.last_observation).slice(0, 10)}`
    : 'Loading data period'

  const availabilityStatus =
    coverage?.ridership.missing_availability === 0
      ? 'Availability timestamps complete'
      : `${formatNumber(coverage?.ridership.missing_availability)} records need availability review`

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">R</div>
          <div>
            <h1>RouteRanker</h1>
            <span>Transit intelligence</span>
          </div>
        </div>

        <nav className="navigation">
          <a className="nav-link active" href="#overview">
            <span>▦</span> Overview
          </a>
          <a className="nav-link" href="#ranking">
            <span>↕</span> Route ranking
          </a>
          <a className="nav-link" href="#demand">
            <span>▥</span> Passenger demand
          </a>
          <a className="nav-link" href="#model">
            <span>◤</span> Model performance
          </a>
          <a className="nav-link" href="#bottlenecks">
            <span>⌁</span> Bottleneck analysis
          </a>
          <a className="nav-link" href="#route-comparison">
            <span>⇄</span> Route comparison
          </a>
          <a className="nav-link" href="#coverage">
            <span>◫</span> Data coverage
          </a>
          <a className="nav-link" href="#about">
            <span>ⓘ</span> About
          </a>
        </nav>

        <div className="sidebar-bottom">
          <span className="sidebar-label">DATA SOURCE</span>
          <strong>NYC MTA</strong>
          <span className="sidebar-muted">Hourly bus ridership</span>
          <div className="connection">
            <span
              className={
                health === 'Connected'
                  ? 'status-dot'
                  : 'status-dot offline'
              }
            />
            API {health}
          </div>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div>
            <span className="eyebrow">PUBLIC TRANSPORT ANALYTICS</span>
            <h2>Dashboard overview</h2>
          </div>
          <div className="topbar-right">
            <span className="live-indicator" />
            NYC Bus Network
          </div>
        </header>

        {error && (
          <div className="error-banner" role="alert">
            <strong>Something went wrong:</strong> {error}
            <button
              onClick={() => setError('')}
              aria-label="Dismiss error"
            >
              ×
            </button>
          </div>
        )}

        {/* 01. EXECUTIVE OVERVIEW */}
        <section id="overview" className="welcome-section">
          <div className="welcome-content">
            <span className="hero-kicker">
              <span className="hero-kicker-dot" />
              EXECUTIVE OVERVIEW · TRANSIT INTELLIGENCE
            </span>

            <h2>
              Understand the network.
              <br />
              <span>Make demand visible.</span>
            </h2>

            <p>
              RouteRanker brings together historical passenger demand,
              route-level comparisons, planned service information,
              congestion observations and demand forecasting to support
              data-driven public transport analysis.
            </p>

            <div className="hero-actions">
              <a className="hero-button hero-button-primary" href="#demand">
                Explore passenger demand <span>→</span>
              </a>
              <a className="hero-button hero-button-secondary" href="#ranking">
                Explore route rankings <span>↗</span>
              </a>
            </div>

            <div className="hero-meta">
              <span><i /> NYC MTA bus ridership</span>
              <span>Historical hourly observations</span>
              <span>Availability-aware forecasting</span>
            </div>
          </div>

          <div className="hero-visual" aria-hidden="true">
            <div className="hero-orbit hero-orbit-one" />
            <div className="hero-orbit hero-orbit-two" />
            <div className="hero-route-line">
              <span className="hero-stop hero-stop-one" />
              <span className="hero-stop hero-stop-two" />
              <span className="hero-stop hero-stop-three" />
              <span className="hero-stop hero-stop-four" />
            </div>
            <div className="hero-bus">R</div>
            <div className="hero-floating-card">
              <span>NETWORK</span>
              <strong>NYC</strong>
              <small>BUS SYSTEM</small>
            </div>
          </div>
        </section>

        {/* EXECUTIVE KPI CARDS */}
        <section className="stats-grid overview-stats">
          <article className="stat-card overview-stat-card">
            <div className="stat-card-top">
              <span className="stat-label">BUS ROUTES</span>
              <span className="stat-icon stat-icon-blue">↗</span>
            </div>
            <strong>{initialLoading ? '—' : routes.length}</strong>
            <span className="stat-description">
              Routes represented in the selected dataset
            </span>
            <div className="stat-accent stat-accent-blue" />
          </article>

          <article className="stat-card overview-stat-card">
            <div className="stat-card-top">
              <span className="stat-label">RIDERSHIP RECORDS</span>
              <span className="stat-icon stat-icon-cyan">◤</span>
            </div>
            <strong>
              {initialLoading
                ? '—'
                : formatNumber(coverage?.ridership.observation_rows)}
            </strong>
            <span className="stat-description">
              Historical hourly observations
            </span>
            <div className="stat-accent stat-accent-cyan" />
          </article>

          <article className="stat-card overview-stat-card">
            <div className="stat-card-top">
              <span className="stat-label">FORECAST RECORDS</span>
              <span className="stat-icon stat-icon-violet">⌁</span>
            </div>
            <strong>
              {initialLoading
                ? '—'
                : formatNumber(coverage?.forecasts.forecast_rows)}
            </strong>
            <span className="stat-description">
              Stored demand forecast records
            </span>
            <div className="stat-accent stat-accent-violet" />
          </article>

          <article className="stat-card overview-stat-card">
            <div className="stat-card-top">
              <span className="stat-label">REGISTERED MODELS</span>
              <span className="stat-icon stat-icon-teal">◈</span>
            </div>
            <strong>
              {initialLoading ? '—' : coverage?.models.length ?? 0}
            </strong>
            <span className="stat-description">
              Models in the database registry
            </span>
            <div className="stat-accent stat-accent-teal" />
          </article>
        </section>

        {/* EXECUTIVE MODEL PERFORMANCE SUMMARY */}
        <section id="overview-model-performance" className="executive-snapshot">
          <div className="executive-section-heading">
            <div>
              <span className="eyebrow">FORECASTING PERFORMANCE</span>
              <h2>Model performance at a glance</h2>
              <p>
                Historical test-set results comparing Extra Trees with
                the latest-available-demand baseline.
              </p>
            </div>
            <a className="methodology-link" href="#model">
              View full evaluation <span>→</span>
            </a>
          </div>

          <div className="analytics-metrics">
            <article className="analytics-metric">
              <span>EXTRA TREES TEST MAE</span>
              <strong>
                {modelMetrics
                  ? modelMetrics.testMae.toFixed(2)
                  : '—'}
              </strong>
              <small>Average absolute prediction error</small>
            </article>

            <article className="analytics-metric">
              <span>BASELINE TEST MAE</span>
              <strong>
                {modelMetrics
                  ? modelMetrics.baselineMae.toFixed(2)
                  : '—'}
              </strong>
              <small>Latest available demand benchmark</small>
            </article>

            <article className="analytics-metric">
              <span>MAE REDUCTION</span>
              <strong>
                {modelMetrics
                  ? `${modelMetrics.maeImprovement.toFixed(2)}%`
                  : '—'}
              </strong>
              <small>Relative to the baseline</small>
            </article>

            <article className="analytics-metric">
              <span>EXTRA TREES WAPE</span>
              <strong>
                {modelMetrics
                  ? `${modelMetrics.wape.toFixed(2)}%`
                  : '—'}
              </strong>
              <small>Weighted absolute percentage error</small>
            </article>
          </div>

          <div className="analytics-disclosure">
            These values are calculated from the chronological historical test
            set. They describe evaluated model performance and are not guarantees
            of live forecasting accuracy.
          </div>
        </section>

        {/* EXECUTIVE PROJECT SNAPSHOT */}
        <section className="executive-snapshot">
          <div className="executive-section-heading">
            <div>
              <span className="eyebrow">PROJECT AT A GLANCE</span>
              <h2>Network data snapshot</h2>
              <p>
                A quick overview of the data currently connected to
                RouteRanker.
              </p>
            </div>
            <span className="snapshot-status">
              <i /> {health}
            </span>
          </div>

          <div className="snapshot-grid">
            <article className="snapshot-card snapshot-period">
              <span className="snapshot-icon">◷</span>
              <div>
                <span className="snapshot-label">RIDERSHIP DATA PERIOD</span>
                <strong>{initialLoading ? 'Loading…' : coveragePeriod}</strong>
                <p>First to latest recorded observation</p>
              </div>
            </article>

            <article className="snapshot-card snapshot-routes">
              <span className="snapshot-icon">⇄</span>
              <div>
                <span className="snapshot-label">ROUTE COVERAGE</span>
                <strong>
                  {initialLoading
                    ? '—'
                    : `${coverage?.ridership.route_count ?? 0} routes`}
                </strong>
                <p>Routes represented in ridership records</p>
              </div>
            </article>

            <article className="snapshot-card snapshot-availability">
              <span className="snapshot-icon">◉</span>
              <div>
                <span className="snapshot-label">DATA AVAILABILITY</span>
                <strong>
                  {initialLoading
                    ? 'Loading…'
                    : coverage?.ridership.missing_availability === 0
                      ? 'No missing availability timestamps'
                      : 'Review required'}
                </strong>
                <p>{initialLoading ? 'Checking records' : availabilityStatus}</p>
              </div>
            </article>
          </div>
        </section>

        {/* EXECUTIVE INSIGHTS */}
        <section className="executive-insights">
          <div className="executive-section-heading">
            <div>
              <span className="eyebrow">WHAT THIS PROJECT EXAMINES</span>
              <h2>From demand to decision support</h2>
              <p>
                The main analytical areas brought together by RouteRanker.
              </p>
            </div>
          </div>

          <div className="insight-grid">
            <a className="insight-card insight-demand" href="#demand">
              <span className="insight-number">01</span>
              <span className="insight-icon">▥</span>
              <h3>Understand demand</h3>
              <p>
                Examine hourly and route-level passenger boarding patterns
                using historical ridership observations.
              </p>
              <span className="insight-link">
                Explore demand <span>→</span>
              </span>
            </a>

            <a className="insight-card insight-network" href="#ranking">
              <span className="insight-number">02</span>
              <span className="insight-icon">↕</span>
              <h3>Compare the network</h3>
              <p>
                Rank and compare routes using historical demand metrics
                and data completeness.
              </p>
              <span className="insight-link">
                Explore ranking <span>→</span>
              </span>
            </a>

            <a className="insight-card insight-forecast" href="#model">
              <span className="insight-number">03</span>
              <span className="insight-icon">⌁</span>
              <h3>Evaluate forecasts</h3>
              <p>
                Examine forecasting accuracy against a baseline and review
                route-level model performance.
              </p>
              <span className="insight-link">
                View model evaluation <span>→</span>
              </span>
            </a>
          </div>
        </section>

        {/* PROJECT METHODOLOGY STRIP */}
        <section className="methodology-strip">
          <div className="methodology-heading">
            <span className="methodology-icon">ⓘ</span>
            <div>
              <strong>Understanding the data</strong>
              <p>
                RouteRanker combines different data sources. Their
                measurements should be interpreted separately.
              </p>
            </div>
          </div>

          <div className="methodology-points">
            <div>
              <span className="methodology-dot dot-cyan" />
              <strong>Ridership</strong>
              <p>Estimated passenger boardings by payment-time hour.</p>
            </div>
            <div>
              <span className="methodology-dot dot-violet" />
              <strong>Forecasts</strong>
              <p>Model estimates of future passenger demand.</p>
            </div>
            <div>
              <span className="methodology-dot dot-teal" />
              <strong>Schedules</strong>
              <p>Planned service information, not verified completed trips.</p>
            </div>
          </div>

          <a href="#coverage" className="methodology-link">
            Read data methodology <span>→</span>
          </a>
        </section>

        {/* 03. ROUTE RANKING */}
        <section id="ranking" className="panel ranking-panel">
          <div className="panel-heading">
            <div>
              <span className="eyebrow">EXPLORE THE NETWORK</span>
              <h2>Route ranking</h2>
              <p>
                Compare routes by average hourly estimated passenger
                boardings over a selected period.
              </p>
            </div>
            <span className="metric-tag">Demand comparison</span>
          </div>

          <div className="ranking-intro">
            <div className="ranking-intro-icon">↕</div>
            <div>
              <strong>Build your own route comparison</strong>
              <p>
                Choose a date range and routes. The ranking is calculated
                from historical ridership observations in Dataset Version 1.
              </p>
            </div>
          </div>

          <div className="filters-grid">
            <label>
              Dataset used for ranking
              <select value="1" disabled>
                <option value="1">
                  Version 1 · Historical ridership observations
                </option>
              </select>
              <span className="field-hint">
                Version 2 contains derived forecasting features and is used
                by the forecasting workflow, not historical route ranking.
              </span>
            </label>

            <label>
              Start date
              <input
                type="date"
                value={startDate}
                onChange={(event) => setStartDate(event.target.value)}
              />
            </label>

            <label>
              End date
              <input
                type="date"
                value={endDate}
                onChange={(event) => setEndDate(event.target.value)}
              />
            </label>

            <label>
              Minimum completeness (%)
              <input
                type="number"
                min="0"
                max="100"
                step="1"
                value={minimumCompleteness}
                onChange={(event) =>
                  setMinimumCompleteness(event.target.value)
                }
              />
            </label>

            <label className="filter-wide">
              Historical availability cutoff (NYC local time)
              <input
                type="datetime-local"
                value={asOfTime}
                onChange={(event) => setAsOfTime(event.target.value)}
              />
              <span className="field-hint">
                Optional. Leave blank to include all stored observations.
              </span>
            </label>
          </div>

          <div className="route-selection">
            <div className="route-selection-heading">
              <strong>Select bus routes</strong>
              <div>
                <button
                  type="button"
                  className="text-button"
                  onClick={selectAllRoutes}
                >
                  Select all
                </button>
                <button
                  type="button"
                  className="text-button"
                  onClick={clearRoutes}
                >
                  Clear
                </button>
              </div>
            </div>

            <div className="route-chips">
              {routes.map((route) => (
                <label
                  key={route.route_id}
                  className={`route-chip ${selectedRoutes.includes(route.route_id) ? 'selected' : ''
                    }`}
                >
                  <input
                    type="checkbox"
                    checked={selectedRoutes.includes(route.route_id)}
                    onChange={() => toggleRoute(route.route_id)}
                  />
                  {route.route_id}
                </label>
              ))}
            </div>
          </div>

          <button
            className="primary-button ranking-submit"
            onClick={runRanking}
            disabled={loading || initialLoading || routes.length === 0}
          >
            {loading ? 'Calculating rankings…' : 'Generate route ranking →'}
          </button>

          {ranking && (
            <div className="results-section">
              <div className="results-title-row">
                <div>
                  <span className="eyebrow">ANALYSIS RESULTS</span>
                  <h3>Your route ranking</h3>
                  <p>Summary of the selected routes and date range.</p>
                </div>
                <span className="results-status">
                  <i /> Results generated
                </span>
              </div>

              <div className="result-summary">
                <div>
                  <span className="stat-label">ELIGIBLE ROUTES</span>
                  <strong>{ranking.eligible_route_count}</strong>
                </div>
                <div>
                  <span className="stat-label">
                    TOTAL BOARDINGS · ELIGIBLE ROUTES
                  </span>
                  <strong>{formatNumber(totalBoardings)}</strong>
                </div>
                <div>
                  <span className="stat-label">
                    AVERAGE COMPLETENESS · ELIGIBLE ROUTES
                  </span>
                  <strong>
                    {averageCompleteness === null
                      ? '—'
                      : `${averageCompleteness.toFixed(2)}%`}
                  </strong>
                </div>
                <div>
                  <span className="stat-label">EXCLUDED ROUTES</span>
                  <strong>{ranking.excluded_route_count}</strong>
                </div>
              </div>

              {/* RANKING INSIGHTS */}
              {rankedRoutes.length > 0 && (
                <section className="ranking-insights">
                  <div className="ranking-subsection-heading">
                    <div>
                      <span className="eyebrow">NETWORK DEMAND INSIGHTS</span>
                      <h3>What the ranking reveals</h3>
                      <p>
                        Comparison of average hourly estimated passenger
                        boardings across eligible routes.
                      </p>
                    </div>
                  </div>

                  <div className="ranking-insight-grid">
                    <article className="ranking-insight-card ranking-insight-high">
                      <span className="ranking-insight-label">
                        HIGHEST AVERAGE DEMAND
                      </span>
                      {highestDemandRoute ? (
                        <>
                          <strong className="ranking-insight-route">
                            {highestDemandRoute.route_id}
                          </strong>
                          <span className="ranking-insight-value">
                            {formatNumber(
                              highestDemandRoute.average_hourly_boardings,
                            )}
                          </span>
                          <small>Estimated boardings per observed hour</small>
                        </>
                      ) : (
                        <span>Not available</span>
                      )}
                    </article>

                    <article className="ranking-insight-card ranking-insight-low">
                      <span className="ranking-insight-label">
                        LOWEST AVERAGE DEMAND
                      </span>
                      {lowestDemandRoute ? (
                        <>
                          <strong className="ranking-insight-route">
                            {lowestDemandRoute.route_id}
                          </strong>
                          <span className="ranking-insight-value">
                            {formatNumber(
                              lowestDemandRoute.average_hourly_boardings,
                            )}
                          </span>
                          <small>Estimated boardings per observed hour</small>
                        </>
                      ) : (
                        <span>Not available</span>
                      )}
                    </article>

                    <article className="ranking-insight-card ranking-insight-difference">
                      <span className="ranking-insight-label">
                        DEMAND DIFFERENCE
                      </span>
                      <strong className="ranking-insight-value">
                        {demandDifference === null
                          ? '—'
                          : formatNumber(demandDifference)}
                      </strong>
                      <small>
                        Difference between the highest and lowest route
                        averages
                      </small>
                    </article>
                  </div>
                </section>
              )}

              {/* AVERAGE HOURLY BOARDINGS CHART */}
              {routesWithDemand.length > 0 && (
                <section className="ranking-chart-section">
                  <div className="ranking-subsection-heading">
                    <div>
                      <span className="eyebrow">ROUTE-LEVEL COMPARISON</span>
                      <h3>Average hourly boardings by route</h3>
                      <p>
                        Routes are displayed in their original demand-ranking
                        order. Longer bars indicate higher average estimated
                        boardings.
                      </p>
                    </div>
                  </div>

                  <div
                    className="ranking-chart"
                    role="img"
                    aria-label="Horizontal bar chart comparing average hourly estimated boardings by eligible bus route"
                  >
                    {routesWithDemand.map((route) => {
                      const value = route.average_hourly_boardings ?? 0
                      const barWidth =
                        maximumAverageBoardings > 0
                          ? (value / maximumAverageBoardings) * 100
                          : 0

                      return (
                        <div
                          className="ranking-chart-row"
                          key={route.route_id}
                        >
                          <div className="ranking-chart-label">
                            <span className="ranking-chart-rank">
                              #{route.rank}
                            </span>
                            <strong>{route.route_id}</strong>
                          </div>

                          <div className="ranking-chart-track">
                            <div
                              className={`ranking-chart-bar ${route.rank === 1
                                  ? 'ranking-chart-bar-top'
                                  : ''
                                }`}
                              style={{ width: `${barWidth}%` }}
                            />
                          </div>

                          <span className="ranking-chart-value">
                            {formatNumber(value)}
                          </span>
                        </div>
                      )
                    })}
                  </div>

                  <p className="ranking-chart-note">
                    Values represent average passenger boardings across
                    available hourly observations in the selected period.
                    Missing hours are not treated as zero. Only routes meeting
                    the selected completeness requirement are included.
                  </p>
                </section>
              )}

              <div className="ranking-toolbar">
                <label className="ranking-search">
                  <span>⌕</span>
                  <input
                    type="search"
                    value={rankingSearch}
                    onChange={(event) => setRankingSearch(event.target.value)}
                    placeholder="Search route, e.g. B6 or Q58"
                    aria-label="Search ranking results by route"
                  />
                  {rankingSearch && (
                    <button
                      type="button"
                      onClick={() => setRankingSearch('')}
                      aria-label="Clear route search"
                    >
                      ×
                    </button>
                  )}
                </label>

                <label className="ranking-sort">
                  <span>Sort results</span>
                  <select
                    value={rankingSort}
                    onChange={(event) =>
                      setRankingSort(event.target.value as RankingSort)
                    }
                  >
                    <option value="rank">Original rank</option>
                    <option value="average_hourly_boardings">
                      Average hourly boardings
                    </option>
                    <option value="total_boardings">Total boardings</option>
                    <option value="completeness_percentage">
                      Data completeness
                    </option>
                  </select>
                </label>
              </div>

              <div className="table-heading">
                <h3>Ranking results</h3>
                <span>
                  Showing {displayedRanking.length} of {ranking.ranking.length}{' '}
                  eligible routes · {ranking.dataset.dataset_name}
                </span>
              </div>

              <div className="table-scroll">
                <table className="ranking-table">
                  <thead>
                    <tr>
                      <th>Rank</th>
                      <th>Route</th>
                      <th>Avg. hourly boardings</th>
                      <th>Total boardings</th>
                      <th>Observations</th>
                      <th>Completeness</th>
                    </tr>
                  </thead>
                  <tbody>
                    {displayedRanking.map((route) => (
                      <tr key={route.route_id}>
                        <td>
                          <span
                            className={`rank-number ${route.rank <= 3 ? `rank-top-${route.rank}` : ''
                              }`}
                          >
                            {route.rank}
                          </span>
                        </td>
                        <td>
                          <strong className="ranking-route-name">
                            {route.route_id}
                          </strong>
                        </td>
                        <td className="ranking-primary-value">
                          {formatNumber(route.average_hourly_boardings)}
                        </td>
                        <td>{formatNumber(route.total_boardings)}</td>
                        <td>{formatNumber(route.observation_rows)}</td>
                        <td>
                          <div className="completeness-cell">
                            <span>
                              {formatNumber(route.completeness_percentage)}%
                            </span>
                            <div className="progress-track">
                              <div
                                className="progress-fill"
                                style={{
                                  width: `${Math.min(
                                    100,
                                    Math.max(
                                      0,
                                      route.completeness_percentage,
                                    ),
                                  )}%`,
                                }}
                              />
                            </div>
                          </div>
                        </td>
                      </tr>
                    ))}

                    {displayedRanking.length === 0 && (
                      <tr>
                        <td colSpan={6} className="empty-cell">
                          {ranking.ranking.length === 0
                            ? 'No routes meet the selected completeness requirement.'
                            : 'No routes match your search. Try another route ID.'}
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>

              <p className="ranking-sort-note">
                Changing the display order does not recalculate the original
                rank positions.
              </p>

              {ranking.excluded_routes.length > 0 && (
                <div className="excluded-section">
                  <h3>Excluded routes</h3>
                  <p>
                    These routes did not meet the minimum completeness
                    requirement or had no eligible observations.
                  </p>
                  {ranking.excluded_routes.map((route) => (
                    <span className="excluded-chip" key={route.route_id}>
                      {route.route_id} ·{' '}
                      {formatNumber(route.completeness_percentage)}%
                    </span>
                  ))}
                </div>
              )}

              <div className="disclosure">
                <strong>Availability and measurement notes</strong>
                <p>{ranking.availability_filter.policy_disclosure}</p>
                <p>
                  Ranking metric: {ranking.ranking_metric}. Unit:{' '}
                  {ranking.unit}. These are estimated boardings by
                  payment-time hour, not vehicle occupancy or passenger
                  load.
                </p>
                <p>
                  Historical cutoff:{' '}
                  {formatDate(ranking.availability_filter.as_of_time)}
                  {' · '}
                  Availability filter:{' '}
                  {ranking.availability_filter.applied
                    ? 'Applied'
                    : 'Not applied'}
                </p>
              </div>
            </div>
          )}
        </section>

        {/* 02. PASSENGER DEMAND, MODEL PERFORMANCE AND BOTTLENECK ANALYTICS */}
        <Suspense
          fallback={
            <p className="muted" role="status">
              Loading passenger demand and model analytics...
            </p>
          }
        >
          <Analytics onModelMetricsChange={handleModelMetricsChange} />
        </Suspense>

        {/* 04. ROUTE COMPARISON */}
        <Suspense
          fallback={
            <p className="muted" role="status">
              Loading route comparison...
            </p>
          }
        >
          <RouteComparison />
        </Suspense>

        {/* 09. DATA COVERAGE AND METHODOLOGY */}
        <section id="coverage" className="panel">
          <div className="panel-heading">
            <div>
              <span className="eyebrow">DATA MANAGEMENT</span>
              <h2>Dataset coverage</h2>
              <p>
                Database records, dataset versions and forecasting data
                availability retrieved from PostgreSQL.
              </p>
            </div>
            <span className="metric-tag">Database coverage</span>
          </div>

          {initialLoading ? (
            <p className="muted">Loading coverage information…</p>
          ) : coverage ? (
            <>
              <div className="stats-grid coverage-stats">
                <article className="stat-card">
                  <span className="stat-label">RIDERSHIP OBSERVATIONS</span>
                  <strong>
                    {formatNumber(coverage.ridership.observation_rows)}
                  </strong>
                  <span className="stat-description">
                    Stored hourly ridership records
                  </span>
                </article>

                <article className="stat-card">
                  <span className="stat-label">DEMAND FORECASTS</span>
                  <strong>
                    {formatNumber(coverage.forecasts.forecast_rows)}
                  </strong>
                  <span className="stat-description">
                    Generated forecast records
                  </span>
                </article>

                <article className="stat-card">
                  <span className="stat-label">BUS ROUTES</span>
                  <strong>{coverage.ridership.route_count}</strong>
                  <span className="stat-description">
                    Routes represented in ridership data
                  </span>
                </article>

                <article className="stat-card">
                  <span className="stat-label">MISSING AVAILABILITY</span>
                  <strong>
                    {formatNumber(coverage.ridership.missing_availability)}
                  </strong>
                  <span className="stat-description">
                    Records without availability timestamps
                  </span>
                </article>

                <article className="stat-card">
                  <span className="stat-label">REGISTERED MODELS</span>
                  <strong>{coverage.models.length}</strong>
                  <span className="stat-description">
                    Models in the database registry
                  </span>
                </article>
              </div>

              <div className="table-heading">
                <h3>Dataset versions</h3>
                <span>America/New_York</span>
              </div>

              <div className="coverage-grid">
                {coverage.datasets.map((dataset) => (
                  <article
                    className="coverage-card"
                    key={dataset.dataset_version_id}
                  >
                    <span className="stat-label">
                      DATASET VERSION {dataset.dataset_version_id}
                    </span>
                    <h3>{dataset.dataset_name}</h3>
                    <p>
                      <strong>Schema:</strong> {dataset.schema_version}
                    </p>
                    <p>
                      <strong>Timezone:</strong> {dataset.timezone}
                    </p>
                    <p>
                      <strong>Start:</strong>{' '}
                      {formatDate(dataset.observation_start)}
                    </p>
                    <p>
                      <strong>End:</strong>{' '}
                      {formatDate(dataset.observation_end)}
                    </p>

                    {dataset.dataset_version_id === 1 && (
                      <p className="field-hint">
                        Original hourly NYC MTA bus ridership observations.
                        Used for historical route ranking and comparison.
                      </p>
                    )}

                    {dataset.dataset_version_id === 2 && (
                      <p className="field-hint">
                        Derived features prepared for availability-aware
                        demand forecasting. This dataset is not stored as
                        historical ridership observations and is not used
                        for historical route ranking.
                      </p>
                    )}
                  </article>
                ))}
              </div>

              <div className="table-heading">
                <h3>Observation and forecast coverage</h3>
              </div>

              <div className="coverage-details">
                <div>
                  <strong>Ridership data</strong>
                  <p>
                    {formatNumber(coverage.ridership.observation_rows)}{' '}
                    observations
                  </p>
                  <p>{coverage.ridership.route_count} routes</p>
                  <p>
                    First observation:{' '}
                    {formatDate(coverage.ridership.first_observation)}
                  </p>
                  <p>
                    Latest observation:{' '}
                    {formatDate(coverage.ridership.last_observation)}
                  </p>
                  <p>
                    Missing availability timestamps:{' '}
                    {formatNumber(coverage.ridership.missing_availability)}
                  </p>
                </div>

                <div>
                  <strong>Forecast data</strong>
                  <p>
                    {formatNumber(coverage.forecasts.forecast_rows)} forecasts
                  </p>
                  <p>{coverage.forecasts.route_count} routes</p>
                  <p>
                    First forecast target:{' '}
                    {formatDate(coverage.forecasts.first_target)}
                  </p>
                  <p>
                    Latest forecast target:{' '}
                    {formatDate(coverage.forecasts.last_target)}
                  </p>
                  <p>Associated models: {coverage.forecasts.model_count}</p>
                </div>

                <div>
                  <strong>Registered models</strong>
                  {coverage.models.length > 0 ? (
                    coverage.models.map((model) => (
                      <div key={model.model_id}>
                        <p>
                          <strong>{model.model_name}</strong>
                        </p>
                        <p>Version: {model.model_version}</p>
                        <p>Algorithm: {model.algorithm}</p>
                        <p>
                          Training dataset version:{' '}
                          {model.training_dataset_version_id}
                        </p>
                      </div>
                    ))
                  ) : (
                    <p>No models are currently registered.</p>
                  )}
                </div>
              </div>

              <div className="disclosure">
                <strong>Forecast data availability policy</strong>
                <p>
                  The forecasting pipeline applies a seven-day publication
                  delay to historical ridership data. This prevents the
                  forecasting process from using observations that would not
                  yet have been available at the prediction issue time.
                </p>
                <p>
                  The model also enforces a minimum historical observation
                  age of 169 hours. Forecast features therefore represent
                  previously available demand information rather than
                  assuming that the latest target-hour observation is
                  immediately accessible.
                </p>
              </div>

              <div className="disclosure">
                <strong>GTFS schedule data</strong>
                <p>{coverage.schedule_data.note}</p>
                <p>
                  GTFS schedule profiles represent planned service
                  information. They should not be interpreted as verified
                  completed trips or actual vehicle operations. Schedule
                  profiles are maintained separately as project files and
                  are not included in the PostgreSQL ridership and forecast
                  record totals.
                </p>
              </div>

              <div className="disclosure">
                <strong>Data interpretation and limitations</strong>
                <p>
                  Ridership observations represent estimated passenger
                  boardings recorded by payment-time hour. They do not
                  directly measure passenger occupancy, onboard load or
                  completed passenger journeys.
                </p>
                <p>
                  Dataset Version 1 contains the original hourly ridership
                  observations. Dataset Version 2 contains derived
                  forecasting features. These datasets have different
                  starting dates because the forecasting features require
                  sufficient historical data.
                </p>
                <p>
                  Ridership observations, forecasting features and GTFS
                  schedule profiles have different purposes and coverage.
                  Their results should be interpreted according to their
                  respective sources and limitations.
                </p>
              </div>
            </>
          ) : (
            <p className="muted">Coverage information is unavailable.</p>
          )}
        </section>

        <section id="about" className="about-panel">
          <span className="eyebrow">ABOUT ROUTERANKER</span>
          <h2>Data-driven public transit analysis</h2>
          <p>
            RouteRanker explores NYC bus passenger demand using historical
            hourly ridership observations and availability-aware forecasting.
            Its route ranking compares average estimated boardings over a
            selected period.
          </p>
          <p>
            The ranking is a demand comparison, not a measure of service
            productivity, crowding, or completed passenger journeys.
          </p>
          <p>
            Current registered model: {modelName} · {modelAlgorithm}.
          </p>
        </section>

        <footer className="footer">
          <span>RouteRanker · NYC Public Transit Analysis</span>
          <span>React · TypeScript · FastAPI · PostgreSQL</span>
        </footer>
      </main>
    </div>
  )
}

export default App
