
import ScenarioSimulation from './ScenarioSimulation'
import { useEffect, useMemo, useState } from 'react'
import {
    ResponsiveContainer, LineChart, Line, AreaChart, Area, BarChart, Bar,
    PieChart, Pie, Cell, CartesianGrid, XAxis, YAxis, Tooltip, Legend,
    ReferenceLine,
} from 'recharts'
import './Analytics.css'

type CsvRow = Record<string, string>

export interface ExecutiveModelMetrics {
    testMae: number
    baselineMae: number
    maeImprovement: number
    wape: number
}

interface AnalyticsProps {
    onModelMetricsChange?: (metrics: ExecutiveModelMetrics | null) => void
}

interface AnalyticsData {
    hourly: CsvRow[]
    weekday: CsvRow[]
    weekend: CsvRow[]
    monthly: CsvRow[]
    routes: CsvRow[]
    modelComparison: CsvRow[]
    routePerformance: CsvRow[]
    bottlenecks: CsvRow[]
    serviceAlignment: CsvRow[]
}

interface BottleneckRow {
    [key: string]: string | number

    Route: string
    Priority: string
    'From Stop': string
    'To Stop': string
    'Overall Weighted Average Speed (mph)': string
    Total_Trip_Count: string
    Total_Records: string
    Hours_Analyzed: string

    priority: number
    speed: number
    tripCount: number
    recordCount: number
    hoursAnalysed: number
}

const files = {
    hourly: 'hourly_demand_patterns.csv',
    weekday: 'weekday_demand_patterns.csv',
    weekend: 'weekday_weekend_comparison.csv',
    monthly: 'monthly_demand_patterns.csv',
    routes: 'route_demand_comparison.csv',
    modelComparison: 'evaluation_v2/overall_common_rows.csv',
    routePerformance: 'evaluation_v2/comparison_by_route.csv',
    bottlenecks: 'final_bottleneck_ranking.csv',
    serviceAlignment: 'analysis_v2/demand_schedule_comparison_v2.csv',
}

const chartColors = {
    blue: '#8B9CFF',
    cyan: '#72D6E8',
    teal: '#78DCC0',
    violet: '#B7A0F5',
    amber: '#F2C879',
    pink: '#E8A0C1',
    orange: '#E9A17B',
    lime: '#B7D78A',
    grid: 'rgba(174, 193, 220, 0.12)',
    axis: '#AFC1D5',
}

const palette = [
    chartColors.cyan,
    chartColors.violet,
    chartColors.teal,
    chartColors.amber,
    chartColors.blue,
    chartColors.pink,
    chartColors.orange,
    chartColors.lime,
]

const methodColors: Record<string, string> = {
    'Extra Trees': chartColors.teal,
    'Latest Available Baseline': chartColors.orange,
    'Two-Week Same-Hour Baseline': chartColors.blue,
    'Availability-Aware Seasonal Average': chartColors.violet,
}

const axisTick = {
    fill: chartColors.axis,
    fontSize: 11,
    fontFamily: 'Inter, sans-serif',
}

const tooltipStyle = {
    backgroundColor: '#14263D',
    border: '1px solid rgba(139, 156, 255, 0.28)',
    borderRadius: '12px',
    color: '#F1F5FC',
    padding: '10px 14px',
    boxShadow: '0 10px 28px rgba(0, 0, 0, 0.24)',
}

const legendStyle = {
    color: '#D5E1F0',
    fontSize: 11,
    paddingTop: '12px',
}

const weekdayOrder = [
    'Monday', 'Tuesday', 'Wednesday', 'Thursday',
    'Friday', 'Saturday', 'Sunday',
]

const methodOrder = [
    'Extra Trees',
    'Latest Available Baseline',
    'Two-Week Same-Hour Baseline',
    'Availability-Aware Seasonal Average',
]

const routeChartKeys: Record<string, string> = {
    'Extra Trees': 'extraTreesMae',
    'Latest Available Baseline': 'latestAvailableMae',
    'Two-Week Same-Hour Baseline': 'twoWeekMae',
    'Availability-Aware Seasonal Average': 'seasonalAverageMae',
}

const serviceRoutes = [
    'B6', 'BX12+', 'M101', 'M15', 'M15+', 'Q27', 'Q44+', 'Q58',
]

const serviceDayTypes = ['Weekday', 'Weekend']

function parseCsv(text: string): CsvRow[] {
    const lines = text.trim().split(/\r?\n/)
    if (lines.length < 2) return []

    const splitLine = (line: string) =>
        line.match(/(".*?"|[^,]+)(?=,|$)/g)?.map(
            value => value.replace(/^"|"$/g, '').replace(/""/g, '"'),
        ) ?? []

    const headers = splitLine(lines[0])

    return lines.slice(1).filter(Boolean).map(line => {
        const values = splitLine(line)
        return Object.fromEntries(
            headers.map((header, index) => [header, values[index] ?? '']),
        )
    })
}

function number(value: string | number | undefined): number {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : 0
}

function metric(value: string | undefined, digits = 2): string {
    return number(value).toFixed(digits)
}

function normalizeDayType(row: CsvRow): 'Weekday' | 'Weekend' {
    const rawValue = (
        row.is_weekend ??
        row.day_type ??
        row.period ??
        row.day_category ??
        ''
    ).trim().toLowerCase()

    return ['true', '1', 'yes', 'y', 'weekend', 'weekends'].includes(rawValue)
        ? 'Weekend'
        : 'Weekday'
}

