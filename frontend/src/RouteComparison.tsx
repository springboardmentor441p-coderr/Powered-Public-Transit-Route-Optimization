
import { useEffect, useMemo, useState } from 'react'
import './RouteComparison.css'

interface DemandRow {
    bus_route: string
    total_passengers: number
}

interface PerformanceRow {
    bus_route: string
    method: string
    prediction_count: number
    mae: number
    rmse: number
    wape_percent: number
    mean_error: number
    mae_improvement_vs_extra_trees_percent: number
}

interface RouteData {
    demand: DemandRow | undefined
    performance: PerformanceRow[]
}

const DEMAND_URL = '/data/route_demand_comparison.csv'
const PERFORMANCE_URL =
    '/data/evaluation_v2/comparison_by_route.csv'

const METHOD_ORDER = [
    'Extra Trees',
    'Latest Available Baseline',
    'Two-Week Same-Hour Baseline',
    'Availability-Aware Seasonal Average',
]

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

function getRouteData(
    route: string,
    demand: DemandRow[],
    performance: PerformanceRow[],
): RouteData {
    return {
        demand: demand.find(row => row.bus_route === route),
        performance: performance
            .filter(row => row.bus_route === route)
            .sort(
                (a, b) =>
                    METHOD_ORDER.indexOf(a.method) -
                    METHOD_ORDER.indexOf(b.method),
            ),
    }
}

function getMethodPerformance(
    rows: PerformanceRow[],
    method: string,
): PerformanceRow | undefined {
    return rows.find(row => row.method === method)
}

