
import { useEffect, useMemo, useState } from 'react'
import {
    ResponsiveContainer,
    LineChart,
    Line,
    BarChart,
    Bar,
    CartesianGrid,
    XAxis,
    YAxis,
    Tooltip,
    Legend,
    ReferenceLine,
} from 'recharts'
import './ScenarioSimulation.css'

interface ScenarioSourceRow {
    bus_route: string
    service_hour: number
    day_type: string
    average_scheduled_trip_starts: number
    demand_index: number
    schedule_index: number
    relative_alignment_gap: number
}

interface ScenarioRow extends ScenarioSourceRow {
    adjustmentApplied: boolean
    adjustedScheduledTripStarts: number
    adjustedRouteAverageSchedule: number
    adjustedScheduleIndex: number
    adjustedAlignmentGap: number
}

type ScenarioRate = 0 | 5 | 10 | 15

const SCENARIO_RATES: ScenarioRate[] = [0, 5, 10, 15]
const HIGH_GAP_THRESHOLD = 40

function parseCsvLine(line: string): string[] {
    const values: string[] = []
    let current = ''
    let insideQuotes = false

    for (let i = 0; i < line.length; i += 1) {
        const character = line[i]

        if (character === '"') {
            if (insideQuotes && line[i + 1] === '"') {
                current += '"'
                i += 1
            } else {
                insideQuotes = !insideQuotes
            }
        } else if (character === ',' && !insideQuotes) {
            values.push(current)
            current = ''
        } else {
            current += character
        }
    }

    values.push(current)
    return values
}

function parseScenarioCsv(csv: string): ScenarioSourceRow[] {
    const lines = csv.trim().split(/\r?\n/)

    if (lines.length < 2) {
        return []
    }

    const headers = parseCsvLine(lines[0]).map(header =>
        header.trim().replace(/^"|"$/g, ''),
    )

    const requiredColumns = [
        'bus_route',
        'service_hour',
        'day_type',
        'average_scheduled_trip_starts',
        'demand_index',
        'schedule_index',
        'relative_alignment_gap',
    ]

    const missingColumns = requiredColumns.filter(
        column => !headers.includes(column),
    )

    if (missingColumns.length > 0) {
        throw new Error(
            `Scenario CSV is missing required columns: ${missingColumns.join(', ')}`,
        )
    }

    return lines.slice(1).filter(line => line.trim()).map(line => {
        const values = parseCsvLine(line)
        const record: Record<string, string> = {}

        headers.forEach((header, index) => {
            record[header] = (values[index] ?? '').trim()
        })

        return {
            bus_route: record.bus_route,
            service_hour: Number(record.service_hour),
            day_type: record.day_type,
            average_scheduled_trip_starts: Number(
                record.average_scheduled_trip_starts,
            ),
            demand_index: Number(record.demand_index),
            schedule_index: Number(record.schedule_index),
            relative_alignment_gap: Number(record.relative_alignment_gap),
        }
    }).filter(row =>
        row.bus_route &&
        row.day_type &&
        Number.isFinite(row.service_hour) &&
        Number.isFinite(row.average_scheduled_trip_starts) &&
        Number.isFinite(row.demand_index) &&
        Number.isFinite(row.schedule_index) &&
        Number.isFinite(row.relative_alignment_gap),
    )
}

function average(values: number[]): number {
    if (values.length === 0) return 0
    return values.reduce((total, value) => total + value, 0) / values.length
}

function meanAbsoluteGap(rows: ScenarioRow[], adjusted: boolean): number {
    return average(rows.map(row =>
        Math.abs(adjusted ? row.adjustedAlignmentGap : row.relative_alignment_gap),
    ))
}

function meanPositiveGap(rows: ScenarioRow[], adjusted: boolean): number {
    return average(rows.map(row =>
        Math.max(
            adjusted ? row.adjustedAlignmentGap : row.relative_alignment_gap,
            0,
        ),
    ))
}

function countPositiveGaps(rows: ScenarioRow[], adjusted: boolean): number {
    return rows.filter(row =>
        (adjusted ? row.adjustedAlignmentGap : row.relative_alignment_gap) > 0,
    ).length
}

function countHighGaps(rows: ScenarioRow[], adjusted: boolean): number {
    return rows.filter(row =>
        (adjusted ? row.adjustedAlignmentGap : row.relative_alignment_gap) >=
        HIGH_GAP_THRESHOLD,
    ).length
}

