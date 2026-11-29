
import { useEffect, useMemo, useState } from 'react'
import './RouteComparison.css'

interface DemandRow {
    bus_route: string
    total_passengers: number
}

interface PerformanceRow {
    bus_route: string
    test_records: number
    selected_model: string
    model_mae: number
    model_rmse: number
    model_wape_percent: number
    model_r2: number
    baseline_mae: number
    baseline_rmse: number
    baseline_wape_percent: number
}

interface RouteData {
    demand: DemandRow | undefined
    performance: PerformanceRow | undefined
}

const DEMAND_URL = '/data/route_demand_comparison.csv'
const PERFORMANCE_URL =
    '/data/model_performance_by_route_availability_v1.csv'

function parseCsvLine(line: string): string[] {
    const values: string[] = []
    let current = ''
    let insideQuotes = false

    for (let i = 0; i < line.length; i++) {
        const character = line[i]

        if (character === '"') {
            if (insideQuotes && line[i + 1] === '"') {
                current += '"'
                i++
            } else {
                insideQuotes = !insideQuotes
            }
        } else if (character === ',' && !insideQuotes) {
            values.push(current.trim())
            current = ''
        } else {
            current += character
        }
    }

    values.push(current.trim())
    return values
}

function parseCsv(text: string): Record<string, string>[] {
    const lines = text.trim().split(/\r?\n/)

    if (lines.length < 2) {
        return []
    }

    const headers = parseCsvLine(lines[0])

    return lines.slice(1).filter(Boolean).map(line => {
        const values = parseCsvLine(line)
        const row: Record<string, string> = {}

        headers.forEach((header, index) => {
            row[header] = values[index] ?? ''
        })

        return row
    })
}

function formatNumber(
    value: number | undefined,
    decimals = 2,
): string {
    if (value === undefined || !Number.isFinite(value)) {
        return '—'
    }

    return value.toLocaleString('en-US', {
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
    })
}

function getBaselineImprovement(
    modelMae: number,
    baselineMae: number,
): number | null {
    if (!Number.isFinite(modelMae) || !Number.isFinite(baselineMae)) {
        return null
    }

    if (baselineMae <= 0) {
        return null
    }

    return ((baselineMae - modelMae) / baselineMae) * 100
}

function getRouteData(
    route: string,
    demand: DemandRow[],
    performance: PerformanceRow[],
): RouteData {
    return {
        demand: demand.find(row => row.bus_route === route),
        performance: performance.find(row => row.bus_route === route),
    }
}