function Analytics({ onModelMetricsChange }: AnalyticsProps) {
    const [data, setData] = useState<AnalyticsData | null>(null)
    const [error, setError] = useState('')

    const [selectedServiceRoute, setSelectedServiceRoute] =
        useState('All routes')
    const [selectedServiceDayType, setSelectedServiceDayType] =
        useState('All day types')
    const [selectedServiceHour, setSelectedServiceHour] =
        useState('All hours')

    const [selectedBottleneckRoute, setSelectedBottleneckRoute] =
        useState('All routes')
    const [bottleneckSort, setBottleneckSort] =
        useState('priority')

    useEffect(() => {
        let active = true

        async function loadAnalytics() {
            try {
                const results = await Promise.all(
                    Object.entries(files).map(async ([key, filename]) => {
                        const response = await fetch(`/data/${filename}`)

                        if (!response.ok) {
                            throw new Error(`Could not load ${filename}`)
                        }

                        return [key, parseCsv(await response.text())] as const
                    }),
                )

                if (!active) return

                const loaded = Object.fromEntries(results) as unknown as AnalyticsData

                loaded.monthly.sort(
                    (a, b) =>
                        new Date(`${a.month_name} 1`).getTime() -
                        new Date(`${b.month_name} 1`).getTime(),
                )

                setData(loaded)
            } catch (err) {
                if (active) {
                    setError(
                        err instanceof Error
                            ? err.message
                            : 'Could not load analytics data.',
                    )
                }
            }
        }

        loadAnalytics()
        return () => { active = false }
    }, [])

    const extraTrees = data?.modelComparison.find(
        row => row.method === 'Extra Trees',
    )

    const baseline = data?.modelComparison.find(
        row => row.method === 'Latest Available Baseline',
    )

    const bestOverall = data?.modelComparison.reduce<CsvRow | undefined>(
        (best, row) =>
            !best || number(row.mae) < number(best.mae) ? row : best,
        undefined,
    )

    useEffect(() => {
        if (!data || !onModelMetricsChange) return

        const model = data.modelComparison.find(
            row => row.method === 'Extra Trees',
        )
        const baselineModel = data.modelComparison.find(
            row => row.method === 'Latest Available Baseline',
        )

        if (!model || !baselineModel || number(baselineModel.mae) <= 0) {
            onModelMetricsChange(null)
            return
        }

        const baselineMae = number(baselineModel.mae)
        const testMae = number(model.mae)

        onModelMetricsChange({
            testMae,
            baselineMae,
            maeImprovement: ((baselineMae - testMae) / baselineMae) * 100,
            wape: number(model.wape_percent),
        })
    }, [data, onModelMetricsChange])

    // Bottleneck calculations are kept above the loading/error returns
    // so React hooks always execute in the same order.
    const bottleneckRecords = useMemo<BottleneckRow[]>(() => {
        if (!data) return []

        return data.bottlenecks
            .map(row => ({
                ...row,

                // Preserve the original CSV fields explicitly.
                Route: row.Route ?? '',
                Priority: row.Priority ?? '',
                'From Stop': row['From Stop'] ?? '',
                'To Stop': row['To Stop'] ?? '',
                'Overall Weighted Average Speed (mph)':
                    row['Overall Weighted Average Speed (mph)'] ?? '',
                Total_Trip_Count: row.Total_Trip_Count ?? '',
                Total_Records: row.Total_Records ?? '',
                Hours_Analyzed: row.Hours_Analyzed ?? '',

                // Parsed numeric values for calculations and sorting.
                priority: number(row.Priority),
                speed: number(row['Overall Weighted Average Speed (mph)']),
                tripCount: number(row.Total_Trip_Count),
                recordCount: number(row.Total_Records),
                hoursAnalysed: number(row.Hours_Analyzed),
            }))
            .filter(row => Boolean(row.Route) && row.speed > 0)
    }, [data])

    const bottleneckSummary = useMemo(() => {
        const routes = new Set(bottleneckRecords.map(row => row.Route))
        const slowest = [...bottleneckRecords].sort(
            (a, b) => a.speed - b.speed,
        )[0]

        return {
            segmentCount: bottleneckRecords.length,
            routeCount: routes.size,
            minimumSpeed: slowest?.speed ?? 0,
            averageSpeed: bottleneckRecords.length
                ? bottleneckRecords.reduce((sum, row) => sum + row.speed, 0) /
                bottleneckRecords.length
                : 0,
            slowest,
        }
    }, [bottleneckRecords])

    const bottleneckRouteChart = useMemo(() => {
        const grouped = new Map<string, number>()

        bottleneckRecords.forEach(row => {
            grouped.set(row.Route, (grouped.get(row.Route) ?? 0) + 1)
        })

        return [...grouped.entries()]
            .map(([route, segments]) => ({ route, segments }))
            .sort((a, b) => b.segments - a.segments)
    }, [bottleneckRecords])

    const bottleneckRows = useMemo(() => {
        const filtered = bottleneckRecords.filter(
            row =>
                selectedBottleneckRoute === 'All routes' ||
                row.Route === selectedBottleneckRoute,
        )

        return [...filtered].sort((a, b) => {
            if (bottleneckSort === 'speed') return a.speed - b.speed
            if (bottleneckSort === 'trips') return b.tripCount - a.tripCount
            return a.priority - b.priority
        })
    }, [bottleneckRecords, selectedBottleneckRoute, bottleneckSort])

    const bottleneckSpeedChart = useMemo(
        () =>
            [...bottleneckRows]
                .sort((a, b) => a.speed - b.speed)
                .map(row => ({
                    ...row,
                    segmentLabel: `${row.Route} · ${row['From Stop']} → ${row['To Stop']}`,
                })),
        [bottleneckRows],
    )

    const filteredServiceRows = useMemo(() => {
        if (!data) return []

        return data.serviceAlignment.filter(row => {
            const routeMatches =
                selectedServiceRoute === 'All routes' ||
                row.bus_route === selectedServiceRoute
            const dayTypeMatches =
                selectedServiceDayType === 'All day types' ||
                row.day_type === selectedServiceDayType
            const hourMatches =
                selectedServiceHour === 'All hours' ||
                number(row.service_hour) === Number(selectedServiceHour)

            return routeMatches && dayTypeMatches && hourMatches
        })
    }, [
        data,
        selectedServiceRoute,
        selectedServiceDayType,
        selectedServiceHour,
    ])

    const serviceSummary = useMemo(() => {
        const rows = filteredServiceRows
        const count = rows.length

        if (!count) {
            return {
                count: 0,
                matched: 0,
                averageDemand: 0,
                averageScheduledStarts: 0,
                averageGap: 0,
            }
        }

        return {
            count,
            matched: rows.filter(row => row.match_status === 'Matched').length,
            averageDemand: rows.reduce(
                (sum, row) => sum + number(row.average_actual_passengers), 0,
            ) / count,
            averageScheduledStarts: rows.reduce(
                (sum, row) => sum + number(row.average_scheduled_trip_starts), 0,
            ) / count,
            averageGap: rows.reduce(
                (sum, row) => sum + number(row.relative_alignment_gap), 0,
            ) / count,
        }
    }, [filteredServiceRows])

    const serviceHourlyChart = useMemo(() => {
        const grouped = new Map<number, {
            hour: number
            demand: number
            scheduledStarts: number
            demandIndex: number
            scheduleIndex: number
            gap: number
            count: number
        }>()

        filteredServiceRows.forEach(row => {
            const hour = number(row.service_hour)
            const entry = grouped.get(hour) ?? {
                hour,
                demand: 0,
                scheduledStarts: 0,
                demandIndex: 0,
                scheduleIndex: 0,
                gap: 0,
                count: 0,
            }

            entry.demand += number(row.average_actual_passengers)
            entry.scheduledStarts += number(row.average_scheduled_trip_starts)
            entry.demandIndex += number(row.relative_demand_index)
            entry.scheduleIndex += number(row.relative_schedule_index)
            entry.gap += number(row.relative_alignment_gap)
            entry.count += 1
            grouped.set(hour, entry)
        })

        return [...grouped.values()]
            .sort((a, b) => a.hour - b.hour)
            .map(entry => ({
                hour: `${String(entry.hour).padStart(2, '0')}:00`,
                demand: entry.demand / entry.count,
                scheduledStarts: entry.scheduledStarts / entry.count,
                demandIndex: entry.demandIndex / entry.count,
                scheduleIndex: entry.scheduleIndex / entry.count,
                gap: entry.gap / entry.count,
            }))
    }, [filteredServiceRows])

    const serviceGapChart = useMemo(() => {
        const sortedRows = [...filteredServiceRows]
            .sort(
                (a, b) =>
                    number(a.relative_alignment_gap) -
                    number(b.relative_alignment_gap),
            )
            .map(row => ({
                label: `${row.bus_route} · ${String(
                    number(row.service_hour),
                ).padStart(2, '0')}:00 · ${row.day_type}`,
                gap: number(row.relative_alignment_gap),
            }))

        return sortedRows.length > 24
            ? [...sortedRows.slice(0, 12), ...sortedRows.slice(-12)]
            : sortedRows
    }, [filteredServiceRows])

    const serviceRowsSorted = useMemo(
        () =>
            [...filteredServiceRows].sort((a, b) => {
                const routeComparison = a.bus_route.localeCompare(b.bus_route)
                if (routeComparison !== 0) return routeComparison

                const hourComparison =
                    number(a.service_hour) - number(b.service_hour)
                if (hourComparison !== 0) return hourComparison

                return a.day_type.localeCompare(b.day_type)
            }),
        [filteredServiceRows],
    )

    if (error) {
        return (
            <section className="panel analytics-panel">
                <h2>Passenger demand and model analytics</h2>
                <p className="analytics-error">{error}</p>
            </section>
        )
    }

    if (!data) {
        return (
            <section className="panel analytics-panel">
                <h2>Passenger demand and model analytics</h2>
                <p className="analytics-muted">
                    Loading verified analysis data...
                </p>
            </section>
        )
    }

    const maeImprovement =
        extraTrees && baseline && number(baseline.mae) > 0
            ? ((number(baseline.mae) - number(extraTrees.mae)) /
                number(baseline.mae)) * 100
            : 0

    const hourly = data.hourly.map(row => ({
        hour: `${row.hour}:00`,
        passengers: number(row.total_passengers),
    }))

    const weekday = data.weekday
        .map(row => ({
            day: row.day_name.trim(),
            passengers: number(row.total_passengers),
        }))
        .sort(
            (a, b) =>
                weekdayOrder.indexOf(a.day) - weekdayOrder.indexOf(b.day),
        )

    const weekendTotals = new Map<string, number>([
        ['Weekday', 0],
        ['Weekend', 0],
    ])

    data.weekend.forEach(row => {
        const period = normalizeDayType(row)
        weekendTotals.set(
            period,
            (weekendTotals.get(period) ?? 0) + number(row.total_passengers),
        )
    })

    const weekend = [
        { period: 'Weekday', passengers: weekendTotals.get('Weekday') ?? 0 },
        { period: 'Weekend', passengers: weekendTotals.get('Weekend') ?? 0 },
    ].filter(entry => entry.passengers > 0)

    const monthly = data.monthly.map(row => ({
        month: row.month_name,
        passengers: number(row.total_passengers),
    }))

    const routes = data.routes.map(row => ({
        route: row.bus_route,
        passengers: number(row.total_passengers),
    }))

    const routePerformanceChart = data.routePerformance.reduce<
        Record<string, number | string>[]
    >((result, row) => {
        const key = routeChartKeys[row.method]
        if (!key) return result

        let routeEntry = result.find(entry => entry.route === row.bus_route)
        if (!routeEntry) {
            routeEntry = { route: row.bus_route }
            result.push(routeEntry)
        }

        routeEntry[key] = number(row.mae)
        return result
    }, [])

    const routePerformance = [...data.routePerformance].sort((a, b) => {
        const routeComparison = a.bus_route.localeCompare(b.bus_route)
        return routeComparison !== 0
            ? routeComparison
            : methodOrder.indexOf(a.method) - methodOrder.indexOf(b.method)
    })

    const overallModelChart = [...data.modelComparison]
        .sort(
            (a, b) =>
                methodOrder.indexOf(a.method) - methodOrder.indexOf(b.method),
        )
        .map(row => ({ method: row.method, mae: number(row.mae) }))

    const testRecordCount = extraTrees
        ? number(extraTrees.prediction_count)
        : 0

    return (
        <>
            {/* PASSENGER DEMAND */}
            <section id="demand" className="panel analytics-panel">
                <div className="panel-heading">
                    <div>
                        <span className="eyebrow">PASSENGER ANALYSIS</span>
                        <h2>Passenger demand patterns</h2>
                        <p>
                            Historical average boardings across the eight
                            selected NYC bus routes.
                        </p>
                    </div>
                </div>

                <div className="analytics-grid">
                    <article className="analytics-card">
                        <h3>Average demand by hour</h3>
                        <p>Average boardings per route-hour</p>
                        <div className="chart-area">
                            <ResponsiveContainer width="100%" height="100%">
                                <LineChart data={hourly}>
                                    <CartesianGrid stroke={chartColors.grid} strokeDasharray="4 5" vertical={false} />
                                    <XAxis dataKey="hour" interval={2} tick={axisTick} axisLine={false} tickLine={false} />
                                    <YAxis tick={axisTick} axisLine={false} tickLine={false} width={48} />
                                    <Tooltip contentStyle={tooltipStyle} />
                                    <Line type="monotone" dataKey="passengers" name="Average boardings" stroke={chartColors.cyan} strokeWidth={3} dot={false} activeDot={{ r: 7 }} />
                                </LineChart>
                            </ResponsiveContainer>
                        </div>
                    </article>

                    <article className="analytics-card">
                        <h3>Average demand by weekday</h3>
                        <p>Average boardings per route-hour</p>
                        <div className="chart-area">
                            <ResponsiveContainer width="100%" height="100%">
                                <BarChart data={weekday} margin={{ bottom: 18 }}>
                                    <CartesianGrid stroke={chartColors.grid} strokeDasharray="4 5" vertical={false} />
                                    <XAxis dataKey="day" interval={0} angle={-20} textAnchor="end" height={55} tick={axisTick} axisLine={false} tickLine={false} />
                                    <YAxis tick={axisTick} axisLine={false} tickLine={false} width={48} />
                                    <Tooltip contentStyle={tooltipStyle} />
                                    <Bar dataKey="passengers" name="Average boardings" radius={[7, 7, 0, 0]} maxBarSize={42}>
                                        {weekday.map((entry, index) => (
                                            <Cell key={entry.day} fill={palette[index % palette.length]} />
                                        ))}
                                    </Bar>
                                </BarChart>
                            </ResponsiveContainer>
                        </div>
                    </article>

                    <article className="analytics-card">
                        <h3>Weekday vs weekend</h3>
                        <p>Share of average boardings by day type</p>
                        <div className="chart-area">
                            <ResponsiveContainer width="100%" height="100%">
                                <PieChart>
                                    <Pie data={weekend} dataKey="passengers" nameKey="period" cx="50%" cy="48%" innerRadius="48%" outerRadius="74%" paddingAngle={5} stroke="none" label={({ name, percent }) => `${name} ${((percent ?? 0) * 100).toFixed(1)}%`}>
                                        {weekend.map(entry => (
                                            <Cell key={entry.period} fill={entry.period === 'Weekday' ? chartColors.cyan : chartColors.violet} />
                                        ))}
                                    </Pie>
                                    <Tooltip contentStyle={tooltipStyle} formatter={value => [Number(value).toFixed(1), 'Average boardings']} />
                                    <Legend wrapperStyle={legendStyle} />
                                </PieChart>
                            </ResponsiveContainer>
                        </div>
                    </article>

                    <article className="analytics-card">
                        <h3>Monthly demand trend</h3>
                        <p>Average boardings per route-hour</p>
                        <div className="chart-area">
                            <ResponsiveContainer width="100%" height="100%">
                                <AreaChart data={monthly}>
                                    <defs>
                                        <linearGradient id="monthlyDemandFill" x1="0" y1="0" x2="0" y2="1">
                                            <stop offset="0%" stopColor={chartColors.pink} stopOpacity={0.65} />
                                            <stop offset="55%" stopColor={chartColors.violet} stopOpacity={0.28} />
                                            <stop offset="100%" stopColor={chartColors.blue} stopOpacity={0.02} />
                                        </linearGradient>
                                    </defs>
                                    <CartesianGrid stroke={chartColors.grid} strokeDasharray="4 5" vertical={false} />
                                    <XAxis dataKey="month" interval="preserveStartEnd" tick={axisTick} axisLine={false} tickLine={false} />
                                    <YAxis tick={axisTick} axisLine={false} tickLine={false} width={48} />
                                    <Tooltip contentStyle={tooltipStyle} />
                                    <Area type="monotone" dataKey="passengers" name="Average boardings" stroke={chartColors.pink} strokeWidth={3} fill="url(#monthlyDemandFill)" activeDot={{ r: 6 }} />
                                </AreaChart>
                            </ResponsiveContainer>
                        </div>
                    </article>
                </div>

                <article className="analytics-card analytics-wide">
                    <h3>Average demand by bus route</h3>
                    <p>
                        Mean recorded passenger boardings per route-hour across
                        the historical demand dataset.
                    </p>
                    <div className="chart-area chart-tall">
                        <ResponsiveContainer width="100%" height="100%">
                            <BarChart data={routes} layout="vertical" margin={{ top: 8, right: 28, left: 8, bottom: 4 }}>
                                <CartesianGrid stroke={chartColors.grid} strokeDasharray="4 5" horizontal={false} />
                                <XAxis type="number" tick={axisTick} axisLine={false} tickLine={false} />
                                <YAxis type="category" dataKey="route" width={65} tick={axisTick} axisLine={false} tickLine={false} />
                                <Tooltip contentStyle={tooltipStyle} />
                                <Bar dataKey="passengers" name="Average boardings per route-hour" radius={[0, 7, 7, 0]} maxBarSize={25}>
                                    {routes.map((entry, index) => (
                                        <Cell key={entry.route} fill={palette[index % palette.length]} />
                                    ))}
                                </Bar>
                            </BarChart>
                        </ResponsiveContainer>
                    </div>
                </article>
            </section>

            {/* MODEL PERFORMANCE */}
            <section id="model" className="panel analytics-panel">
                <div className="panel-heading">
                    <div>
                        <span className="eyebrow">FORECAST EVALUATION · V2</span>
                        <h2>Demand forecasting performance</h2>
                        <p>
                            Chronological test-set evaluation of four forecasting
                            methods on the same {testRecordCount.toLocaleString('en-US')} common test records.
                        </p>
                    </div>
                </div>

                <div className="analytics-metrics">
                    <article className="analytics-metric">
                        <span>EXTRA TREES TEST MAE</span>
                        <strong>{extraTrees ? metric(extraTrees.mae) : 'N/A'}</strong>
                        <small>Selected machine-learning model</small>
                    </article>
                    <article className="analytics-metric">
                        <span>BEST OVERALL TEST MAE</span>
                        <strong>{bestOverall ? metric(bestOverall.mae) : 'N/A'}</strong>
                        <small>{bestOverall?.method ?? 'Not available'}</small>
                    </article>
                    <article className="analytics-metric">
                        <span>EXTRA TREES MAE REDUCTION</span>
                        <strong>{maeImprovement.toFixed(2)}%</strong>
                        <small>Compared with Latest Available Baseline</small>
                    </article>
                    <article className="analytics-metric">
                        <span>COMMON TEST RECORDS</span>
                        <strong>{testRecordCount.toLocaleString('en-US')}</strong>
                        <small>Same records evaluated by all four methods</small>
                    </article>
                </div>

                <article className="analytics-card analytics-wide">
                    <h3>Overall test-set MAE comparison</h3>
                    <p>
                        Mean Absolute Error (MAE) measures the average absolute
                        difference between predicted and actual passenger demand.
                        Lower values indicate better accuracy.
                    </p>
                    <div className="chart-area chart-tall">
                        <ResponsiveContainer width="100%" height="100%">
                            <BarChart data={overallModelChart} margin={{ top: 12, right: 24, left: 8, bottom: 30 }}>
                                <CartesianGrid stroke={chartColors.grid} strokeDasharray="4 5" vertical={false} />
                                <XAxis dataKey="method" tick={axisTick} axisLine={false} tickLine={false} interval={0} angle={-12} textAnchor="end" height={65} />
                                <YAxis tick={axisTick} axisLine={false} tickLine={false} width={55} />
                                <Tooltip contentStyle={tooltipStyle} formatter={value => [Number(value).toFixed(2), 'Test MAE']} />
                                <Bar dataKey="mae" name="Test MAE" radius={[7, 7, 0, 0]} maxBarSize={65}>
                                    {overallModelChart.map(row => (
                                        <Cell key={row.method} fill={methodColors[row.method] ?? chartColors.blue} />
                                    ))}
                                </Bar>
                            </BarChart>
                        </ResponsiveContainer>
                    </div>
                </article>

                <article className="analytics-card analytics-wide">
                    <h3>Detailed overall test-set evaluation</h3>
                    <p>
                        MAE, Root Mean Squared Error (RMSE), and Weighted
                        Absolute Percentage Error (WAPE) for all four methods.
                    </p>
                    <div className="table-scroll">
                        <table>
                            <thead>
                                <tr>
                                    <th>Forecasting method</th><th>Test records</th><th>MAE</th><th>RMSE</th><th>WAPE</th><th>Mean error</th><th>Evaluation</th>
                                </tr>
                            </thead>
                            <tbody>
                                {data.modelComparison.map(row => (
                                    <tr key={row.method}>
                                        <td><strong>{row.method}</strong></td>
                                        <td>{number(row.prediction_count).toLocaleString('en-US')}</td>
                                        <td>{metric(row.mae)}</td>
                                        <td>{metric(row.rmse)}</td>
                                        <td>{metric(row.wape_percent)}%</td>
                                        <td>{metric(row.mean_error)}</td>
                                        <td>
                                            {row.method === bestOverall?.method
                                                ? <span className="rank-number">Best overall</span>
                                                : row.method === 'Extra Trees'
                                                    ? 'Selected ML model'
                                                    : 'Benchmark'}
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </article>

                <article className="analytics-card analytics-wide">
                    <h3>Route-level forecasting MAE comparison</h3>
                    <p>
                        Comparison of all four forecasting methods across the
                        eight selected routes.
                    </p>
                    <div className="chart-area chart-tall">
                        <ResponsiveContainer width="100%" height="100%">
                            <BarChart data={routePerformanceChart}>
                                <CartesianGrid stroke={chartColors.grid} strokeDasharray="4 5" vertical={false} />
                                <XAxis dataKey="route" tick={axisTick} axisLine={false} tickLine={false} />
                                <YAxis tick={axisTick} axisLine={false} tickLine={false} width={48} />
                                <Tooltip contentStyle={tooltipStyle} />
                                <Legend wrapperStyle={legendStyle} />
                                {methodOrder.map(method => (
                                    <Bar key={method} dataKey={routeChartKeys[method]} name={method} fill={methodColors[method]} radius={[4, 4, 0, 0]} maxBarSize={28} />
                                ))}
                            </BarChart>
                        </ResponsiveContainer>
                    </div>
                </article>

                <article className="analytics-card analytics-wide">
                    <h3>Detailed route-level test evaluation</h3>
                    <p>
                        Each route is evaluated separately for all four methods.
                        MAE and RMSE are passenger-count errors; WAPE is a percentage.
                    </p>
                    <div className="table-scroll">
                        <table>
                            <thead>
                                <tr>
                                    <th>Route</th><th>Forecasting method</th><th>Test records</th><th>MAE</th><th>RMSE</th><th>WAPE</th><th>Mean error</th>
                                </tr>
                            </thead>
                            <tbody>
                                {routePerformance.map((row, index) => (
                                    <tr key={`${row.bus_route}-${row.method}-${index}`}>
                                        <td><strong>{row.bus_route}</strong></td>
                                        <td>{row.method}</td>
                                        <td>{number(row.prediction_count).toLocaleString('en-US')}</td>
                                        <td>{metric(row.mae)}</td>
                                        <td>{metric(row.rmse)}</td>
                                        <td>{metric(row.wape_percent)}%</td>
                                        <td>{metric(row.mean_error)}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </article>

                <div className="analytics-disclosure">
                    The evaluation uses a chronological test set and compares all
                    four methods on 17,168 common test records. The
                    Availability-Aware Seasonal Average has the lowest overall
                    MAE, RMSE, and WAPE in this evaluation. Extra Trees remains
                    the selected machine-learning model and improves on the
                    Latest Available Baseline, but it does not outperform the
                    Availability-Aware Seasonal Average overall. These are
                    historical test-set results, not live prediction guarantees.
                    The Latest Available Baseline uses the latest demand
                    observation available under the historical availability
                    policy. R² is not reported in this V2 comparison.
                </div>
            </section>

            {/* BOTTLENECK ANALYSIS */}
            <section id="bottlenecks" className="panel analytics-panel">
                <div className="panel-heading">
                    <div>
                        <span className="eyebrow">NETWORK SPEED INTELLIGENCE</span>
                        <h2>Historical bottleneck analysis</h2>
                        <p>
                            Explore the highest-priority slow segments identified
                            in the project's historical speed analysis. Compare
                            observed segment speeds, route representation and
                            recorded trip volumes.
                        </p>
                    </div>
                </div>

                <div className="analytics-metrics">
                    <article className="analytics-metric">
                        <span>RANKED SEGMENTS</span>
                        <strong>{bottleneckSummary.segmentCount}</strong>
                        <small>Segments in the source ranking</small>
                    </article>
                    <article className="analytics-metric">
                        <span>ROUTES REPRESENTED</span>
                        <strong>{bottleneckSummary.routeCount}</strong>
                        <small>Distinct routes in the ranking</small>
                    </article>
                    <article className="analytics-metric">
                        <span>LOWEST OBSERVED SPEED</span>
                        <strong>
                            {bottleneckSummary.segmentCount
                                ? bottleneckSummary.minimumSpeed.toFixed(2)
                                : 'N/A'}
                        </strong>
                        <small>MPH · slowest ranked segment</small>
                    </article>
                    <article className="analytics-metric">
                        <span>MEAN SEGMENT SPEED</span>
                        <strong>
                            {bottleneckSummary.segmentCount
                                ? bottleneckSummary.averageSpeed.toFixed(2)
                                : 'N/A'}
                        </strong>
                        <small>MPH · arithmetic mean of ranked segments</small>
                    </article>
                </div>

                {bottleneckSummary.slowest && (
                    <article className="bottleneck-highlight">
                        <div className="bottleneck-highlight-content">
                            <span className="bottleneck-highlight-label">
                                SLOWEST SEGMENT IN SOURCE RANKING
                            </span>
                            <h3>{bottleneckSummary.slowest.Route}</h3>
                            <p>
                                {bottleneckSummary.slowest['From Stop']}
                                {' → '}
                                {bottleneckSummary.slowest['To Stop']}
                            </p>
                            <div className="bottleneck-highlight-meta">
                                <span>
                                    {bottleneckSummary.slowest.tripCount.toLocaleString('en-US')} recorded trips
                                </span>
                                <span>
                                    {bottleneckSummary.slowest.hoursAnalysed} hours analysed
                                </span>
                            </div>
                        </div>
                        <div className="bottleneck-speed-value">
                            <strong>{bottleneckSummary.slowest.speed.toFixed(3)}</strong>
                            <span>MPH</span>
                        </div>
                    </article>
                )}

                <div className="analytics-grid">
                    <article className="analytics-card">
                        <h3>Ranked segments by route</h3>
                        <p>
                            Number of segments from each route appearing in
                            the source bottleneck ranking.
                        </p>
                        <div className="chart-area">
                            <ResponsiveContainer width="100%" height="100%">
                                <BarChart data={bottleneckRouteChart} margin={{ top: 12, right: 16, left: 0, bottom: 4 }}>
                                    <CartesianGrid stroke={chartColors.grid} strokeDasharray="4 5" vertical={false} />
                                    <XAxis dataKey="route" tick={axisTick} axisLine={false} tickLine={false} />
                                    <YAxis allowDecimals={false} tick={axisTick} axisLine={false} tickLine={false} width={35} />
                                    <Tooltip contentStyle={tooltipStyle} formatter={value => [Number(value), 'Ranked segments']} />
                                    <Bar dataKey="segments" name="Ranked segments" radius={[7, 7, 0, 0]} maxBarSize={48}>
                                        {bottleneckRouteChart.map((row, index) => (
                                            <Cell key={row.route} fill={palette[index % palette.length]} />
                                        ))}
                                    </Bar>
                                </BarChart>
                            </ResponsiveContainer>
                        </div>
                    </article>

                    <article className="analytics-card">
                        <h3>Segment speed comparison</h3>
                        <p>
                            Weighted average speed for each displayed segment.
                            Lower values indicate slower observed movement.
                        </p>
                        <div className="chart-area chart-tall bottleneck-speed-chart">
                            {bottleneckSpeedChart.length ? (
                                <ResponsiveContainer width="100%" height="100%">
                                    <BarChart data={bottleneckSpeedChart} layout="vertical" margin={{ top: 8, right: 18, left: 8, bottom: 8 }}>
                                        <CartesianGrid stroke={chartColors.grid} strokeDasharray="4 5" horizontal={false} />
                                        <XAxis type="number" tick={axisTick} axisLine={false} tickLine={false} />
                                        <YAxis type="category" dataKey="segmentLabel" width={125} tick={axisTick} axisLine={false} tickLine={false} interval={0} />
                                        <Tooltip
                                            contentStyle={tooltipStyle}
                                            labelStyle={{ color: '#F1F5FC', maxWidth: 300, whiteSpace: 'normal' }}
                                            formatter={value => [`${Number(value).toFixed(3)} mph`, 'Weighted average speed']}
                                        />
                                        <Bar dataKey="speed" name="Weighted average speed" radius={[0, 6, 6, 0]} maxBarSize={24}>
                                            {bottleneckSpeedChart.map((row, index) => (
                                                <Cell key={`${row.priority}-${index}`} fill={index === 0 ? chartColors.orange : palette[index % palette.length]} />
                                            ))}
                                        </Bar>
                                    </BarChart>
                                </ResponsiveContainer>
                            ) : (
                                <p className="analytics-muted service-empty">
                                    No segments match the selected route.
                                </p>
                            )}
                        </div>
                    </article>
                </div>

                <div className="bottleneck-filter-panel">
                    <div className="service-filter">
                        <label htmlFor="bottleneck-route-filter">Filter by route</label>
                        <select
                            id="bottleneck-route-filter"
                            value={selectedBottleneckRoute}
                            onChange={event => setSelectedBottleneckRoute(event.target.value)}
                        >
                            <option value="All routes">All routes</option>
                            {bottleneckRouteChart.map(row => (
                                <option key={row.route} value={row.route}>{row.route}</option>
                            ))}
                        </select>
                    </div>

                    <div className="service-filter">
                        <label htmlFor="bottleneck-sort-filter">Sort segments</label>
                        <select
                            id="bottleneck-sort-filter"
                            value={bottleneckSort}
                            onChange={event => setBottleneckSort(event.target.value)}
                        >
                            <option value="priority">Source priority</option>
                            <option value="speed">Lowest speed first</option>
                            <option value="trips">Highest trip count first</option>
                        </select>
                    </div>

                    <div className="bottleneck-filter-count">
                        <span>DISPLAYING</span>
                        <strong>{bottleneckRows.length}</strong>
                        <small>of {bottleneckRecords.length} ranked segments</small>
                    </div>
                </div>

                <article className="analytics-card analytics-wide">
                    <h3>Detailed bottleneck segment ranking</h3>
                    <p>
                        Review source priority, stop pair, weighted average
                        speed, trip count, record count and analysed hours.
                    </p>

                    {bottleneckRows.length === 0 ? (
                        <p className="analytics-muted service-empty">
                            No bottleneck segments are available for this route.
                        </p>
                    ) : (
                        <div className="table-scroll">
                            <table className="bottleneck-table">
                                <thead>
                                    <tr>
                                        <th>Priority</th>
                                        <th>Route</th>
                                        <th>From stop</th>
                                        <th>To stop</th>
                                        <th>Weighted speed</th>
                                        <th>Trip count</th>
                                        <th>Records</th>
                                        <th>Hours analysed</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {bottleneckRows.map(row => (
                                        <tr key={`${row.priority}-${row.Route}`}>
                                            <td><span className="rank-number">{row.Priority}</span></td>
                                            <td><strong>{row.Route}</strong></td>
                                            <td>{row['From Stop']}</td>
                                            <td>{row['To Stop']}</td>
                                            <td>
                                                <strong className="bottleneck-speed-cell">
                                                    {row.speed.toFixed(3)} mph
                                                </strong>
                                            </td>
                                            <td>{row.tripCount.toLocaleString('en-US')}</td>
                                            <td>{row.recordCount.toLocaleString('en-US')}</td>
                                            <td>{row.hoursAnalysed}</td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    )}
                </article>

                <div className="analytics-disclosure">
                    <strong>Methodology and interpretation:</strong>
                    {' '}The ranking is based on the historical weighted average
                    speed values supplied in the project's bottleneck analysis
                    dataset. The mean segment speed displayed above is the
                    arithmetic mean of the listed segment speeds; it is not a
                    trip-weighted network average. Route representation counts
                    describe the number of ranked segments per route and do not
                    establish that a route is more congested overall. Trip counts
                    and record counts are source metrics, not independent
                    measures of congestion. These are historical observations,
                    not real-time traffic speeds, current operating conditions
                    or guaranteed future travel times.
                </div>
            </section>

            {/* SERVICE FREQUENCY AND DEMAND ALIGNMENT */}
            <section id="service-alignment" className="panel analytics-panel">
                <div className="panel-heading">
                    <div>
                        <span className="eyebrow">SERVICE PLANNING ANALYSIS · GTFS</span>
                        <h2>Service frequency &amp; demand alignment</h2>
                        <p>
                            Compare historical passenger demand profiles with
                            planned hourly trip starts from the selected GTFS
                            schedule feeds.
                        </p>
                    </div>
                </div>

                <div className="service-filter-panel">
                    <div className="service-filter">
                        <label htmlFor="service-route-filter">Bus route</label>
                        <select id="service-route-filter" value={selectedServiceRoute} onChange={event => setSelectedServiceRoute(event.target.value)}>
                            <option value="All routes">All routes</option>
                            {serviceRoutes.map(route => <option key={route} value={route}>{route}</option>)}
                        </select>
                    </div>
                    <div className="service-filter">
                        <label htmlFor="service-day-filter">Day type</label>
                        <select id="service-day-filter" value={selectedServiceDayType} onChange={event => setSelectedServiceDayType(event.target.value)}>
                            <option value="All day types">All day types</option>
                            {serviceDayTypes.map(dayType => <option key={dayType} value={dayType}>{dayType}</option>)}
                        </select>
                    </div>
                    <div className="service-filter">
                        <label htmlFor="service-hour-filter">Service hour</label>
                        <select id="service-hour-filter" value={selectedServiceHour} onChange={event => setSelectedServiceHour(event.target.value)}>
                            <option value="All hours">All hours</option>
                            {Array.from({ length: 24 }, (_, hour) => (
                                <option key={hour} value={String(hour)}>
                                    {String(hour).padStart(2, '0')}:00
                                </option>
                            ))}
                        </select>
                    </div>
                </div>

                <div className="analytics-metrics">
                    <article className="analytics-metric">
                        <span>MATCHED PROFILES</span>
                        <strong>{serviceSummary.matched.toLocaleString('en-US')}</strong>
                        <small>Of {serviceSummary.count.toLocaleString('en-US')} filtered profiles</small>
                    </article>
                    <article className="analytics-metric">
                        <span>AVERAGE PASSENGER DEMAND</span>
                        <strong>{serviceSummary.count ? serviceSummary.averageDemand.toFixed(1) : 'N/A'}</strong>
                        <small>Mean passengers per selected profile</small>
                    </article>
                    <article className="analytics-metric">
                        <span>AVERAGE SCHEDULED TRIP STARTS</span>
                        <strong>{serviceSummary.count ? serviceSummary.averageScheduledStarts.toFixed(2) : 'N/A'}</strong>
                        <small>Mean planned trip starts per profile-hour</small>
                    </article>
                    <article className="analytics-metric">
                        <span>AVERAGE ALIGNMENT GAP</span>
                        <strong>{serviceSummary.count ? serviceSummary.averageGap.toFixed(2) : 'N/A'}</strong>
                        <small>Demand index minus schedule index</small>
                    </article>
                </div>

                {filteredServiceRows.length === 0 ? (
                    <p className="analytics-muted service-empty">
                        No service-alignment records match the selected filters.
                        Change one or more filters to view the available profiles.
                    </p>
                ) : (
                    <>
                        <article className="analytics-card analytics-wide">
                            <h3>Passenger demand and planned service by hour</h3>
                            <p>
                                Hourly averages for the selected profiles.
                                Passenger demand and scheduled trip starts are
                                shown separately because they use different units.
                            </p>
                            <div className="chart-area chart-tall">
                                <ResponsiveContainer width="100%" height="100%">
                                    <LineChart data={serviceHourlyChart}>
                                        <CartesianGrid stroke={chartColors.grid} strokeDasharray="4 5" vertical={false} />
                                        <XAxis dataKey="hour" tick={axisTick} axisLine={false} tickLine={false} />
                                        <YAxis yAxisId="demand" tick={axisTick} axisLine={false} tickLine={false} width={48} />
                                        <YAxis yAxisId="schedule" orientation="right" tick={axisTick} axisLine={false} tickLine={false} width={48} />
                                        <Tooltip contentStyle={tooltipStyle} formatter={(value, name) => [Number(value).toFixed(2), name]} />
                                        <Legend wrapperStyle={legendStyle} />
                                        <Line yAxisId="demand" type="monotone" dataKey="demand" name="Average passengers" stroke={chartColors.cyan} strokeWidth={3} dot={false} />
                                        <Line yAxisId="schedule" type="monotone" dataKey="scheduledStarts" name="Average scheduled trip starts" stroke={chartColors.amber} strokeWidth={3} dot={false} />
                                    </LineChart>
                                </ResponsiveContainer>
                            </div>
                        </article>

                        <div className="analytics-grid">
                            <article className="analytics-card">
                                <h3>Normalized demand vs schedule index</h3>
                                <p>
                                    Compares the relative demand and schedule
                                    indices on the same normalized scale.
                                </p>
                                <div className="chart-area">
                                    <ResponsiveContainer width="100%" height="100%">
                                        <LineChart data={serviceHourlyChart}>
                                            <CartesianGrid stroke={chartColors.grid} strokeDasharray="4 5" vertical={false} />
                                            <XAxis dataKey="hour" tick={axisTick} axisLine={false} tickLine={false} />
                                            <YAxis tick={axisTick} axisLine={false} tickLine={false} width={45} />
                                            <Tooltip contentStyle={tooltipStyle} formatter={value => [Number(value).toFixed(2)]} />
                                            <Legend wrapperStyle={legendStyle} />
                                            <Line type="monotone" dataKey="demandIndex" name="Relative demand index" stroke={chartColors.cyan} strokeWidth={3} dot={false} />
                                            <Line type="monotone" dataKey="scheduleIndex" name="Relative schedule index" stroke={chartColors.violet} strokeWidth={3} dot={false} />
                                        </LineChart>
                                    </ResponsiveContainer>
                                </div>
                            </article>

                            <article className="analytics-card">
                                <h3>Relative alignment gap by hour</h3>
                                <p>
                                    Positive values indicate a higher relative
                                    demand index; negative values indicate a
                                    higher relative schedule index.
                                </p>
                                <div className="chart-area">
                                    <ResponsiveContainer width="100%" height="100%">
                                        <BarChart data={serviceHourlyChart}>
                                            <CartesianGrid stroke={chartColors.grid} strokeDasharray="4 5" vertical={false} />
                                            <XAxis dataKey="hour" tick={axisTick} axisLine={false} tickLine={false} />
                                            <YAxis tick={axisTick} axisLine={false} tickLine={false} width={45} />
                                            <Tooltip contentStyle={tooltipStyle} formatter={value => [Number(value).toFixed(2), 'Alignment gap']} />
                                            <ReferenceLine y={0} stroke={chartColors.axis} strokeDasharray="4 4" />
                                            <Bar dataKey="gap" name="Relative alignment gap" radius={[5, 5, 5, 5]}>
                                                {serviceHourlyChart.map(row => (
                                                    <Cell key={row.hour} fill={row.gap >= 0 ? chartColors.teal : chartColors.orange} />
                                                ))}
                                            </Bar>
                                        </BarChart>
                                    </ResponsiveContainer>
                                </div>
                            </article>
                        </div>

                        <article className="analytics-card analytics-wide">
                            <h3>Alignment gap by route, hour and day type</h3>
                            <p>
                                Shows the 12 most negative and 12 most positive
                                profile gaps when all profiles are selected.
                                Positive values indicate a higher relative demand
                                index; negative values indicate a higher relative
                                schedule index.
                            </p>
                            <div className="chart-area chart-tall service-gap-chart">
                                <ResponsiveContainer width="100%" height="100%">
                                    <BarChart data={serviceGapChart} barCategoryGap={12} margin={{ top: 12, right: 18, left: 4, bottom: 100 }}>
                                        <CartesianGrid stroke={chartColors.grid} strokeDasharray="4 5" vertical={false} />
                                        <XAxis dataKey="label" tick={axisTick} axisLine={false} tickLine={false} interval={0} angle={-45} textAnchor="end" height={110} />
                                        <YAxis tick={axisTick} axisLine={false} tickLine={false} width={55} />
                                        <Tooltip contentStyle={tooltipStyle} formatter={value => [Number(value).toFixed(2), 'Relative alignment gap']} />
                                        <ReferenceLine y={0} stroke={chartColors.axis} strokeDasharray="4 4" />
                                        <Bar dataKey="gap" name="Relative alignment gap" radius={[5, 5, 5, 5]}>
                                            {serviceGapChart.map((row, index) => (
                                                <Cell key={`${row.label}-${index}`} fill={row.gap >= 0 ? chartColors.teal : chartColors.orange} />
                                            ))}
                                        </Bar>
                                    </BarChart>
                                </ResponsiveContainer>
                            </div>
                        </article>

                        <article className="analytics-card analytics-wide">
                            <h3>Detailed route-hour alignment records</h3>
                            <p>
                                Each row represents one route, service hour,
                                and day-type profile.
                            </p>
                            <div className="table-scroll">
                                <table>
                                    <thead>
                                        <tr>
                                            <th>Route</th><th>Hour</th><th>Day type</th><th>Avg passengers</th><th>Avg scheduled starts</th><th>Demand index</th><th>Schedule index</th><th>Alignment gap</th><th>Observations</th><th>Match</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {serviceRowsSorted.map((row, index) => (
                                            <tr key={`${row.bus_route}-${row.service_hour}-${row.day_type}-${index}`}>
                                                <td><strong>{row.bus_route}</strong></td>
                                                <td>{String(number(row.service_hour)).padStart(2, '0')}:00</td>
                                                <td>{row.day_type}</td>
                                                <td>{metric(row.average_actual_passengers, 1)}</td>
                                                <td>{metric(row.average_scheduled_trip_starts)}</td>
                                                <td>{metric(row.relative_demand_index)}</td>
                                                <td>{metric(row.relative_schedule_index)}</td>
                                                <td>{metric(row.relative_alignment_gap)}</td>
                                                <td>{number(row.observation_count).toLocaleString('en-US')}</td>
                                                <td><span className="rank-number">{row.match_status}</span></td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        </article>
                    </>
                )}

                <div className="analytics-disclosure">
                    <strong>Data and interpretation:</strong>
                    {' '}This comparison contains {data.serviceAlignment.length.toLocaleString('en-US')}
                    {' '}route-hour-day-type profiles from the project's
                    historical ridership analysis and selected GTFS schedule
                    feeds. GTFS trip starts describe planned service, not
                    verified completed trips or actual vehicle arrivals. The
                    relative alignment gap is the difference between the
                    normalized demand index and normalized schedule index. It
                    is not a direct count of missing buses, excess buses, or
                    passengers. Interpret the values as comparative planning
                    indicators, not operational recommendations.
                </div>
            </section>

            {/* SCENARIO SIMULATION */}
            <ScenarioSimulation />
        </>
    )
}

export default Analytics
