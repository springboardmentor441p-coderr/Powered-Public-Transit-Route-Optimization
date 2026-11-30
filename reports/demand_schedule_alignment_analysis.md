# Demand–GTFS Schedule Alignment Analysis

**Project:** Powered Public Transit Route Optimization
**Scope:** NYC Bus Routes
**Analysis version:** V2
**Report date:** 29 November 2026

## 1. Objective

This analysis compares historical passenger demand patterns with scheduled bus service patterns for eight selected New York City bus routes.

The objective is to identify hours and day types where the relative distribution of passenger demand differs from the relative distribution of scheduled trip starts. These differences can help identify potential areas for further service-planning investigation.

This is an aggregated profile-level comparison. It does not establish that scheduled trips were operated, measure actual vehicle availability, or prove that a particular schedule caused a demand or service gap.

## 2. Scope and Routes

The analysis covers eight NYC bus routes:

- B6
- BX12+
- M101
- M15
- M15+
- Q27
- Q44+
- Q58

The same route set is used for both demand and GTFS schedule profiles.

## 3. Data Sources

### 3.1 Historical Passenger Demand

Historical passenger demand is based on the NYC MTA hourly ridership dataset, dataset identifier `gxb3-akrn`.

The demand evaluation dataset contains **17,168 hourly records** across the eight selected routes.

The evaluation period is:

- **Start:** 4 June 2026, 14:00
- **End:** 1 September 2026, 23:00

The demand profiles aggregate available hourly observations by route, service hour, and day type.

### 3.2 GTFS Scheduled Service

Scheduled service information is derived from the selected MTA GTFS bus feeds.

The GTFS schedule profile covers:

- **Start date:** 12 October 2026
- **End date:** 2 January 2027
- **Routes:** 8
- **Feeds:** 4
- **Schedule profile rows:** 627

GTFS data represents planned service from published schedules. It does not establish that trips were actually completed or operated as scheduled.

## 4. Data Preparation and Matching

### 4.1 Demand Profile Preparation

Hourly demand observations were grouped by bus route, service hour, and day type.

The resulting demand profile contains **384 rows**, covering the eight routes and two ordinary day types.

### 4.2 Schedule Profile Preparation

GTFS scheduled trip starts were aggregated using the corresponding route, service hour, and day-type dimensions.

The resulting schedule profiles were separated into ordinary weekday/weekend profiles and excluded profiles.

There are **384 ordinary schedule profile rows** used in the main comparison. An additional **243 schedule profiles** were retained separately because they represented holiday or nonstandard-hour service profiles outside the ordinary weekday/weekend comparison.

### 4.3 Matching Results

Demand and ordinary schedule profiles were matched using:

- Bus route
- Service hour
- Day type

The matching results are:

| Metric | Result |
|---|---:|
| Demand records | 17,168 |
| Demand profile rows | 384 |
| Ordinary schedule profile rows | 384 |
| Matched profiles | 384 |
| Demand-only profiles | 0 |
| Schedule-only profiles | 0 |
| Matched routes | 8 |
| Matched weekday/weekend profiles | 2 |
| Excluded schedule profiles | 243 |

All 384 ordinary demand profiles have corresponding schedule profiles. No unmatched demand or ordinary schedule profiles remain in the comparison.

## 5. Comparison Methodology

### 5.1 Average Hourly Passenger Demand

For each route, service hour, and day type, the analysis calculates the average observed passenger demand across the available historical observations.

This provides an aggregated demand profile that can be compared with the corresponding scheduled-service profile.

### 5.2 Average Scheduled Trip Starts

For each route, service hour, and day type, the analysis calculates the average number of scheduled trip starts from the GTFS schedule data.

This represents planned service frequency rather than completed trips or observed vehicle movements.

### 5.3 Relative Hourly Profile Normalization

To compare hourly demand and scheduled-service patterns despite their different measurement units, the analysis calculates normalized indices separately for each route and day type.

The **relative demand index** is calculated by dividing the average passenger demand for an individual hour by the mean hourly passenger demand across all included hours for the same route and day type, then multiplying the result by 100.

The **relative schedule index** is calculated by dividing the mean scheduled trip starts for an individual hour by the mean hourly scheduled trip starts across all included hours for the same route and day type, then multiplying the result by 100.

An index value of 100 represents the average hourly level for that route and day type. Values above 100 indicate an hour with a value higher than the corresponding average, while values below 100 indicate an hour with a lower value.

The relative alignment gap is calculated as:

**Relative Alignment Gap = Relative Demand Index − Relative Schedule Index**

A positive gap indicates that the hour's relative level of passenger demand is higher than its relative level of scheduled service.

A negative gap indicates that the hour's relative level of scheduled service is higher than its relative level of passenger demand.

A gap near zero indicates relatively similar normalized hourly levels.