function formatNumber(value: number, digits = 2): string {
    return value.toLocaleString('en-US', {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
    })
}

function formatHour(hour: number): string {
    if (hour === 24) return '12 AM (+1)'
    if (hour > 24) return `${hour - 24}:00 (+1)`
    if (hour === 0) return '12 AM'
    if (hour < 12) return `${hour} AM`
    if (hour === 12) return '12 PM'
    return `${hour - 12} PM`
}

function ScenarioSimulation() {
    const [sourceRows, setSourceRows] = useState<ScenarioSourceRow[]>([])
    const [scenarioRate, setScenarioRate] = useState<ScenarioRate>(0)
    const [selectedRoute, setSelectedRoute] = useState('All routes')
    const [selectedDayType, setSelectedDayType] = useState('All day types')
    const [selectedHour, setSelectedHour] = useState('All hours')
    const [loading, setLoading] = useState(true)
    const [error, setError] = useState('')

    useEffect(() => {
        let active = true

        async function loadScenarioData() {
            try {
                setLoading(true)
                setError('')

                const response = await fetch(
                    '/data/relative_demand_schedule_analysis.csv',
                )

                if (!response.ok) {
                    throw new Error(
                        `Unable to load scenario data (HTTP ${response.status}).`,
                    )
                }

                const csv = await response.text()
                const parsedRows = parseScenarioCsv(csv)

                if (parsedRows.length === 0) {
                    throw new Error('The scenario CSV contains no valid records.')
                }

                if (active) {
                    setSourceRows(parsedRows)
                }
            } catch (err) {
                if (active) {
                    setError(
                        err instanceof Error
                            ? err.message
                            : 'An unexpected error occurred while loading scenario data.',
                    )
                }
            } finally {
                if (active) {
                    setLoading(false)
                }
            }
        }

        loadScenarioData()

        return () => {
            active = false
        }
    }, [])

    const routeOptions = useMemo(
        () => [...new Set(sourceRows.map(row => row.bus_route))].sort(),
        [sourceRows],
    )

    const dayTypeOptions = useMemo(
        () => [...new Set(sourceRows.map(row => row.day_type))].sort(),
        [sourceRows],
    )

    const hourOptions = useMemo(
        () => [...new Set(sourceRows.map(row => row.service_hour))]
            .sort((a, b) => a - b),
        [sourceRows],
    )

    /*
     * Reproduce the Python simulation methodology:
     *
     * 1. Select profiles where relative_alignment_gap >= 40.
     * 2. Increase their scheduled trip-start profile by the selected rate.
     * 3. Recalculate the average schedule separately for each route/day type.
     * 4. Normalize each adjusted schedule against that route/day-type average.
     * 5. Calculate the adjusted demand-schedule alignment gap.
     *
     * The source data is not modified.
     */
    const calculatedRows = useMemo<ScenarioRow[]>(() => {
        if (sourceRows.length === 0) return []

        const adjustedProfiles = sourceRows.map(row => {
            const adjustmentApplied =
                row.relative_alignment_gap >= HIGH_GAP_THRESHOLD

            const adjustedScheduledTripStarts =
                row.average_scheduled_trip_starts *
                (
                    1 +
                    (scenarioRate / 100) *
                    Number(adjustmentApplied)
                )

            return {
                ...row,
                adjustmentApplied,
                adjustedScheduledTripStarts,
                adjustedRouteAverageSchedule: 0,
                adjustedScheduleIndex: 0,
                adjustedAlignmentGap: 0,
            }
        })

        const scheduleGroups = new Map<string, number[]>()

        adjustedProfiles.forEach(row => {
            const groupKey = `${row.bus_route}::${row.day_type}`
            const values = scheduleGroups.get(groupKey) ?? []

            values.push(row.adjustedScheduledTripStarts)
            scheduleGroups.set(groupKey, values)
        })

        return adjustedProfiles.map(row => {
            const groupKey = `${row.bus_route}::${row.day_type}`
            const groupAverage = average(scheduleGroups.get(groupKey) ?? [])

            const adjustedScheduleIndex =
                groupAverage > 0
                    ? (row.adjustedScheduledTripStarts / groupAverage) * 100
                    : 0

            return {
                ...row,
                adjustedRouteAverageSchedule: groupAverage,
                adjustedScheduleIndex,
                adjustedAlignmentGap:
                    row.demand_index - adjustedScheduleIndex,
            }
        })
    }, [sourceRows, scenarioRate])

    // These headline metrics always use the complete source dataset.
    // The detail-table filters must not change the overall scenario results.
    const metrics = useMemo(() => {
        const rows = calculatedRows

        return {
            profileCount: rows.length,
            baselineMeanAbsoluteGap: meanAbsoluteGap(rows, false),
            adjustedMeanAbsoluteGap: meanAbsoluteGap(rows, true),
            baselineMeanPositiveGap: meanPositiveGap(rows, false),
            adjustedMeanPositiveGap: meanPositiveGap(rows, true),
            baselinePositiveGapProfiles: countPositiveGaps(rows, false),
            adjustedPositiveGapProfiles: countPositiveGaps(rows, true),
            baselineHighGapProfiles: countHighGaps(rows, false),
            adjustedHighGapProfiles: countHighGaps(rows, true),
            adjustedProfiles:
                scenarioRate === 0
                    ? 0
                    : rows.filter(row => row.adjustmentApplied).length,
        }
    }, [calculatedRows, scenarioRate])

    const routeImpact = useMemo(() => {
        const groups = new Map<string, ScenarioRow[]>()

        calculatedRows.forEach(row => {
            const rows = groups.get(row.bus_route) ?? []
            rows.push(row)
            groups.set(row.bus_route, rows)
        })

        return [...groups.entries()]
            .map(([route, rows]) => ({
                route,
                baselineGap: meanAbsoluteGap(rows, false),
                adjustedGap: meanAbsoluteGap(rows, true),
            }))
            .sort((a, b) => a.route.localeCompare(b.route))
    }, [calculatedRows])

    const dayTypeImpact = useMemo(() => {
        const groups = new Map<string, ScenarioRow[]>()

        calculatedRows.forEach(row => {
            const rows = groups.get(row.day_type) ?? []
            rows.push(row)
            groups.set(row.day_type, rows)
        })

        return [...groups.entries()].map(([dayType, rows]) => ({
            dayType,
            baselineGap: meanAbsoluteGap(rows, false),
            adjustedGap: meanAbsoluteGap(rows, true),
        }))
    }, [calculatedRows])

    const hourlyImpact = useMemo(() => {
        const groups = new Map<number, ScenarioRow[]>()

        calculatedRows.forEach(row => {
            const rows = groups.get(row.service_hour) ?? []
            rows.push(row)
            groups.set(row.service_hour, rows)
        })

        return [...groups.entries()]
            .map(([hour, rows]) => ({
                hour,
                hourLabel: formatHour(hour),
                baselineGap: average(
                    rows.map(row => row.relative_alignment_gap),
                ),
                adjustedGap: average(
                    rows.map(row => row.adjustedAlignmentGap),
                ),
            }))
            .sort((a, b) => a.hour - b.hour)
    }, [calculatedRows])

    const filteredRows = useMemo(() => {
        return calculatedRows
            .filter(row =>
                selectedRoute === 'All routes' ||
                row.bus_route === selectedRoute,
            )
            .filter(row =>
                selectedDayType === 'All day types' ||
                row.day_type === selectedDayType,
            )
            .filter(row =>
                selectedHour === 'All hours' ||
                row.service_hour === Number(selectedHour),
            )
            .sort((a, b) =>
                a.bus_route.localeCompare(b.bus_route) ||
                a.service_hour - b.service_hour ||
                a.day_type.localeCompare(b.day_type),
            )
    }, [
        calculatedRows,
        selectedRoute,
        selectedDayType,
        selectedHour,
    ])

    const absoluteGapChange =
        metrics.baselineMeanAbsoluteGap - metrics.adjustedMeanAbsoluteGap

    const highGapReduction =
        metrics.baselineHighGapProfiles - metrics.adjustedHighGapProfiles

    const absoluteGapImprovement =
        metrics.baselineMeanAbsoluteGap > 0
            ? (
                absoluteGapChange /
                metrics.baselineMeanAbsoluteGap
            ) * 100
            : 0

    if (loading) {
        return (
            <section id="scenario-simulation" className="analytics-panel scenario-panel">
                <div className="scenario-loading">
                    <div className="scenario-loader" />
                    <p>Loading schedule scenario profiles...</p>
                </div>
            </section>
        )
    }

    if (error) {
        return (
            <section id="scenario-simulation" className="analytics-panel scenario-panel">
                <div className="scenario-error">
                    <h3>Scenario simulation unavailable</h3>
                    <p>{error}</p>
                    <p>
                        Confirm that
                        {' '}
                        <code>frontend/public/data/relative_demand_schedule_analysis.csv</code>
                        {' '}
                        exists and is accessible.
                    </p>
                </div>
            </section>
        )
    }

    return (
        <section id="scenario-simulation" className="analytics-panel scenario-panel">
            <div className="scenario-heading">
                <div>
                    <span className="scenario-eyebrow">WHAT-IF ANALYSIS</span>
                    <h2>Scenario Simulation</h2>
                    <p className="scenario-subtitle">
                        Explore how hypothetical schedule adjustments influence
                        normalized demand–schedule alignment across routes and
                        service periods.
                    </p>
                </div>

                <div className="scenario-record-indicator">
                    <span className="scenario-indicator-dot" />
                    {metrics.profileCount.toLocaleString('en-US')} source profiles
                </div>
            </div>

            <div className="scenario-control-card">
                <div className="scenario-control-copy">
                    <h3>Schedule adjustment level</h3>
                    <p>
                        Select a hypothetical increase for profiles whose
                        original alignment gap is at least {HIGH_GAP_THRESHOLD}.
                    </p>
                </div>

                <div
                    className="scenario-rate-options"
                    role="group"
                    aria-label="Schedule adjustment percentage"
                >
                    {SCENARIO_RATES.map(rate => (
                        <button
                            key={rate}
                            type="button"
                            className={`scenario-rate-button ${scenarioRate === rate ? 'active' : ''
                                }`}
                            aria-pressed={scenarioRate === rate}
                            onClick={() => setScenarioRate(rate)}
                        >
                            <strong>{rate}%</strong>
                            <span>
                                {rate === 0 ? 'Baseline' : 'Adjustment'}
                            </span>
                        </button>
                    ))}
                </div>

                <div className="scenario-selection-note">
                    <span className="scenario-note-icon">i</span>
                    {scenarioRate === 0
                        ? 'Baseline selected. No schedule adjustment is applied.'
                        : `${scenarioRate}% increase is applied only to profiles meeting the original high-gap threshold.`}
                </div>
            </div>

            <div className="scenario-section-heading">
                <div>
                    <h3>Overall scenario impact</h3>
                    <p>Metrics are recalculated from all source profiles.</p>
                </div>
                <span className="scenario-live-label">LIVE CALCULATION</span>
            </div>

            <div className="scenario-metric-grid">
                <article className="scenario-metric-card">
                    <span className="scenario-metric-label">
                        Mean absolute gap
                    </span>
                    <strong className="scenario-metric-value">
                        {formatNumber(metrics.adjustedMeanAbsoluteGap)}
                    </strong>
                    <span className={`scenario-metric-change ${absoluteGapChange >= 0 ? 'positive' : 'negative'
                        }`}>
                        {absoluteGapChange >= 0 ? '↓' : '↑'}
                        {' '}
                        {formatNumber(Math.abs(absoluteGapChange))}
                        {' '}
                        vs baseline
                    </span>
                    <span className="scenario-metric-context">
                        Baseline: {formatNumber(metrics.baselineMeanAbsoluteGap)}
                    </span>
                </article>

                <article className="scenario-metric-card">
                    <span className="scenario-metric-label">
                        Mean positive gap
                    </span>
                    <strong className="scenario-metric-value">
                        {formatNumber(metrics.adjustedMeanPositiveGap)}
                    </strong>
                    <span className="scenario-metric-context">
                        Baseline: {formatNumber(metrics.baselineMeanPositiveGap)}
                    </span>
                    <span className="scenario-metric-description">
                        Average of positive alignment gaps, with zero used for
                        non-positive profiles.
                    </span>
                </article>

                <article className="scenario-metric-card">
                    <span className="scenario-metric-label">
                        High-gap profiles
                    </span>
                    <strong className="scenario-metric-value">
                        {metrics.adjustedHighGapProfiles.toLocaleString('en-US')}
                    </strong>
                    <span className={`scenario-metric-change ${highGapReduction >= 0 ? 'positive' : 'negative'
                        }`}>
                        {highGapReduction >= 0 ? '↓' : '↑'}
                        {' '}
                        {Math.abs(highGapReduction).toLocaleString('en-US')}
                        {' '}
                        vs baseline
                    </span>
                    <span className="scenario-metric-context">
                        Baseline: {metrics.baselineHighGapProfiles}
                        {' '}· Threshold: ≥ {HIGH_GAP_THRESHOLD}
                    </span>
                </article>

                <article className="scenario-metric-card">
                    <span className="scenario-metric-label">
                        Adjusted profiles
                    </span>
                    <strong className="scenario-metric-value">
                        {metrics.adjustedProfiles.toLocaleString('en-US')}
                    </strong>
                    <span className="scenario-metric-context">
                        {scenarioRate}% selected adjustment
                    </span>
                    <span className="scenario-metric-description">
                        Selected route/hour/day-type profile records, not
                        distinct clock hours.
                    </span>
                </article>
            </div>

            <div className="scenario-insight-strip">
                <div className="scenario-insight-symbol">↗</div>
                <div>
                    <strong>
                        {scenarioRate === 0
                            ? 'Baseline reference scenario'
                            : `${formatNumber(absoluteGapImprovement)}% change in mean absolute gap`}
                    </strong>
                    <p>
                        {scenarioRate === 0
                            ? 'The original normalized schedule profile is used as the comparison reference.'
                            : `The mean absolute gap changes by ${formatNumber(Math.abs(absoluteGapChange))} points compared with the baseline. This is a profile-level simulation result, not a measured operational outcome.`}
                    </p>
                </div>
            </div>

            <div className="scenario-section-heading">
                <div>
                    <h3>Route-level impact</h3>
                    <p>
                        Compare mean absolute alignment gaps before and after
                        the selected scenario.
                    </p>
                </div>
            </div>

            <div className="scenario-chart-card">
                <div className="scenario-chart-title">
                    <h4>Mean absolute gap by route</h4>
                    <span>Lower values indicate closer normalized alignment</span>
                </div>

                <div className="scenario-chart">
                    <ResponsiveContainer width="100%" height="100%">
                        <BarChart
                            data={routeImpact}
                            margin={{ top: 12, right: 18, left: 0, bottom: 8 }}
                        >
                            <CartesianGrid
                                strokeDasharray="3 3"
                                vertical={false}
                                stroke="rgba(148, 163, 184, 0.14)"
                            />
                            <XAxis
                                dataKey="route"
                                tick={{ fill: '#aebbd0', fontSize: 12 }}
                                axisLine={false}
                                tickLine={false}
                            />
                            <YAxis
                                tick={{ fill: '#aebbd0', fontSize: 11 }}
                                axisLine={false}
                                tickLine={false}
                            />
                            <Tooltip
                                formatter={(value) => [
                                    formatNumber(Number(value)),
                                    'Mean absolute gap',
                                ]}
                                contentStyle={{
                                    background: '#111b30',
                                    border: '1px solid rgba(148,163,184,.2)',
                                    borderRadius: 10,
                                    color: '#fff',
                                }}
                            />
                            <Legend />
                            <Bar
                                dataKey="baselineGap"
                                name="Baseline"
                                fill="#8290a8"
                                radius={[5, 5, 0, 0]}
                            />
                            <Bar
                                dataKey="adjustedGap"
                                name="Adjusted scenario"
                                fill="#35c6d8"
                                radius={[5, 5, 0, 0]}
                            />
                        </BarChart>
                    </ResponsiveContainer>
                </div>
            </div>

            <div className="scenario-chart-grid">
                <div className="scenario-chart-card">
                    <div className="scenario-chart-title">
                        <h4>Impact by day type</h4>
                        <span>Mean absolute gap</span>
                    </div>

                    <div className="scenario-chart scenario-chart-small">
                        <ResponsiveContainer width="100%" height="100%">
                            <BarChart
                                data={dayTypeImpact}
                                margin={{ top: 12, right: 12, left: -12, bottom: 4 }}
                            >
                                <CartesianGrid
                                    strokeDasharray="3 3"
                                    vertical={false}
                                    stroke="rgba(148, 163, 184, 0.14)"
                                />
                                <XAxis
                                    dataKey="dayType"
                                    tick={{ fill: '#aebbd0', fontSize: 11 }}
                                    axisLine={false}
                                    tickLine={false}
                                />
                                <YAxis
                                    tick={{ fill: '#aebbd0', fontSize: 10 }}
                                    axisLine={false}
                                    tickLine={false}
                                />
                                <Tooltip
                                    formatter={(value) => formatNumber(Number(value))}
                                    contentStyle={{
                                        background: '#111b30',
                                        border: '1px solid rgba(148,163,184,.2)',
                                        borderRadius: 10,
                                        color: '#fff',
                                    }}
                                />
                                <Legend />
                                <Bar
                                    dataKey="baselineGap"
                                    name="Baseline"
                                    fill="#8290a8"
                                    radius={[5, 5, 0, 0]}
                                />
                                <Bar
                                    dataKey="adjustedGap"
                                    name="Adjusted"
                                    fill="#35c6d8"
                                    radius={[5, 5, 0, 0]}
                                />
                            </BarChart>
                        </ResponsiveContainer>
                    </div>
                </div>

                <div className="scenario-chart-card">
                    <div className="scenario-chart-title">
                        <h4>Hourly alignment profile</h4>
                        <span>Average signed gap</span>
                    </div>

                    <div className="scenario-chart scenario-chart-small">
                        <ResponsiveContainer width="100%" height="100%">
                            <LineChart
                                data={hourlyImpact}
                                margin={{ top: 12, right: 12, left: -12, bottom: 4 }}
                            >
                                <CartesianGrid
                                    strokeDasharray="3 3"
                                    vertical={false}
                                    stroke="rgba(148, 163, 184, 0.14)"
                                />
                                <XAxis
                                    dataKey="hourLabel"
                                    tick={{ fill: '#aebbd0', fontSize: 10 }}
                                    axisLine={false}
                                    tickLine={false}
                                    interval="preserveStartEnd"
                                />
                                <YAxis
                                    tick={{ fill: '#aebbd0', fontSize: 10 }}
                                    axisLine={false}
                                    tickLine={false}
                                />
                                <ReferenceLine
                                    y={0}
                                    stroke="rgba(203,213,225,.55)"
                                    strokeDasharray="4 4"
                                />
                                <Tooltip
                                    formatter={(value) => formatNumber(Number(value))}
                                    contentStyle={{
                                        background: '#111b30',
                                        border: '1px solid rgba(148,163,184,.2)',
                                        borderRadius: 10,
                                        color: '#fff',
                                    }}
                                />
                                <Legend />
                                <Line
                                    type="monotone"
                                    dataKey="baselineGap"
                                    name="Baseline"
                                    stroke="#8290a8"
                                    strokeWidth={2}
                                    dot={false}
                                />
                                <Line
                                    type="monotone"
                                    dataKey="adjustedGap"
                                    name="Adjusted"
                                    stroke="#35c6d8"
                                    strokeWidth={2.5}
                                    dot={false}
                                    activeDot={{ r: 4 }}
                                />
                            </LineChart>
                        </ResponsiveContainer>
                    </div>
                </div>
            </div>

            <div className="scenario-section-heading scenario-detail-heading">
                <div>
                    <h3>Detailed scenario results</h3>
                    <p>
                        Explore the calculated result for individual
                        route/hour/day-type profiles.
                    </p>
                </div>
                <span className="scenario-result-count">
                    {filteredRows.length.toLocaleString('en-US')} records
                </span>
            </div>

            <div className="scenario-filter-panel">
                <label>
                    <span>Route</span>
                    <select
                        value={selectedRoute}
                        onChange={event => setSelectedRoute(event.target.value)}
                    >
                        <option>All routes</option>
                        {routeOptions.map(route => (
                            <option key={route} value={route}>{route}</option>
                        ))}
                    </select>
                </label>

                <label>
                    <span>Day type</span>
                    <select
                        value={selectedDayType}
                        onChange={event => setSelectedDayType(event.target.value)}
                    >
                        <option>All day types</option>
                        {dayTypeOptions.map(dayType => (
                            <option key={dayType} value={dayType}>{dayType}</option>
                        ))}
                    </select>
                </label>

                <label>
                    <span>Service hour</span>
                    <select
                        value={selectedHour}
                        onChange={event => setSelectedHour(event.target.value)}
                    >
                        <option>All hours</option>
                        {hourOptions.map(hour => (
                            <option key={hour} value={hour}>
                                {formatHour(hour)}
                            </option>
                        ))}
                    </select>
                </label>

                <button
                    type="button"
                    className="scenario-reset-button"
                    onClick={() => {
                        setSelectedRoute('All routes')
                        setSelectedDayType('All day types')
                        setSelectedHour('All hours')
                    }}
                >
                    Reset filters
                </button>
            </div>

            <div className="scenario-table-wrap">
                <table className="scenario-table">
                    <thead>
                        <tr>
                            <th>Route</th>
                            <th>Service hour</th>
                            <th>Day type</th>
                            <th>Demand index</th>
                            <th>Original schedule index</th>
                            <th>Adjusted schedule index</th>
                            <th>Original gap</th>
                            <th>Adjusted gap</th>
                            <th>Adjustment</th>
                        </tr>
                    </thead>
                    <tbody>
                        {filteredRows.map((row, index) => (
                            <tr
                                key={`${row.bus_route}-${row.service_hour}-${row.day_type}-${index}`}
                            >
                                <td className="scenario-route-cell">
                                    {row.bus_route}
                                </td>
                                <td>{formatHour(row.service_hour)}</td>
                                <td>{row.day_type}</td>
                                <td>{formatNumber(row.demand_index)}</td>
                                <td>{formatNumber(row.schedule_index)}</td>
                                <td>{formatNumber(row.adjustedScheduleIndex)}</td>
                                <td>{formatNumber(row.relative_alignment_gap)}</td>
                                <td className={
                                    row.adjustedAlignmentGap <
                                        row.relative_alignment_gap
                                        ? 'scenario-improved-cell'
                                        : row.adjustedAlignmentGap >
                                            row.relative_alignment_gap
                                            ? 'scenario-worsened-cell'
                                            : ''
                                }>
                                    {formatNumber(row.adjustedAlignmentGap)}
                                </td>
                                <td>
                                    {row.adjustmentApplied && scenarioRate > 0 ? (
                                        <span className="scenario-status adjusted">
                                            Adjusted
                                        </span>
                                    ) : (
                                        <span className="scenario-status unchanged">
                                            Unchanged
                                        </span>
                                    )}
                                </td>
                            </tr>
                        ))}

                        {filteredRows.length === 0 && (
                            <tr>
                                <td colSpan={9} className="scenario-empty-cell">
                                    No profiles match the selected filters.
                                </td>
                            </tr>
                        )}
                    </tbody>
                </table>
            </div>

            <div className="scenario-methodology">
                <div className="scenario-methodology-heading">
                    <span className="scenario-methodology-icon">i</span>
                    <div>
                        <h3>Methodology and interpretation</h3>
                        <p>How this hypothetical simulation is calculated</p>
                    </div>
                </div>

                <div className="scenario-methodology-content">
                    <p>
                        The simulation uses the normalized route/hour/day-type
                        profiles in the source dataset. Profiles with an original
                        relative alignment gap of at least {HIGH_GAP_THRESHOLD}
                        are selected for the hypothetical schedule adjustment.
                        Their average scheduled trip-start values are multiplied
                        by the selected adjustment factor.
                    </p>

                    <p>
                        After adjustment, the average schedule is recalculated
                        independently for each route and day type. Each adjusted
                        profile is then normalized against that group average.
                        The adjusted alignment gap is calculated as the demand
                        index minus the adjusted schedule index.
                    </p>

                    <p>
                        Mean absolute gap, mean positive gap, positive-gap
                        profiles, and high-gap profiles are recalculated from
                        the complete set of source profiles. The detail filters
                        affect only the table, not the overall metrics or charts.
                    </p>

                    <div className="scenario-limitation">
                        <strong>Important limitation</strong>
                        <p>
                            This is a hypothetical normalized-profile schedule
                            simulation. It does not establish actual bus
                            capacity, passenger occupancy, operational
                            feasibility, completed trips, or real-world service
                            improvement. The adjusted values should not be
                            interpreted as actual bus deployments or confirmed
                            operational outcomes.
                        </p>
                    </div>
                </div>
            </div>
        </section>
    )
}

export default ScenarioSimulation