function RouteComparison() {
    const [demand, setDemand] = useState<DemandRow[]>([])
    const [performance, setPerformance] = useState<PerformanceRow[]>([])
    const [routeA, setRouteA] = useState('')
    const [routeB, setRouteB] = useState('')
    const [loading, setLoading] = useState(true)
    const [error, setError] = useState('')

    useEffect(() => {
        let cancelled = false

        async function loadData() {
            try {
                setLoading(true)
                setError('')

                const [demandResponse, performanceResponse] = await Promise.all([
                    fetch(DEMAND_URL),
                    fetch(PERFORMANCE_URL),
                ])

                if (!demandResponse.ok || !performanceResponse.ok) {
                    throw new Error('Unable to load route comparison CSV files.')
                }

                const [demandText, performanceText] = await Promise.all([
                    demandResponse.text(),
                    performanceResponse.text(),
                ])

                const demandRows = parseCsv(demandText).map(row => ({
                    bus_route: row.bus_route,
                    total_passengers: Number(row.total_passengers),
                }))

                const performanceRows = parseCsv(performanceText).map(row => ({
                    bus_route: row.bus_route,
                    test_records: Number(row.test_records),
                    selected_model: row.selected_model,
                    model_mae: Number(row.model_mae),
                    model_rmse: Number(row.model_rmse),
                    model_wape_percent: Number(row.model_wape_percent),
                    model_r2: Number(row.model_r2),
                    baseline_mae: Number(row.baseline_mae),
                    baseline_rmse: Number(row.baseline_rmse),
                    baseline_wape_percent: Number(row.baseline_wape_percent),
                }))

                if (cancelled) return

                setDemand(demandRows)
                setPerformance(performanceRows)

                const availableRoutes = demandRows.map(row => row.bus_route)

                if (availableRoutes.length > 0) {
                    setRouteA(
                        availableRoutes.includes('Q58')
                            ? 'Q58'
                            : availableRoutes[0],
                    )

                    const secondRoute = availableRoutes.includes('B6')
                        ? 'B6'
                        : availableRoutes.find(
                            route => route !== availableRoutes[0],
                        ) ?? ''

                    setRouteB(secondRoute)
                }
            } catch (err) {
                if (!cancelled) {
                    setError(
                        err instanceof Error
                            ? err.message
                            : 'Something went wrong while loading comparison data.',
                    )
                }
            } finally {
                if (!cancelled) {
                    setLoading(false)
                }
            }
        }

        loadData()

        return () => {
            cancelled = true
        }
    }, [])

    const first = useMemo(
        () => getRouteData(routeA, demand, performance),
        [routeA, demand, performance],
    )

    const second = useMemo(
        () => getRouteData(routeB, demand, performance),
        [routeB, demand, performance],
    )

    const canCompare =
        routeA !== routeB &&
        Boolean(first.performance) &&
        Boolean(second.performance)

    const firstMae = first.performance?.model_mae ?? 0
    const secondMae = second.performance?.model_mae ?? 0
    const maxMae = Math.max(firstMae, secondMae, 1)

    const firstBarWidth = (firstMae / maxMae) * 100
    const secondBarWidth = (secondMae / maxMae) * 100

    const betterRoute =
        firstMae < secondMae
            ? routeA
            : secondMae < firstMae
                ? routeB
                : ''

    const maeDifference = Math.abs(firstMae - secondMae)

    const betterRouteImprovement =
        betterRoute && Math.max(firstMae, secondMae) > 0
            ? (maeDifference / Math.max(firstMae, secondMae)) * 100
            : 0

    const renderRoute = (
        route: string,
        setRoute: (value: string) => void,
        data: RouteData,
        label: string,
    ) => {
        const improvement = data.performance
            ? getBaselineImprovement(
                data.performance.model_mae,
                data.performance.baseline_mae,
            )
            : null

        const modelLabel =
            data.performance?.selected_model || 'Selected model'

        const isRouteA = label === 'ROUTE A'

        return (
            <article
                className={`comparison-route-card ${isRouteA
                        ? 'comparison-route-card-a'
                        : 'comparison-route-card-b'
                    }`}
            >
                <div className="comparison-route-heading">
                    <div className="comparison-route-heading-label">
                        <span className="comparison-route-marker">
                            {isRouteA ? 'A' : 'B'}
                        </span>
                        <span>{label}</span>
                    </div>
                    <strong>{route || 'Select a route'}</strong>
                </div>

                <label className="comparison-select-label">
                    <span>Choose bus route</span>
                    <select
                        value={route}
                        onChange={event => setRoute(event.target.value)}
                        aria-label={`Select ${label.toLowerCase()} bus route`}
                    >
                        {demand.map(row => (
                            <option key={row.bus_route} value={row.bus_route}>
                                {row.bus_route}
                            </option>
                        ))}
                    </select>
                </label>

                <div className="comparison-demand-highlight">
                    <div>
                        <span>Average hourly passenger demand</span>
                        <small>
                            Average recorded passengers per hour across the
                            dataset period
                        </small>
                    </div>
                    <strong>
                        {formatNumber(data.demand?.total_passengers, 2)}
                    </strong>
                </div>

                <div className="comparison-metrics-title">
                    <span>Forecasting performance</span>
                </div>

                <div className="comparison-metrics-grid">
                    <div className="comparison-compact-metric comparison-model-metric">
                        <span>{modelLabel} MAE</span>
                        <strong>
                            {formatNumber(data.performance?.model_mae)}
                        </strong>
                        <small>Lower is better</small>
                    </div>

                    <div className="comparison-compact-metric comparison-baseline-metric">
                        <span>Baseline MAE</span>
                        <strong>
                            {formatNumber(data.performance?.baseline_mae)}
                        </strong>
                        <small>Reference error</small>
                    </div>

                    <div className="comparison-compact-metric">
                        <span>{modelLabel} WAPE</span>
                        <strong>
                            {data.performance
                                ? `${formatNumber(data.performance.model_wape_percent)}%`
                                : '—'}
                        </strong>
                        <small>Percentage error</small>
                    </div>

                    <div className="comparison-compact-metric comparison-improvement-metric">
                        <span>Improvement over baseline</span>
                        <strong
                            className={
                                improvement !== null && improvement >= 0
                                    ? 'comparison-positive'
                                    : 'comparison-negative'
                            }
                        >
                            {improvement === null
                                ? '—'
                                : `${formatNumber(improvement)}%`}
                        </strong>
                        <small>Based on MAE reduction</small>
                    </div>
                </div>

                <div className="comparison-records">
                    <span>Test-set records</span>
                    <strong>
                        {formatNumber(data.performance?.test_records, 0)}
                    </strong>
                </div>
            </article>
        )
    }

    if (loading) {
        return (
            <section id="route-comparison" className="route-comparison-section">
                <div className="comparison-header">
                    <h2>Route Comparison Explorer</h2>
                    <p>Loading route comparison data...</p>
                </div>
            </section>
        )
    }

    if (error) {
        return (
            <section id="route-comparison" className="route-comparison-section">
                <div className="comparison-header">
                    <h2>Route Comparison Explorer</h2>
                    <p className="comparison-error">{error}</p>
                </div>
            </section>
        )
    }

    return (
        <section id="route-comparison" className="route-comparison-section">
            <div className="comparison-header">
                <div>
                    <span className="comparison-eyebrow">ROUTE ANALYSIS</span>
                    <h2>Route Comparison Explorer</h2>
                    <p>
                        Compare passenger demand and forecasting performance
                        between two selected bus routes.
                    </p>
                </div>
            </div>

            {demand.length === 0 || performance.length === 0 ? (
                <p>No route comparison data is available.</p>
            ) : (
                <>
                    <div className="comparison-route-grid">
                        {renderRoute(routeA, setRouteA, first, 'ROUTE A')}
                        {renderRoute(routeB, setRouteB, second, 'ROUTE B')}
                    </div>

                    <div className="comparison-chart-section">
                        <div className="comparison-chart-heading">
                            <div>
                                <span className="comparison-chart-eyebrow">
                                    MODEL ACCURACY
                                </span>
                                <h3>Test-set forecasting MAE</h3>
                                <p>
                                    Compare the mean absolute error for the
                                    selected routes. A shorter bar indicates
                                    lower prediction error.
                                </p>
                            </div>
                            <span className="comparison-lower-better">
                                Lower is better
                            </span>
                        </div>

                        {canCompare ? (
                            <div className="comparison-bars">
                                <div className="comparison-bar-row">
                                    <div className="comparison-bar-label">
                                        <span>{routeA}</span>
                                        <strong>{formatNumber(firstMae)}</strong>
                                    </div>
                                    <div
                                        className="comparison-bar-track"
                                        role="img"
                                        aria-label={`${routeA} MAE ${formatNumber(firstMae)}`}
                                    >
                                        <div
                                            className="comparison-bar comparison-bar-a"
                                            style={{ width: `${firstBarWidth}%` }}
                                        />
                                    </div>
                                </div>

                                <div className="comparison-bar-row">
                                    <div className="comparison-bar-label">
                                        <span>{routeB}</span>
                                        <strong>{formatNumber(secondMae)}</strong>
                                    </div>
                                    <div
                                        className="comparison-bar-track"
                                        role="img"
                                        aria-label={`${routeB} MAE ${formatNumber(secondMae)}`}
                                    >
                                        <div
                                            className="comparison-bar comparison-bar-b"
                                            style={{ width: `${secondBarWidth}%` }}
                                        />
                                    </div>
                                </div>

                                <div className="comparison-chart-scale">
                                    <span>0</span>
                                    <span>{formatNumber(maxMae)}</span>
                                </div>
                            </div>
                        ) : (
                            <p className="comparison-placeholder">
                                Select two different routes with available
                                performance data to view the comparison.
                            </p>
                        )}
                    </div>

                    {canCompare && (
                        <div className="comparison-insight">
                            <div className="comparison-insight-icon">↗</div>
                            <div className="comparison-insight-content">
                                <span className="comparison-insight-label">
                                    COMPARISON INSIGHT
                                </span>

                                {betterRoute ? (
                                    <p>
                                        <strong>{betterRoute}</strong> has the
                                        lower test-set MAE by{' '}
                                        <strong>
                                            {formatNumber(maeDifference)}
                                        </strong>{' '}
                                        compared with the other selected route
                                        (
                                        <strong>
                                            {formatNumber(betterRouteImprovement)}%
                                        </strong>{' '}
                                        lower).
                                    </p>
                                ) : (
                                    <p>
                                        Both selected routes have the same
                                        test-set MAE.
                                    </p>
                                )}
                            </div>
                        </div>
                    )}
                </>
            )}
        </section>
    )
}

export default RouteComparison