The indices and gaps are expressed as index values and index points, respectively. They compare normalized profile patterns, not passenger counts with vehicle counts.

### 5.4 Mean Absolute Alignment Gap

The mean absolute alignment gap is calculated by taking the absolute value of the relative alignment gap for each matched profile and averaging those values across the relevant group.

This provides a summary of the average difference between normalized demand and schedule profiles, without allowing positive and negative differences to cancel each other out.

A larger mean absolute alignment gap indicates a greater difference between the normalized hourly profiles. It does not directly quantify the number of missing buses or passengers left unserved.

## 6. Route-Level Alignment Results

The route-level mean absolute alignment gaps are:

| Route | Mean Absolute Alignment Gap (index points) |
|---|---:|
| M101 | 33.81 |
| M15 | 30.62 |
| Q44+ | 29.36 |
| BX12+ | 21.63 |
| M15+ | 18.11 |
| Q27 | 17.17 |
| B6 | 16.66 |
| Q58 | 15.60 |

M101 has the largest mean absolute alignment gap among the selected routes, followed by M15 and Q44+.

Q58 has the smallest mean absolute alignment gap in this comparison.

These results indicate differences in the normalized hourly distribution of passenger demand and scheduled service. They should be interpreted as profile-alignment findings rather than direct evidence of operational service deficiencies.

## 7. Day-Type Alignment Results

The day-type comparison is:

| Day Type | Mean Absolute Alignment Gap (index points) |
|---|---:|
| Weekday | 25.36 |
| Weekend | 20.38 |

The weekday profiles show a larger mean absolute alignment gap than the weekend profiles.

This indicates that the normalized weekday demand and schedule patterns differ more on average than the corresponding weekend patterns in the selected dataset.

## 8. Hourly Alignment Results

The hourly comparison evaluates the difference between normalized demand and scheduled-service profiles across service hours.

The hourly results are available in `data/analysis_v2/demand_schedule_comparison_v2.csv`. This file contains the route-level hourly demand, scheduled trip starts, normalized indices, and relative alignment gaps.

A positive alignment gap indicates relatively higher demand compared with scheduled service for that hour. A negative alignment gap indicates relatively higher scheduled service compared with demand.

The hourly results should be interpreted together with the route and day-type comparisons rather than as standalone measures of service adequacy.

## 9. Interpretation

The comparison identifies differences between historical passenger-demand patterns and planned scheduled-service patterns across the eight selected routes.

The route-level results show that the degree of profile alignment varies by route. M101, M15, and Q44+ have the largest mean absolute alignment gaps, while Q58 has the smallest.

The day-type comparison also indicates a larger average difference on weekdays than on weekends.

These findings can help prioritize routes and time periods for further investigation. However, a difference between normalized profiles does not necessarily indicate that the service schedule is insufficient. Additional operational information would be needed to assess whether scheduled capacity is appropriate for actual passenger demand.

## 10. Important Limitations

### 10.1 Non-Overlapping Data Periods

The historical passenger-demand evaluation period is 4 June 2026 to 1 September 2026, while the GTFS schedule profile covers 12 October 2026 to 2 January 2027.

The two datasets therefore do not represent the same dates.

This analysis compares aggregated historical demand patterns with a separate GTFS schedule period. It is not a same-date operational validation of passenger demand against scheduled service.

### 10.2 Scheduled Trips Are Not Completed Trips

GTFS represents planned service. It does not confirm whether buses operated, whether trips were cancelled, or whether vehicles experienced delays.

The schedule comparison must not be interpreted as a record of actual completed trips.

### 10.3 Different Measurement Units

Passenger demand is measured in passenger counts, whereas scheduled service is measured in trip starts.

The analysis therefore uses normalized indices to compare profile patterns. The resulting alignment gaps are index points, not passenger counts, trip counts, or percentage-point measures of service capacity.

### 10.4 No Direct Passenger-to-Vehicle Capacity Measurement

The analysis does not contain a direct measurement of vehicle capacity, passenger loads on individual trips, or passenger waiting times.

Consequently, it cannot establish whether a particular scheduled trip has sufficient capacity for the passengers who may use it.

### 10.5 Aggregated Profiles

The analysis uses averages grouped by route, service hour, and day type. Individual trip-level variation and within-hour fluctuations are not represented in the profile comparison.

### 10.6 Excluded Schedule Profiles

The 243 excluded schedule profiles are retained separately and are not included in the ordinary weekday/weekend comparison. These profiles include holiday or nonstandard-hour service patterns and should be considered separately if a dedicated holiday or extended-service analysis is required.

## 11. Conclusion

The demand–GTFS comparison successfully matched all 384 ordinary weekday/weekend route-hour profiles across the eight selected NYC bus routes.

The results show variation in normalized profile alignment across routes and day types. M101 has the largest route-level mean absolute alignment gap at 33.81 index points, while Q58 has the smallest at 15.60 index points. Week
