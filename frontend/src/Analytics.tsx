
import { useEffect, useState } from 'react'
import {
    ResponsiveContainer, LineChart, Line, AreaChart, Area, BarChart, Bar,
    PieChart, Pie, Cell, CartesianGrid, XAxis, YAxis, Tooltip, Legend,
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
    onModelMetricsChange?: (
        metrics: ExecutiveModelMetrics | null,
    ) => void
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
}

const files = {
    hourly: 'hourly_demand_patterns.csv',
    weekday: 'weekday_demand_patterns.csv',
    weekend: 'weekday_weekend_comparison.csv',
    monthly: 'monthly_demand_patterns.csv',
    routes: 'route_demand_comparison.csv',
    modelComparison: 'model_comparison_results_availability_v1.csv',
    routePerformance: 'model_performance_by_route_availability_v1.csv',
    bottlenecks: 'final_bottleneck_ranking.csv',
}

const chartColors = {
    blue: '#398BFF',
    cyan: '#00D9FF',
    teal: '#00E6A8',
    violet: '#B56CFF',
    amber: '#FFB020',
    pink: '#FF5FA2',
    orange: '#FF7849',
    lime: '#C3F53C',
    grid: 'rgba(148, 178, 218, 0.18)',
    axis: '#B4C9E5',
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

const axisTick = { fill: chartColors.axis, fontSize: 10 }

const tooltipStyle = {
    backgroundColor: '#102640',
    border: '1px solid rgba(116, 177, 225, 0.35)',
    borderRadius: '9px',
    color: '#e8f4ff',
    boxShadow: '0 12px 30px rgba(0,0,0,0.3)',
}

const legendStyle = {
    color: '#d5e5f7',
    fontSize: 11,
}

const weekdayOrder = [
    'Monday',
    'Tuesday',
    'Wednesday',
    'Thursday',
    'Friday',
    'Saturday',
    'Sunday',
]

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

function number(value: string | undefined): number {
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

    if (
        ['true', '1', 'yes', 'y', 'weekend', 'weekends'].includes(rawValue)
    ) {
        return 'Weekend'
    }

    return 'Weekday'
}

function Analytics({ onModelMetricsChange }: AnalyticsProps) {
    const [data, setData] = useState<AnalyticsData | null>(null)
    const [error, setError] = useState('')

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

        return () => {
            active = false
        }
    }, [])

    const extraTrees = data?.modelComparison.find(
        row => row.model === 'Extra Trees',
    )

    const baseline = data?.modelComparison.find(
        row => row.model === 'Latest Available Demand Baseline',
    )

    useEffect(() => {
        if (!data || !onModelMetricsChange) return

        const model = data.modelComparison.find(
            row => row.model === 'Extra Trees',
        )

        const baselineModel = data.modelComparison.find(
            row => row.model === 'Latest Available Demand Baseline',
        )

        if (
            !model ||
            !baselineModel ||
            number(baselineModel.mae) <= 0
        ) {
            onModelMetricsChange(null)
            return
        }

        const baselineMae = number(baselineModel.mae)
        const testMae = number(model.mae)

        onModelMetricsChange({
            testMae,
            baselineMae,
            maeImprovement:
                ((baselineMae - testMae) / baselineMae) * 100,
            wape: number(model.wape_percent),
        })
    }, [data, onModelMetricsChange])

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
                <p className="analytics-muted">Loading verified analysis data...</p>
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

    // Keep the weekday labels in calendar order.
    // All seven labels are displayed; no observations are fabricated.
    const weekday = data.weekday
        .map(row => ({
            day: row.day_name.trim(),
            passengers: number(row.total_passengers),
        }))
        .sort(
            (a, b) =>
                weekdayOrder.indexOf(a.day) - weekdayOrder.indexOf(b.day),
        )

    // Normalize the source values and combine them into exactly two
    // categories so that numeric and text-based CSV encodings both work.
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
        {
            period: 'Weekday',
            passengers: weekendTotals.get('Weekday') ?? 0,
        },
        {
            period: 'Weekend',
            passengers: weekendTotals.get('Weekend') ?? 0,
        },
    ].filter(entry => entry.passengers > 0)

    const monthly = data.monthly.map(row => ({
        month: row.month_name,
        passengers: number(row.total_passengers),
    }))

    const routes = data.routes.map(row => ({
        route: row.bus_route,
        passengers: number(row.total_passengers),
    }))

    const routePerformance = data.routePerformance.map(row => ({
        route: row.bus_route,
        mae: number(row.model_mae),
        baseline: number(row.baseline_mae),
        wape: number(row.model_wape_percent),
    }))

    const bottlenecks = [...data.bottlenecks]
        .sort((a, b) => number(a.Priority) - number(b.Priority))
        .slice(0, 10)

    return (
        <>
            <section id="demand" className="panel analytics-panel">
                <div className="panel-heading">
                    <div>
                        <span className="eyebrow">PASSENGER ANALYSIS</span>
                        <h2>Passenger demand patterns</h2>
                        <p>
                            Historical average boardings across the eight selected
                            NYC bus routes.
                        </p>
                    </div>
                </div>

                <div className="analytics-grid">
                    <article className="analytics-card">
                        <h3>Average demand by hour</h3>
                        <p>Average boardings per route-hour</p>

                        <div className="chart-area">
                            <ResponsiveContainer width="100%" height="100%">
                                <LineChart
                                    data={hourly}
                                    margin={{ top: 12, right: 16, left: 0, bottom: 4 }}
                                >
                                    <CartesianGrid
                                        stroke={chartColors.grid}
                                        strokeDasharray="4 5"
                                        vertical={false}
                                    />
                                    <XAxis
                                        dataKey="hour"
                                        interval={2}
                                        tick={axisTick}
                                        axisLine={false}
                                        tickLine={false}
                                    />
                                    <YAxis
                                        tick={axisTick}
                                        axisLine={false}
                                        tickLine={false}
                                        width={48}
                                    />
                                    <Tooltip
                                        contentStyle={tooltipStyle}
                                        labelStyle={{ color: '#e8f4ff' }}
                                    />
                                    <Line
                                        type="monotone"
                                        dataKey="passengers"
                                        name="Average boardings"
                                        stroke={chartColors.cyan}
                                        strokeWidth={3.5}
                                        dot={false}
                                        activeDot={{
                                            r: 7,
                                            fill: chartColors.cyan,
                                            stroke: '#ffffff',
                                            strokeWidth: 2,
                                        }}
                                    />
                                </LineChart>
                            </ResponsiveContainer>
                        </div>
                    </article>

                    <article className="analytics-card">
                        <h3>Average demand by weekday</h3>
                        <p>Average boardings per route-hour</p>

                        <div className="chart-area">
                            <ResponsiveContainer width="100%" height="100%">
                                <BarChart
                                    data={weekday}
                                    margin={{ top: 12, right: 10, left: 0, bottom: 18 }}
                                >
                                    <CartesianGrid
                                        stroke={chartColors.grid}
                                        strokeDasharray="4 5"
                                        vertical={false}
                                    />
                                    <XAxis
                                        dataKey="day"
                                        interval={0}
                                        minTickGap={0}
                                        angle={-20}
                                        textAnchor="end"
                                        height={55}
                                        tick={axisTick}
                                        axisLine={false}
                                        tickLine={false}
                                    />
                                    <YAxis
                                        tick={axisTick}
                                        axisLine={false}
                                        tickLine={false}
                                        width={48}
                                    />
                                    <Tooltip contentStyle={tooltipStyle} />
                                    <Bar
                                        dataKey="passengers"
                                        name="Average boardings"
                                        radius={[7, 7, 0, 0]}
                                        maxBarSize={42}
                                    >
                                        {weekday.map((entry, index) => (
                                            <Cell
                                                key={entry.day || index}
                                                fill={palette[index % palette.length]}
                                            />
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
                                    <Pie
                                        data={weekend}
                                        dataKey="passengers"
                                        nameKey="period"
                                        cx="50%"
                                        cy="48%"
                                        innerRadius="48%"
                                        outerRadius="74%"
                                        paddingAngle={5}
                                        stroke="none"
                                        label={({ name, percent }) =>
                                            `${name} ${((percent ?? 0) * 100).toFixed(1)}%`
                                        }
                                        labelLine={{
                                            stroke: chartColors.axis,
                                        }}
                                    >
                                        {weekend.map(entry => (
                                            <Cell
                                                key={entry.period}
                                                fill={
                                                    entry.period === 'Weekday'
                                                        ? chartColors.cyan
                                                        : chartColors.violet
                                                }
                                            />
                                        ))}
                                    </Pie>

                                    <Tooltip
                                        contentStyle={tooltipStyle}
                                        formatter={value => [
                                            Number(value).toFixed(1),
                                            'Average boardings',
                                        ]}
                                    />

                                    <Legend
                                        wrapperStyle={legendStyle}
                                        formatter={value => (
                                            <span style={{ color: '#d5e5f7' }}>
                                                {value}
                                            </span>
                                        )}
                                    />
                                </PieChart>
                            </ResponsiveContainer>
                        </div>
                    </article>

                    <article className="analytics-card">
                        <h3>Monthly demand trend</h3>
                        <p>Average boardings per route-hour</p>

                        <div className="chart-area">
                            <ResponsiveContainer width="100%" height="100%">
                                <AreaChart
                                    data={monthly}
                                    margin={{ top: 12, right: 16, left: 0, bottom: 4 }}
                                >
                                    <defs>
                                        <linearGradient
                                            id="monthlyDemandFill"
                                            x1="0"
                                            y1="0"
                                            x2="0"
                                            y2="1"
                                        >
                                            <stop
                                                offset="0%"
                                                stopColor={chartColors.pink}
                                                stopOpacity={0.75}
                                            />
                                            <stop
                                                offset="55%"
                                                stopColor={chartColors.violet}
                                                stopOpacity={0.35}
                                            />
                                            <stop
                                                offset="95%"
                                                stopColor={chartColors.blue}
                                                stopOpacity={0.02}
                                            />
                                        </linearGradient>
                                    </defs>

                                    <CartesianGrid
                                        stroke={chartColors.grid}
                                        strokeDasharray="4 5"
                                        vertical={false}
                                    />

                                    <XAxis
                                        dataKey="month"
                                        interval="preserveStartEnd"
                                        tick={axisTick}
                                        axisLine={false}
                                        tickLine={false}
                                    />

                                    <YAxis
                                        tick={axisTick}
                                        axisLine={false}
                                        tickLine={false}
                                        width={48}
                                    />

                                    <Tooltip contentStyle={tooltipStyle} />

                                    <Area
                                        type="monotone"
                                        dataKey="passengers"
                                        name="Average boardings"
                                        stroke={chartColors.pink}
                                        strokeWidth={3}
                                        fill="url(#monthlyDemandFill)"
                                        activeDot={{
                                            r: 6,
                                            fill: chartColors.amber,
                                            stroke: '#ffffff',
                                            strokeWidth: 2,
                                        }}
                                    />
                                </AreaChart>
                            </ResponsiveContainer>
                        </div>
                    </article>
                </div>

                <article className="analytics-card analytics-wide">
                    <h3>Average demand by bus route</h3>
                    <p>Average boardings per route-hour</p>

                    <div className="chart-area chart-tall">
                        <ResponsiveContainer width="100%" height="100%">
                            <BarChart
                                data={routes}
                                layout="vertical"
                                margin={{ top: 8, right: 28, left: 8, bottom: 4 }}
                            >
                                <CartesianGrid
                                    stroke={chartColors.grid}
                                    strokeDasharray="4 5"
                                    horizontal={false}
                                />

                                <XAxis
                                    type="number"
                                    tick={axisTick}
                                    axisLine={false}
                                    tickLine={false}
                                />

                                <YAxis
                                    type="category"
                                    dataKey="route"
                                    width={65}
                                    tick={axisTick}
                                    axisLine={false}
                                    tickLine={false}
                                />

                                <Tooltip contentStyle={tooltipStyle} />

                                <Bar
                                    dataKey="passengers"
                                    name="Average boardings"
                                    radius={[0, 7, 7, 0]}
                                    maxBarSize={25}
                                >
                                    {routes.map((entry, index) => (
                                        <Cell
                                            key={entry.route}
                                            fill={palette[index % palette.length]}
                                        />
                                    ))}
                                </Bar>
                            </BarChart>
                        </ResponsiveContainer>
                    </div>
                </article>
            </section>

            <section id="model" className="panel analytics-panel">
                <div className="panel-heading">
                    <div>
                        <span className="eyebrow">FORECAST EVALUATION</span>
                        <h2>Demand forecasting performance</h2>
                        <p>
                            Chronological test-set comparison of Extra Trees against
                            the latest-available-demand baseline.
                        </p>
                    </div>
                </div>

                <div className="analytics-metrics">
                    <article className="analytics-metric">
                        <span>EXTRA TREES TEST MAE</span>
                        <strong>
                            {extraTrees ? metric(extraTrees.mae) : 'N/A'}
                        </strong>
                        <small>Average absolute prediction error</small>
                    </article>

                    <article className="analytics-metric">
                        <span>BASELINE TEST MAE</span>
                        <strong>
                            {baseline ? metric(baseline.mae) : 'N/A'}
                        </strong>
                        <small>Latest available demand benchmark</small>
                    </article>

                    <article className="analytics-metric">
                        <span>MAE REDUCTION</span>
                        <strong>{maeImprovement.toFixed(2)}%</strong>
                        <small>Relative to the baseline</small>
                    </article>

                    <article className="analytics-metric">
                        <span>EXTRA TREES WAPE</span>
                        <strong>
                            {extraTrees
                                ? `${metric(extraTrees.wape_percent)}%`
                                : 'N/A'}
                        </strong>
                        <small>Weighted absolute percentage error</small>
                    </article>
                </div>

                <article className="analytics-card analytics-wide">
                    <h3>Test-set model accuracy comparison</h3>
                    <p>
                        Mean Absolute Error (MAE) measures the average absolute
                        difference between predicted and actual passenger demand.
                        Lower values indicate better accuracy.
                    </p>

                    <div className="chart-area">
                        <ResponsiveContainer width="100%" height="100%">
                            <BarChart
                                data={data.modelComparison.map(row => ({
                                    model: row.model,
                                    mae: number(row.mae),
                                }))}
                                margin={{ top: 12, right: 24, left: 8, bottom: 12 }}
                            >
                                <CartesianGrid
                                    stroke={chartColors.grid}
                                    strokeDasharray="4 5"
                                    vertical={false}
                                />

                                <XAxis
                                    dataKey="model"
                                    tick={axisTick}
                                    axisLine={false}
                                    tickLine={false}
                                    interval={0}
                                />

                                <YAxis
                                    tick={axisTick}
                                    axisLine={false}
                                    tickLine={false}
                                    width={55}
                                    label={{
                                        value: 'MAE',
                                        angle: -90,
                                        position: 'insideLeft',
                                        fill: chartColors.axis,
                                        fontSize: 11,
                                    }}
                                />

                                <Tooltip
                                    contentStyle={tooltipStyle}
                                    formatter={value => [
                                        Number(value).toFixed(2),
                                        'Test MAE',
                                    ]}
                                />

                                <Bar
                                    dataKey="mae"
                                    name="Test MAE"
                                    radius={[7, 7, 0, 0]}
                                    maxBarSize={65}
                                >
                                    {data.modelComparison.map(row => (
                                        <Cell
                                            key={row.model}
                                            fill={
                                                row.model === 'Extra Trees'
                                                    ? chartColors.teal
                                                    : chartColors.orange
                                            }
                                        />
                                    ))}
                                </Bar>
                            </BarChart>
                        </ResponsiveContainer>
                    </div>
                </article>

                <article className="analytics-card analytics-wide">
                    <h3>Detailed test-set evaluation</h3>
                    <p>
                        Overall performance of the selected model and the
                        latest-available-demand baseline on the chronological test set.
                    </p>

                    <div className="table-scroll">
                        <table>
                            <thead>
                                <tr>
                                    <th>Model</th>
                                    <th>Selection</th>
                                    <th>MAE</th>
                                    <th>RMSE</th>
                                    <th>WAPE</th>
                                    <th>R²</th>
                                </tr>
                            </thead>

                            <tbody>
                                {data.modelComparison.map(row => (
                                    <tr key={row.model}>
                                        <td><strong>{row.model}</strong></td>
                                        <td>
                                            {row.model === 'Extra Trees'
                                                ? <span className="rank-number">Selected</span>
                                                : 'Baseline'}
                                        </td>
                                        <td>{metric(row.mae)}</td>
                                        <td>{metric(row.rmse)}</td>
                                        <td>{metric(row.wape_percent)}%</td>
                                        <td>{metric(row.r2, 4)}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </article>

                <article className="analytics-card analytics-wide">
                    <h3>Route-level forecasting MAE</h3>
                    <p>
                        Extra Trees compared with the baseline for each route.
                        Lower MAE indicates smaller average prediction errors.
                    </p>

                    <div className="chart-area chart-tall">
                        <ResponsiveContainer width="100%" height="100%">
                            <BarChart
                                data={routePerformance}
                                margin={{ top: 12, right: 18, left: 0, bottom: 4 }}
                            >
                                <CartesianGrid
                                    stroke={chartColors.grid}
                                    strokeDasharray="4 5"
                                    vertical={false}
                                />

                                <XAxis
                                    dataKey="route"
                                    tick={axisTick}
                                    axisLine={false}
                                    tickLine={false}
                                />

                                <YAxis
                                    tick={axisTick}
                                    axisLine={false}
                                    tickLine={false}
                                    width={48}
                                />

                                <Tooltip contentStyle={tooltipStyle} />
                                <Legend wrapperStyle={legendStyle} />

                                <Bar
                                    dataKey="mae"
                                    name="Extra Trees MAE"
                                    fill={chartColors.teal}
                                    radius={[5, 5, 0, 0]}
                                    maxBarSize={38}
                                />

                                <Bar
                                    dataKey="baseline"
                                    name="Baseline MAE"
                                    fill={chartColors.pink}
                                    radius={[5, 5, 0, 0]}
                                    maxBarSize={38}
                                />
                            </BarChart>
                        </ResponsiveContainer>
                    </div>
                </article>

                <div className="table-scroll">
                    <table>
                        <thead>
                            <tr>
                                <th>Route</th>
                                <th>Test records</th>
                                <th>Extra Trees MAE</th>
                                <th>Baseline MAE</th>
                                <th>Extra Trees WAPE</th>
                                <th>R²</th>
                            </tr>
                        </thead>

                        <tbody>
                            {data.routePerformance.map(row => (
                                <tr key={row.bus_route}>
                                    <td><strong>{row.bus_route}</strong></td>
                                    <td>{row.test_records}</td>
                                    <td>{metric(row.model_mae)}</td>
                                    <td>{metric(row.baseline_mae)}</td>
                                    <td>{metric(row.model_wape_percent)}%</td>
                                    <td>{metric(row.model_r2, 4)}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>

                <div className="analytics-disclosure">
                    Extra Trees was selected through the model-selection process.
                    It achieved lower MAE, RMSE and WAPE, and higher R² than the
                    latest-available-demand baseline on the current test set.
                    This comparison does not establish test-set superiority over
                    Random Forest. These are historical test-set results, not live
                    prediction guarantees. The baseline uses the latest demand
                    observation available under the model's historical availability
                    policy.
                </div>
            </section>

            <section id="bottlenecks" className="panel analytics-panel">
                <div className="panel-heading">
                    <div>
                        <span className="eyebrow">SPEED ANALYSIS</span>
                        <h2>Historical bottleneck segments</h2>
                        <p>
                            Highest-priority slow segments ranked using weighted
                            average speed in the source analysis.
                        </p>
                    </div>
                </div>

                <div className="table-scroll">
                    <table>
                        <thead>
                            <tr>
                                <th>Priority</th>
                                <th>Route</th>
                                <th>From stop</th>
                                <th>To stop</th>
                                <th>Weighted speed</th>
                                <th>Trip count</th>
                                <th>Hours analysed</th>
                            </tr>
                        </thead>

                        <tbody>
                            {bottlenecks.map(row => (
                                <tr key={`${row.Priority}-${row.Route}`}>
                                    <td>
                                        <span className="rank-number">
                                            {row.Priority}
                                        </span>
                                    </td>
                                    <td><strong>{row.Route}</strong></td>
                                    <td>{row['From Stop']}</td>
                                    <td>{row['To Stop']}</td>
                                    <td>
                                        {metric(
                                            row['Overall Weighted Average Speed (mph)'],
                                            3,
                                        )} mph
                                    </td>
                                    <td>
                                        {number(row.Total_Trip_Count).toLocaleString(
                                            'en-US',
                                        )}
                                    </td>
                                    <td>{row.Hours_Analyzed}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>

                <div className="analytics-disclosure">
                    Segment speeds are historical observations from the project's
                    speed analysis. They are not real-time traffic speeds or
                    guaranteed future travel times.
                </div>
            </section>
        </>
    )
}

export default Analytics
