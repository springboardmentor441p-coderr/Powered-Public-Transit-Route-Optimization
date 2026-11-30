# RouteRanker – Powered Public Transit Route Optimization

**An intelligent public transportation analytics and decision-support platform for passenger demand forecasting, service alignment analysis, and potential transit bottleneck identification.**

---

## 1. Introduction

Public transportation plays an important role in the daily lives of millions of people. However, planning an efficient transportation system is challenging because passenger demand changes throughout the day, traffic conditions affect vehicle movement, and planned services may not always reflect passenger requirements.

**RouteRanker** is a data-driven public transportation analysis and route optimization project developed using New York City (NYC) bus transportation data.

The project combines historical passenger ridership, machine learning, planned bus schedules, and bus-speed observations to understand transportation patterns and support better service-planning decisions.

It provides an interactive web dashboard where users can explore passenger demand, compare forecasting methods, examine demand and schedule profiles, investigate potential bottlenecks, and explore hypothetical service-adjustment scenarios.

The main purpose of RouteRanker is to transform transportation data into understandable analytical insights that can support evidence-based public transit planning.

### Project at a Glance

| Item | Description |
|---|---|
| Project name | RouteRanker |
| Project domain | Public Transportation Analytics |
| Geographical scope | New York City, USA |
| Transport mode | Bus transportation |
| Selected routes | 8 NYC bus routes |
| Forecasting target | Hourly passenger demand |
| Frontend | React, TypeScript, Vite |
| Backend | Python, FastAPI |
| Database | PostgreSQL |
| Machine learning | Scikit-learn |
| Visualization | Recharts |

---

## 2. Project Objectives

The main objectives of RouteRanker are:

1. Analyze historical passenger ridership across selected NYC bus routes.
2. Understand passenger demand patterns by hour, day, and month.
3. Identify peak-demand and low-demand periods.
4. Develop an availability-aware passenger demand forecasting system.
5. Compare machine-learning predictions with statistical forecasting baselines.
6. Evaluate model performance using appropriate forecasting metrics.
7. Investigate the relationship between passenger demand and planned bus schedules.
8. Identify matched and unmatched demand and schedule profiles.
9. Examine bus-speed information to identify potential traffic bottlenecks.
10. Explore hypothetical service-adjustment scenarios.
11. Present analytical results through an interactive web application.
12. Provide backend API and database support for transportation data and forecasting functionality.

---

## 3. Main Features

### 3.1 Passenger Demand Analysis

Passenger demand analysis is one of the primary components of RouteRanker.

The system processes historical hourly ridership data to understand how passenger usage changes across different routes and time periods.

The analysis includes:

- Hourly passenger demand patterns.
- Weekday passenger demand.
- Weekend passenger demand.
- Monthly demand patterns.
- Route-level passenger demand comparisons.
- Peak and off-peak demand periods.
- High-demand and low-demand periods.

These analyses help identify when and where passengers use public transportation most frequently.

### 3.2 Passenger Demand Forecasting

RouteRanker uses machine learning to estimate hourly passenger demand for selected bus routes.

The forecasting target is:

`total_passengers`

The project uses an Extra Trees Regressor as its selected machine-learning model.

The model uses the following features:

| Feature | Description |
|---|---|
| `bus_route` | Selected bus route |
| `hour` | Hour of the target day |
| `day_of_week` | Day of the week |
| `day_of_month` | Calendar day of the month |
| `month` | Month of the year |
| `is_weekend` | Indicates whether the target date is a weekend |
| `demand_latest_available` | Latest eligible historical passenger demand |
| `historical_observation_age_hours` | Age of the latest eligible historical observation |

The forecasting system follows an availability-aware approach. This means it considers when historical observations would have become available instead of assuming that every recorded observation could be used immediately.

### 3.3 Availability-Aware Forecasting

In real transportation systems, historical data may be published after a delay.

Using information that was not available at the time of prediction can lead to unrealistic forecasting results.

To address this issue, RouteRanker applies a seven-day publication-delay assumption.

The forecasting approach follows these rules:

- The prediction issue time is defined as the beginning of the target hour.
- Historical observations are selected using their availability timestamps.
- The latest eligible historical demand is used as a model feature.
- The age of the selected historical observation is also included.
- The model does not simply use the previous row as its historical lag.

