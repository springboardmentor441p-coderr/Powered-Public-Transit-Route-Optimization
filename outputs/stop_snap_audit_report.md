# RouteRanker Task 3.3: Stop-to-Road Snapping Manual Audit Report

## 1. Reconciled Matching Overview
- **Total Retained GTFS Stops:** 9669
- **Successfully Matched:** 9627 (99.57%)
  - `HIGH_CONFIDENCE`: 7401
  - `MEDIUM_CONFIDENCE`: 2173
  - `LOW_CONFIDENCE`: 53
- **Unmatched (`UNMATCHED`):** 42
- **Reconciliation Check:** `True`

## 2. Snapping Distance Distribution (Matched Stops)
- **Median:** 2.904 m | **Mean:** 4.361 m | **Max:** 99.449 m
- **Within 15 m:** 9367 | **Within 50 m:** 9561 | **50–100 m Review Range:** 66

## 3. Audit Flag Counts
- **Competing Road Candidates (Ambiguous):** 1109
- **Near Divided Carriageways:** 3515
- **Matched Beyond 50 m (Review Range):** 66
- **Terminal / Depot Candidates:** 276

## 4. Sample Stops Near Divided Carriageways (Top 10)
| stop_id | stop_name | osm_way_id | highway | snap_dist_m | compat | heading_diff |
| :--- | :--- | :--- | :--- | :---: | :--- | :---: |
| 20558 | Magadi Road 10th Cross | 170932623 | primary | 0.726 | COMPATIBLE | 1.21 |
| 20559 | Magadi Road 10th Cross | 170931909 | primary | 2.122 | COMPATIBLE | 0.48 |
| 20560 | Wilson Garden 12th Cross | 172899344 | secondary | 0.774 | COMPATIBLE | 0.92 |
| 20561 | Malleshwaram11th Cross | 503491598 | primary | 4.958 | COMPATIBLE | 1.49 |
| 20562 | Malleshwaram 11th Cross | 107221158 | primary | 1.57 | COMPATIBLE | 0.22 |
| 20563 | Wilson Garden 10th Cross | 1150376718 | secondary | 2.882 | COMPATIBLE | 0.37 |
| 20568 | 14th Main HSR Layout | 380707230 | trunk | 1.029 | COMPATIBLE | 1.52 |
| 20569 | HSR Layout 14th Main | 1203851289 | trunk | 0.359 | COMPATIBLE | 0.67 |
| 20570 | Malleshwaram 15th Cross | 503491597 | primary | 2.519 | COMPATIBLE | 0.97 |
| 20571 | BTM Layout 16th Main | 237025639 | trunk | 3.636 | COMPATIBLE | 0.13 |

## 5. Sample Competing-Candidate Ambiguous Stops (Top 10)
| stop_id | stop_name | osm_way_id | highway | snap_dist_m | candidates_within_100m |
| :--- | :--- | :--- | :--- | :---: | :---: |
| 20567 | Peenya 14th cross | 46951290 | secondary | 2.477 | 22 |
| 20572 | BTM Layout 16th Main | 28103491 | tertiary | 2.258 | 52 |
| 20575 | Rajajinagara 1st Block | 1110272737 | primary | 2.647 | 107 |
| 20576 | Rajajinagara 1st Block | 1259763897 | primary | 4.205 | 70 |
| 20605 | Anchepalya | 1262873514 | primary | 3.776 | 115 |
| 20616 | B Narayanapura Ring Road | 376784372 | trunk | 7.355 | 30 |
| 20620 | Bagalagunte | 1387131942 | primary | 1.13 | 77 |
| 20623_PF6 | Banashankari Bus Station - Platform 6 | 497108255 | residential | 56.041 | 65 |
| 20628 | Vishwa Okkaligara Mata Basavanagara | 1163884668 | motorway | 0.605 | 34 |
| 20643 | Bengaluru Dairy Circle | 1148178257 | primary_link | 3.046 | 76 |

## 6. Sample Matched Stops > 50 m (Top 10)
| stop_id | stop_name | osm_way_id | highway | snap_dist_m | status |
| :--- | :--- | :--- | :--- | :---: | :--- |
| 20623_PF2 | Banashankari Bus Station - Platform 2 | 799734783 | residential | 53.095 | LOW_CONFIDENCE |
| 20623_PF5 | Banashankari Bus Station - Platform 5 | 497108255 | residential | 53.79 | MEDIUM_CONFIDENCE |
| 20623_PF6 | Banashankari Bus Station - Platform 6 | 497108255 | residential | 56.041 | MEDIUM_CONFIDENCE |
| 20745 | Depot-13 Kathriguppe | 41192909 | residential | 69.411 | LOW_CONFIDENCE |
| 20925 | Kengeri Bus Station | 1301730663 | trunk | 57.516 | MEDIUM_CONFIDENCE |
| 20925_PF1 | Kengeri Bus Station - Platform 1 | 1301730663 | trunk | 55.7 | LOW_CONFIDENCE |
| 20925_PF2 | Kengeri Bus Station - Platform 2 | 1301730663 | trunk | 71.647 | LOW_CONFIDENCE |
| 20925_PF3 | Kengeri Bus Station - Platform 3 | 1301730663 | trunk | 83.315 | MEDIUM_CONFIDENCE |
| 21166 | Shanthinagara Bus Station | 638928394 | primary | 91.781 | MEDIUM_CONFIDENCE |
| 21166_PF1 | Shanthinagara Bus Station - Platform 1 | 638928394 | primary | 78.195 | LOW_CONFIDENCE |