function getBestMethod(
    rows: PerformanceRow[],
): PerformanceRow | undefined {
    return rows.reduce<PerformanceRow | undefined>(
        (best, current) => {
            if (!Number.isFinite(current.mae)) {
                return best
            }

            return !best || current.mae < best.mae
                ? current
                : best
        },
        undefined,
    )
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

                const [demandResponse, performanceResponse] =
                    await Promise.all([
                        fetch(DEMAND_URL),
                        fetch(PERFORMANCE_URL),
                    ])

                if (!demandResponse.ok) {
                    throw new Error(
                        'Unable to load passenger demand comparison data.',
                    )
                }

                if (!performanceResponse.ok) {
                    throw new Error(
                        'Unable to load V2 route performance data. Check that comparison_by_route.csv exists in frontend/public/data/evaluation_v2/.',
                    )
                }

                const [demandText, performanceText] =
                    await Promise.all([
                        demandResponse.text(),
                        performanceResponse.text(),
                    ])

                const demandRows = parseCsv(demandText)
                    .map(row => ({
                        bus_route: row.bus_route,
                        total_passengers: Number(row.total_passengers),
                    }))
                    .filter(
                        row =>
                            row.bus_route &&
                            Number.isFinite(row.total_passengers),
                    )

                const performanceRows = parseCsv(performanceText)
                    .map(row => ({
                        bus_route: row.bus_route,
                        method: row.method,
                        prediction_count: Number(row.prediction_count),
                        mae: Number(row.mae),
                        rmse: Number(row.rmse),
                        wape_percent: Number(row.wape_percent),
                        mean_error: Number(row.mean_error),
                        mae_improvement_vs_extra_trees_percent: Number(
                            row.mae_improvement_vs_extra_trees_percent,
                        ),
                    }))
                    .filter(
                        row =>
                            row.bus_route &&
                            METHOD_ORDER.includes(row.method) &&
                            Number.isFinite(row.mae) &&
                            Number.isFinite(row.rmse) &&
                            Number.isFinite(row.wape_percent),
                    )

                if (cancelled) return

                const availableRoutes = demandRows
                    .map(row => row.bus_route)
                    .filter(route =>
                        performanceRows.some(
                            row => row.bus_route === route,
                        ),
                    )

                setDemand(demandRows)
                setPerformance(performanceRows)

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

                if (availableRoutes.length === 0) {
                    throw new Error(
                        'No routes have matching demand and V2 performance records.',
                    )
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
        METHOD_ORDER.every(
            method =>
                getMethodPerformance(first.performance, method) !== undefined &&
                getMethodPerformance(second.performance, method) !== undefined,
        )

    const chartMaxMae = Math.max(
        1,
        ...first.performance.map(row => row.mae),
        ...second.performance.map(row => row.mae),
    )

    const firstBestMethod = getBestMethod(first.performance)
    const secondBestMethod = getBestMethod(second.performance)

    const renderRoute = (
        route: string,
        setRoute: (value: string) => void,
        data: RouteData,
        label: string,
    ) => {
        const isRouteA = label === 'ROUTE A'

        return (
            <article
                className={`comparison-route-card ${
                    isRouteA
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
                            historical dataset period
                        </small>
                    </div>
                    <strong>
                        {formatNumber(data.demand?.total_passengers)}
                    </strong>
                </div>

                <div className="comparison-metrics-title">
                    <span>Forecasting performance by method</span>
                </div>

                <div className="comparison-method-table-wrapper">
                    <table className="comparison-method-table">
                        <thead>
                            <tr>
                                <th scope="col">Method</th>
                                <th scope="col">MAE</th>
                                <th scope="col">RMSE</th>
                                <th scope="col">WAPE</th>
                            </tr>
                        </thead>
                        <tbody>
                            {METHOD_ORDER.map(method => {
                                const result = getMethodPerformance(
                                    data.performance,
                                    method,
                                )

                                const bestMethod =
                                    getBestMethod(data.performance)

                                const isBest =
                                    result !== undefined &&
                                    result.method === bestMethod?.method

                                return (
                                    <tr
                                        key={method}
                                        className={
                                            isBest
                                                ? 'comparison-best-method'
                                                : ''
                                        }
                                    >
                                        <td>
                                            <span>{method}</span>
                                            {isBest && (
                                                <small className="comparison-best-label">
                                                    Lowest MAE
                                                </small>
                                            )}
                                        </td>
                                        <td>{formatNumber(result?.mae)}</td>
                                        <td>{formatNumber(result?.rmse)}</td>
                                        <td>
                                            {result
                                                ? `${formatNumber(result.wape_percent)}%`
                                                : '—'}
                                        </td>
                                    </tr>
                                )
                            })}
                        </tbody>
                    </table>
                </div>

                <div className="comparison-records">
                    <span>Test-set records per method</span>
                    <strong>
                        {formatNumber(
                            data.performance[0]?.prediction_count,
                            0,
                        )}
                    </strong>
                </div>
            </article>
        )
    }

    if (loading) {
        return (
            <section
                id="route-comparison"
                className="route-comparison-section"
            >
                <div className="comparison-header">
                    <h2>Route Comparison Explorer</h2>
                    <p>Loading route comparison data...</p>
                </div>
            </section>
        )
    }

    if (error) {
        return (
            <section
                id="route-comparison"
                className="route-comparison-section"
            >
                <div className="comparison-header">
                    <h2>Route Comparison Explorer</h2>
                    <p className="comparison-error">{error}</p>
                </div>
            </section>
        )
    }

    return (
        <section
            id="route-comparison"
            className="route-comparison-section"
        >
            <div className="comparison-header">
                <div>
                    <span className="comparison-eyebrow">
                        ROUTE ANALYSIS
                    </span>
                    <h2>Route Comparison Explorer</h2>
                    <p>
                        Compare historical passenger demand and four
                        forecasting methods between two selected bus routes.
                    </p>
                </div>
            </div>

            {demand.length === 0 || performance.length === 0 ? (
                <p>No route comparison data is available.</p>
            ) : (
                <>
                    <div className="comparison-route-grid">
                        {renderRoute(
                            routeA,
                            setRouteA,
                            first,
                            'ROUTE A',
                        )}
                        {renderRoute(
                            routeB,
                            setRouteB,
                            second,
                            'ROUTE B',
                        )}
                    </div>

                    <div className="comparison-chart-section">
                        <div className="comparison-chart-heading">
                            <div>
                                <span className="comparison-chart-eyebrow">
                                    MODEL ACCURACY
                                </span>
                                <h3>
                                    MAE comparison across forecasting methods
                                </h3>
                                <p>
                                    Each method is compared across both
                                    selected routes using the same test-set
                                    evaluation. Shorter bars indicate lower
                                    prediction error.
                                </p>
                            </div>
                            <span className="comparison-lower-better">
                                Lower is better
                            </span>
                        </div>

                        {canCompare ? (
                            <div className="comparison-method-chart">
                                {METHOD_ORDER.map(method => {
                                    const resultA = getMethodPerformance(
                                        first.performance,
                                        method,
                                    )
                                    const resultB = getMethodPerformance(
                                        second.performance,
                                        method,
                                    )

                                    if (!resultA || !resultB) return null

                                    return (
                                        <div
                                            className="comparison-method-chart-group"
                                            key={method}
                                        >
                                            <h4>{method}</h4>

                                            <div className="comparison-method-chart-row">
                                                <span>{routeA}</span>
                                                <div className="comparison-bar-track">
                                                    <div
                                                        className="comparison-bar comparison-bar-a"
                                                        style={{
                                                            width: `${
                                                                (resultA.mae /
                                                                    chartMaxMae) *
                                                                100
                                                            }%`,
                                                        }}
                                                    />
                                                </div>
                                                <strong>
                                                    {formatNumber(resultA.mae)}
                                                </strong>
                                            </div>

                                            <div className="comparison-method-chart-row">
                                                <span>{routeB}</span>
                                                <div className="comparison-bar-track">
                                                    <div
                                                        className="comparison-bar comparison-bar-b"
                                                        style={{
                                                            width: `${
                                                                (resultB.mae /
                                                                    chartMaxMae) *
                                                                100
                                                            }%`,
                                                        }}
                                                    />
                                                </div>
                                                <strong>
                                                    {formatNumber(resultB.mae)}
                                                </strong>
                                            </div>
                                        </div>
                                    )
                                })}

                                <div className="comparison-chart-scale">
                                    <span>0</span>
                                    <span>{formatNumber(chartMaxMae)}</span>
                                </div>

                                <div className="comparison-chart-legend">
                                    <span>
                                        <i className="comparison-legend-a" />
                                        {routeA}
                                    </span>
                                    <span>
                                        <i className="comparison-legend-b" />
                                        {routeB}
                                    </span>
                                </div>
                            </div>
                        ) : (
                            <p className="comparison-placeholder">
                                Select two different routes with all four
                                forecasting methods available.
                            </p>
                        )}
                    </div>

                    {canCompare && (
                        <div className="comparison-insight">
                            <div className="comparison-insight-icon">
                                ↗
                            </div>
                            <div className="comparison-insight-content">
                                <span className="comparison-insight-label">
                                    COMPARISON INSIGHT
                                </span>

                                <p>
                                    For <strong>{routeA}</strong>, the lowest
                                    MAE is achieved by{' '}
                                    <strong>
                                        {firstBestMethod?.method ?? '—'}
                                    </strong>{' '}
                                    (
                                    <strong>
                                        {formatNumber(firstBestMethod?.mae)}
                                    </strong>
                                    ). For <strong>{routeB}</strong>, the
                                    lowest MAE is achieved by{' '}
                                    <strong>
                                        {secondBestMethod?.method ?? '—'}
                                    </strong>{' '}
                                    (
                                    <strong>
                                        {formatNumber(secondBestMethod?.mae)}
                                    </strong>
                                    ).
                                </p>

                                <p className="comparison-insight-note">
                                    MAE and RMSE are measured in passenger
                                    counts. WAPE is expressed as a percentage.
                                    Lower values indicate lower prediction
                                    error.
                                </p>
                            </div>
                        </div>
                    )}
                </>
            )}
        </section>
    )
}

export default RouteComparison