The seven-day delay is an experimental assumption used in this project. It is not a verified guarantee of the actual MTA publication schedule.

### 3.4 Forecasting Model Comparison

A machine-learning model should not be considered effective only because it produces predictions. Its performance should also be compared with simpler forecasting approaches.

RouteRanker evaluates four methods:

1. Extra Trees Regressor.
2. Latest Available Baseline.
3. Two-Week Same-Hour Baseline.
4. Availability-Aware Seasonal Average.

All four methods are evaluated on the same common test records.

The following metrics are used:

| Metric | Explanation |
|---|---|
| MAE | Mean Absolute Error. Measures the average absolute difference between actual and predicted passenger demand. |
| RMSE | Root Mean Squared Error. Gives greater importance to larger prediction errors. |
| WAPE | Weighted Absolute Percentage Error. Measures total absolute prediction error relative to total actual demand. |
| Mean Error | Measures average signed prediction error. Positive values indicate overprediction on average, while negative values indicate underprediction. |

#### Test-set forecasting results

The four forecasting methods were compared using 17,168 common test records.

| Forecasting method | MAE | RMSE | WAPE |
|---|---:|---:|---:|
| Extra Trees | 63.77 | 100.07 | 11.93% |
| Latest Available Baseline | 142.11 | 220.73 | 26.58% |
| Two-Week Same-Hour Baseline | 69.38 | 117.29 | 12.98% |
| Availability-Aware Seasonal Average | **59.77** | **98.47** | **11.18%** |

The Availability-Aware Seasonal Average achieved the lowest MAE, RMSE, and WAPE among the evaluated methods.

Extra Trees remains the selected machine-learning model. It achieved a test MAE of 63.77, approximately 55.13% lower than the Latest Available Baseline.

This comparison demonstrates the importance of evaluating machine-learning models against meaningful statistical baselines.

The project also includes detailed forecasting performance breakdowns by:

- Route.
- Hour.
- Day type.
- Passenger demand level.

These breakdowns help identify differences in forecasting performance across different operating conditions.

### 3.5 Forecasting Bias Analysis

Forecasting accuracy is not the only important consideration. It is also useful to understand whether a model tends to predict more passengers or fewer passengers than were actually observed.

RouteRanker includes forecasting error and bias analysis.

Mean Error is calculated as:

`Predicted Demand - Actual Demand`

Interpretation:

- Positive mean error indicates average overprediction.
- Negative mean error indicates average underprediction.
- A value close to zero indicates a smaller average signed error.

The project presents overall and route-level forecasting bias to help users understand systematic prediction tendencies.

### 3.6 Demand and Schedule Alignment Analysis

RouteRanker includes an analysis of historical passenger demand profiles and planned bus schedule profiles.

The objective is to investigate whether planned service frequency appears consistent with observed passenger demand patterns.

The analysis includes:

- Demand profile construction.
- Schedule profile construction.
- Route-level profile comparison.
- Matched demand and schedule profiles.
- Unmatched demand profiles.
- Unmatched schedule profiles.
- Excluded schedule profiles.
- Relative demand and service comparisons.

An important distinction is maintained throughout the analysis:

**GTFS schedules represent planned public transportation services. They do not confirm that the scheduled trips were actually completed.**

The available historical demand and schedule profiles also have different date coverage. Therefore, the results must be interpreted as a profile-based analysis with a documented temporal coverage limitation, not as a fully synchronized comparison of actual passenger demand and completed bus services.

### 3.7 Traffic Bottleneck Analysis

Bus traffic conditions can influence travel time, reliability, and service performance.

RouteRanker uses available bus-speed observations to identify route segments with comparatively low observed speeds.

Some identified examples include:

- M15 – 2 Av / E 50 to E 33.
- Q58 – Corona / Junction to Grand / Queens.
- M101 – 3 Av / E 42 to E 67.

These locations are treated as potential bottleneck segments based on the available speed observations.

A low observed speed does not independently establish the reason for a delay. Traffic congestion, passenger boarding, road conditions, stops, and other operational factors may affect vehicle speed.