## 7. Sample Unmatched Stops (Top 15)
| stop_id | stop_name | lat | lon | nearest_road_m | reason |
| :--- | :--- | :---: | :---: | :---: | :--- |
| 21735 | BEL Factory | 13.04887 | 77.55861 | 108.571 | No bus-accessible road within 100.0m (nearest eligible road at 108.6m) |
| 23431 | Bristol Quarters | 12.98855 | 77.66239 | 119.738 | No bus-accessible road within 100.0m (nearest eligible road at 119.7m) |
| 23446 | Kranthiveera Sangolli Rayanna Railway Station | 12.97849 | 77.56986 | 107.027 | No bus-accessible road within 100.0m (nearest eligible road at 107.0m) |
| 24535 | Chikka Puttaiahnapalya | 13.09284 | 77.31818 | 479.41 | No bus-accessible road within 100.0m (nearest eligible road at 479.4m) |
| 24833 | Depot-12 Kengeri | 12.90424 | 77.4727 | 170.072 | No bus-accessible road within 100.0m (nearest eligible road at 170.1m) |
| 24852 | Depot-30 Puttenahalli | 13.11009 | 77.57762 | 104.884 | No bus-accessible road within 100.0m (nearest eligible road at 104.9m) |
| 24864 | Depot-38 Chikkanagamangala | 12.85019 | 77.69176 | 146.793 | No bus-accessible road within 100.0m (nearest eligible road at 146.8m) |
| 25427 | GKVK | 13.07792 | 77.58007 | 332.304 | No bus-accessible road within 100.0m (nearest eligible road at 332.3m) |
| 27560 | Oxford Medical College Yadavanahalli | 12.78964 | 77.75776 | 114.971 | No bus-accessible road within 100.0m (nearest eligible road at 115.0m) |
| 27717 | Police Traning Centre | 13.12421 | 77.60317 | 205.781 | No bus-accessible road within 100.0m (nearest eligible road at 205.8m) |
| 29943 | Bettakote | 13.20268 | 77.72924 | 725.92 | No bus-accessible road within 100.0m (nearest eligible road at 725.9m) |
| 30211 | BSF Yelahanka | 13.12915 | 77.60494 | 436.995 | No bus-accessible road within 100.0m (nearest eligible road at 437.0m) |
| 32135 | BSF Yelahanka | 13.12912 | 77.60492 | 433.875 | No bus-accessible road within 100.0m (nearest eligible road at 433.9m) |
| 32285 | Chikka Puttaiahnapalya | 13.09289 | 77.31825 | 470.845 | No bus-accessible road within 100.0m (nearest eligible road at 470.8m) |
| 32424 | Depot-08 Yeshawanthapura | 13.01778 | 77.55559 | 135.596 | No bus-accessible road within 100.0m (nearest eligible road at 135.6m) |

## 8. Sample Terminal & Depot Candidates Requiring Special Review (Top 15)
| stop_id | stop_name | status | direction_source | snap_dist_m |
| :--- | :--- | :--- | :--- | :---: |
| 20623 | Banashankari Bus Station | HIGH_CONFIDENCE | SHAPE_POLYLINE | 32.248 |
| 20623_PF1 | Banashankari Bus Station - Platform 1 | MEDIUM_CONFIDENCE | AMBIGUOUS_SHAPES | 46.861 |
| 20623_PF2 | Banashankari Bus Station - Platform 2 | LOW_CONFIDENCE | AMBIGUOUS_SHAPES | 53.095 |
| 20623_PF5 | Banashankari Bus Station - Platform 5 | MEDIUM_CONFIDENCE | SHAPE_POLYLINE | 53.79 |
| 20623_PF6 | Banashankari Bus Station - Platform 6 | MEDIUM_CONFIDENCE | SHAPE_POLYLINE | 56.041 |
| 20623_PF7 | Banashankari Bus Station - Platform 7 | HIGH_CONFIDENCE | SHAPE_POLYLINE | 41.59 |
| 20623_PF9 | Banashankari Bus Station - Platform 9 | HIGH_CONFIDENCE | SHAPE_POLYLINE | 38.657 |
| 20624 | Banashankari Bus Station | HIGH_CONFIDENCE | SHAPE_POLYLINE | 31.905 |
| 20686 | Kuvempunagara Bus Station(BTM Layout) | HIGH_CONFIDENCE | SHAPE_POLYLINE | 24.836 |
| 20741 | Depot-06 Gate | HIGH_CONFIDENCE | SHAPE_POLYLINE | 4.427 |
| 20742 | Depot-06 Gate | HIGH_CONFIDENCE | SHAPE_POLYLINE | 4.515 |
| 20743 | Depot-06 Indiranagara | HIGH_CONFIDENCE | SHAPE_POLYLINE | 44.698 |
| 20745 | Depot-13 Kathriguppe | LOW_CONFIDENCE | AMBIGUOUS_SHAPES | 69.411 |
| 20746 | Depot-16 Deepanajalinagara | MEDIUM_CONFIDENCE | AMBIGUOUS_SHAPES | 15.909 |
| 20747 | Depot-22 Peenya | MEDIUM_CONFIDENCE | AMBIGUOUS_SHAPES | 19.407 |