### 3.8 Scenario Simulation

RouteRanker includes an interactive scenario simulation interface for exploring hypothetical service adjustments.

Users can examine different service-adjustment assumptions and their potential effects on the modeled relationship between passenger demand and planned service.

Scenario analysis is intended to support exploration of possible planning decisions.

The simulations are hypothetical. They do not represent actual changes made by a transportation authority, and their outputs should not be interpreted as guaranteed operational improvements.

Original historical passenger observations and traffic measurements remain unchanged when a scenario is adjusted.

---

## 4. Dataset and Data Sources

RouteRanker uses publicly available transportation data related to New York City.

### 4.1 NYC MTA Passenger Ridership Data

The project uses the NYC MTA Bus Hourly Ridership dataset.

**Dataset identifier:** `gxb3-akrn`

**Source:** [NYC Open Data](https://data.cityofnewyork.us/)

The dataset provides hourly bus ridership information used for passenger demand analysis and forecasting.

#### Selected Bus Routes

The project focuses on eight routes:

| Route | Network |
|---|---|
| B6 | Brooklyn |
| BX12+ | Bronx |
| M101 | Manhattan |
| M15 | Manhattan |
| M15+ | Manhattan |
| Q27 | Queens |
| Q44+ | Queens |
| Q58 | Queens |

#### Dataset Summary

| Description | Value |
|---|---:|
| Raw dataset records | 116,928 |
| Cleaned dataset records | 115,776 |
| Selected routes | 8 |
| Records per route after cleaning | 14,472 |
| Calendar dates | 603 |
| Start date | January 1, 2025 |
| End date | September 1, 2026 |

The raw dataset contained 116,928 records.

After data-quality assessment, 1,152 suspected complete-zero records associated with January 10–15, 2026, were removed, resulting in 115,776 cleaned records.

These records were excluded based on the project's data-quality assessment. They should not be interpreted as confirmed zero passenger demand.

### 4.2 GTFS Schedule Data

The project uses General Transit Feed Specification (GTFS) data to analyze planned public transportation services.

GTFS is a standard format used to describe public transit routes, stops, trips, and schedules.

**Source:** [MTA Developer Resources](https://new.mta.info/developers)

The available feeds are organized by service area and include bus schedule information used to construct route-level schedule profiles.

### 4.3 Bus-Speed Data

The project also uses available bus-speed observations to examine potential traffic bottlenecks.

The speed information is used to identify route segments with comparatively low observed speeds.

The analysis depends on the coverage, quality, and interpretation of the available observations.

### 4.4 Data Quality and Coverage

The project includes data cleaning and validation to improve the reliability of subsequent analysis.

Important considerations include:

- Historical observations may be published after a delay.
- Different datasets may cover different time periods.
- GTFS schedules represent planned service rather than completed trips.
- Some demand and schedule profiles cannot be matched.
- The ridership observations used in this project do not provide borough values.
- Low bus speed alone does not establish the cause of a traffic bottleneck.

These limitations are documented to ensure that the analytical results are interpreted correctly.

---

## 5. Data Processing and Forecasting Methodology

### 5.1 Data Cleaning

The passenger ridership dataset is processed before analysis and model development.

The data preparation process includes:

- Checking required columns.
- Converting timestamps into datetime format.
- Checking missing values.
- Identifying duplicate observations.
- Checking negative passenger counts.
- Investigating suspicious complete-zero records.
- Organizing observations by route and timestamp.

The cleaned dataset is then used for demand analysis and feature engineering.

### 5.2 Feature Engineering

Feature engineering converts the historical ridership data into meaningful inputs for the forecasting model.

The project creates calendar-based features and availability-aware historical demand features.

The forecasting feature dataset contains 114,424 records.

The historical demand feature is selected using timestamp availability rather than simply taking the previous row.

This helps ensure that the model uses information that satisfies the project's availability policy.

### 5.3 Chronological Dataset Splitting

The forecasting feature dataset is divided into training, validation, and testing periods in chronological order.

| Dataset | Records |
|---|---:|
| Training | 80,096 |
| Validation | 17,160 |
| Testing | 17,168 |
| **Total** | **114,424** |

The date ranges are:

| Dataset | Start | End |
|---|---|---|
| Training | January 8, 2025, 01:00 | March 7, 2026, 04:00 |
| Validation | March 7, 2026, 05:00 | June 4, 2026, 13:00 |
| Testing | June 4, 2026, 14:00 | September 1, 2026, 23:00 |

The training period is used to fit the model.

The validation period is used for model selection.

The test period is reserved for final evaluation.

This approach better represents the real forecasting situation, where historical data is used to predict future demand.

### 5.4 Model Selection and Evaluation

The Extra Trees Regressor is the selected machine-learning forecasting model.

The project also evaluates simpler forecasting baselines to understand whether the machine-learning model provides meaningful improvements.

The final test results are reported separately from validation results.

This distinction helps avoid presenting model-selection results as final test performance.

---

## 6. System Architecture

RouteRanker follows a frontend-backend-database architecture.

The frontend provides the interactive user interface. The backend handles API requests and forecasting operations. PostgreSQL stores structured transportation data.

### Technology Stack

| Component | Technology | Purpose |
|---|---|---|
| Frontend | React | User interface |
| Programming language | TypeScript | Frontend development |
| Build tool | Vite | Development and production builds |
| Chart library | Recharts | Data visualization |
| Backend | FastAPI | API services |
| Backend language | Python | Data processing and model execution |
| Database | PostgreSQL | Structured data storage |
| Machine learning | Scikit-learn | Passenger demand forecasting |
| Data processing | Pandas | Data cleaning and analysis |
| Model storage | Joblib | Saving and loading the trained model |
| Transit schedules | GTFS | Planned service information |

### Architecture Diagram

```text
                  PUBLIC DATA SOURCES
                           |
              +------------+------------+
              |            |            |
           Ridership      GTFS        Bus-Speed
             Data       Schedules       Data
              |            |            |
              +------------+------------+
                           |
                    DATA PROCESSING
                           |
             +-------------+-------------+
             |             |             |
        Demand Analysis  Schedule     Bottleneck
        and Features     Analysis      Analysis
             |
       Demand Forecasting
             |
       Model Evaluation
             |
        PostgreSQL
             |
           FastAPI
             |
      React + TypeScript
             |
       ROUTERANKER WEB
          DASHBOARD
```

---

## 7. Backend API and Database

The project uses FastAPI to provide backend services and PostgreSQL to store structured data.

### 7.1 PostgreSQL Database

The database is named:

`routeranker`

The main database tables include:

| Table | Purpose |
|---|---|
| `dataset_versions` | Stores dataset version information. |
| `ridership_observations` | Stores historical passenger ridership observations. |
| `model_registry` | Stores model registration information. |
| `demand_forecasts` | Stores generated passenger demand forecasts. |

### 7.2 FastAPI Backend

The backend provides endpoints for application health, route information, data coverage, and forecasting-related functionality.

Examples of available endpoints include:

| Endpoint | Purpose |
|---|---|
| `/` | Returns basic API information. |
| `/health` | Checks backend health and loaded resources. |
| `/api/routes` | Provides supported bus routes. |
| `/api/data/coverage` | Provides information about data coverage. |
| `/predict` | Accepts a route and timestamp for passenger demand prediction. |

The interactive API documentation can be accessed locally at:

`http://localhost:8000/docs`

---

## 8. Interactive Web Dashboard

The RouteRanker frontend provides a visual interface for exploring the project's analytical results.

The dashboard brings together multiple analytical components so users can understand the results without manually examining every data file.

The main areas include:

- Passenger demand analysis.
- Hourly, weekday, weekend, and monthly demand patterns.
- Route comparisons.
- Forecasting model evaluation.
- Forecasting performance breakdowns.
- Forecasting bias analysis.
- Demand and schedule alignment.
- Potential traffic bottlenecks.
- Scenario simulation.
- Data coverage and analytical evidence.

The dashboard is designed to make transportation data easier to understand for both technical and non-technical users.

---

## 9. Repository Structure

The repository is organized into separate directories for the frontend, backend, data, scripts, model artifacts, and reports.

```text
Powered-Public-Transit-Route-Optimization/
│
├── backend/
│   └── app/
│       ├── api/
│       │   ├── coverage.py
│       │   ├── ranking.py
│       │   └── routes.py
│       ├── core/
│       │   └── database.py
│       └── main.py
│
├── charts/
│
├── data/
│   ├── analysis_v2/
│   ├── evaluation_v2/
│   └── gtfs/
│
├── frontend/
│   ├── public/
│   │   └── data/
│   │       ├── analysis_v2/
│   │       ├── evaluation_v2/
│   │       └── relative_demand_schedule_analysis.csv
│   └── src/
│       ├── Analytics.tsx
│       ├── Analytics.css
│       ├── App.tsx
│       ├── App.css
│       ├── RouteComparison.tsx
│       ├── RouteComparison.css
│       ├── ScenarioSimulation.tsx
│       └── ScenarioSimulation.css
│
├── models/
│   ├── demand_model_metadata.json
│   └── extra_trees_demand_model.joblib
│
├── reports/
│   ├── model_diagnostics_report.md
│   └── demand_schedule_alignment_analysis.md
│
├── scripts/
│   ├── compare_demand_with_gtfs_schedule_v2.py
│   └── evaluate_forecast_baselines_v2.py
│
├── .gitignore
├── LICENSE
└── README.md
```

*This is a simplified representation of the main project structure. Additional datasets, scripts, configuration files, and supporting components are also included in the repository.*

---

## 10. Installation and Local Setup

The following instructions describe how to prepare the project for local development.

### 10.1 Prerequisites

Install the following software:

- Python 3.10 or a compatible version.
- Node.js and npm.
- PostgreSQL.
- Git.

### 10.2 Clone the Repository

```bash
git clone https://github.com/springboardmentor441p-coderr/Powered-Public-Transit-Route-Optimization.git
```

Navigate to the project directory:

```bash
cd Powered-Public-Transit-Route-Optimization
```

### 10.3 Prepare the Python Environment

Create a virtual environment:

```bash
python -m venv .venv
```

Activate it on Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Install the backend packages:

```bash
pip install fastapi uvicorn pandas joblib scikit-learn "psycopg[binary]" pydantic
```

These are the principal packages used by the backend. If additional imports are introduced, install their corresponding dependencies as well.

### 10.4 Configure PostgreSQL

Create a PostgreSQL database named:

`routeranker`

The backend reads its connection information from environment variables.

The default connection configuration is:

```text
host=127.0.0.1
port=5432
dbname=routeranker
user=postgres
```

Set the database password in the Windows PowerShell session:

```powershell
$env:DB_PASSWORD="your_postgresql_password"
```

Alternatively, configure `DATABASE_URL` if a different connection string is required.

Do not commit database passwords or other private credentials to GitHub.

The required database tables and data must be initialized before using database-dependent functionality.

### 10.5 Prepare Backend Model Resources

The backend expects the following files:

```text
models/
├── extra_trees_demand_model.joblib
└── demand_model_metadata.json
```

It also expects the forecasting feature dataset at:

```text
data/demand_forecasting_features.csv
```

The model artifact and feature dataset must be available locally before starting the backend.

Large model artifacts and some datasets may be excluded from Git. A fresh repository clone may therefore require these resources to be obtained or generated separately.

### 10.6 Start the Backend

From the project root, run:

```bash
python -m uvicorn backend.app.main:app --reload
```

The backend will normally be available at:

`http://localhost:8000`

Open the API documentation at:

`http://localhost:8000/docs`

Check the health endpoint:

`http://localhost:8000/health`

A successful health response indicates that the required model and feature resources have loaded.

### 10.7 Install Frontend Dependencies

Open a separate terminal and navigate to the frontend directory:

```bash
cd frontend
```

Install the packages:

```bash
npm install
```

### 10.8 Start the Frontend

Run:

```bash
npm run dev
```

The Vite development server normally starts at:

`http://localhost:5173`

Make sure the frontend is configured to communicate with the correct backend address.

### 10.9 Build the Frontend

To create a production build:

```bash
npm run build
```

The build runs TypeScript checking followed by the Vite production build.

---

## 11. Analysis Scripts and Project Outputs

RouteRanker includes scripts and output files to support reproducibility and further examination of the analytical results.

### Important Analysis Scripts

| Script | Description |
|---|---|
| `compare_demand_with_gtfs_schedule_v2.py` | Compares passenger demand profiles with planned GTFS schedule profiles. |
| `evaluate_forecast_baselines_v2.py` | Evaluates forecasting approaches and generates comparison results. |

### Important Output Directories

| Directory | Description |
|---|---|
| `data/analysis_v2/` | Demand and schedule comparison outputs, including matched, unmatched, and excluded profiles. |
| `data/evaluation_v2/` | Forecasting evaluation results and performance breakdowns. |
| `frontend/public/data/` | Data files used by the frontend dashboard. |
| `reports/` | Project analysis and diagnostic reports. |
| `models/` | Trained forecasting model and metadata. |

The analysis scripts and reports help users understand how the results were produced and what assumptions were applied.

---

## 12. Limitations and Important Considerations

The results produced by RouteRanker depend on the quality, coverage, and assumptions of the available data.

The following limitations should be considered when interpreting the results.

### 12.1 Selected Route Coverage

The analysis focuses on eight selected NYC bus routes. The findings should not automatically be generalized to every bus route in New York City or other transportation networks.

### 12.2 Publication Delay Assumption

The seven-day historical publication delay is an experimental assumption used for forecasting. It is not a verified guarantee of the actual MTA data publication process.

### 12.3 Planned and Actual Bus Services

GTFS schedules describe planned services. They do not establish whether a bus actually operated or completed its scheduled journey.

### 12.4 Different Dataset Periods

Historical passenger demand and available GTFS schedule profiles cover different date ranges. The demand and schedule analysis therefore has a temporal coverage limitation.

### 12.5 Unmatched Records

Some demand and schedule profiles cannot be matched. These records are documented separately rather than being silently treated as valid comparisons.

### 12.6 Traffic Bottleneck Interpretation

Low observed bus speed can indicate a potential bottleneck, but it does not independently establish the reason for the reduced speed.

### 12.7 Scenario Simulation

Scenario outputs are hypothetical and depend on the assumptions used in the simulation. They should not be interpreted as actual implemented transportation changes or guaranteed improvements.

### 12.8 Forecasting Performance

Overall forecasting metrics do not describe every route and time period equally. Route-level and other detailed performance breakdowns should also be considered.

---

## 13. Future Enhancements

Possible future improvements include:

- Expanding the analysis to additional bus routes and transit networks.
- Integrating more recent and consistently matched passenger demand and GTFS data.
- Incorporating actual completed-trip and vehicle arrival information.
- Improving the use of traffic and operational data.
- Evaluating additional forecasting approaches.
- Adding prediction uncertainty and confidence intervals.
- Improving scenario simulation with additional operational constraints.
- Expanding automated testing and deployment.
- Introducing continuous data-quality and model-performance monitoring.

These are potential future development directions, not claims that the functionality has already been implemented.

---

## 14. Conclusion

RouteRanker demonstrates how public transportation data, machine learning, schedule analysis, and interactive visualization can be combined into a unified transit analytics platform.

The project examines passenger demand patterns, evaluates forecasting methods, investigates the relationship between demand and planned bus services, and identifies potential traffic bottlenecks.

By combining analytical results with clear explanations of data limitations and assumptions, RouteRanker aims to support more transparent and evidence-based public transportation planning.

---

## 15. Project Information

| Item | Details |
|---|---|
| Project | Powered Public Transit Route Optimization |
| Application name | RouteRanker |
| Domain | Data Science and Public Transportation Analytics |
| Location | New York City, USA |
| Frontend | React, TypeScript, Vite |
| Backend | Python, FastAPI |
| Database | PostgreSQL |
| Machine Learning | Scikit-learn |
| Repository | [GitHub Repository](https://github.com/springboardmentor441p-coderr/Powered-Public-Transit-Route-Optimization) |

**Data sources:**

- [NYC Open Data](https://data.cityofnewyork.us/)
- [MTA Developer Resources](https://new.mta.info/developers)

---

*RouteRanker is an academic and technical decision-support project developed using publicly available transportation data. Its findings are intended for analytical and planning purposes.*