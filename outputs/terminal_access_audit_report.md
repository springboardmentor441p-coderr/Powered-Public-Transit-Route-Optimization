# RouteRanker Task 3.4: Terminal & Depot Access Audit Report

## 1. Reconciled Classification Summary
- **Total Inspected Stops (Terminal/Depot OR Unmatched):** 311
- **`VERIFIED_INTERNAL_ROAD`:** 186
- **`VERIFIED_ENTRANCE`:** 2
- **`POTENTIAL_ACCESS` (Non-Routable):** 86
- **`UNKNOWN_ACCESS` (Non-Routable):** 26
- **`NO_ACCESS_EVIDENCE` (Non-Routable):** 11
- **Routable Connectors Generated:** 188
- **Manual Review Required:** 300
- **Reconciliation Check:** `True`

## 2. Sample Verified Connections (Internal Road / Entrance)
| stop_id | stop_name | classification | length_m | entrance_id | public_way_id | routable |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| 20623 | Banashankari Bus Station | VERIFIED_INTERNAL_ROAD | 6.608 | - | 173153088 | True |
| 20623_PF1 | Banashankari Bus Station - Platform 1 | VERIFIED_INTERNAL_ROAD | 0.363 | - | 173153088 | True |
| 20623_PF2 | Banashankari Bus Station - Platform 2 | VERIFIED_INTERNAL_ROAD | 0.661 | - | 173153088 | True |
| 20623_PF5 | Banashankari Bus Station - Platform 5 | VERIFIED_INTERNAL_ROAD | 0.467 | - | 173153088 | True |
| 20623_PF6 | Banashankari Bus Station - Platform 6 | VERIFIED_INTERNAL_ROAD | 0.446 | - | 173153088 | True |
| 20623_PF7 | Banashankari Bus Station - Platform 7 | VERIFIED_INTERNAL_ROAD | 0.264 | - | 173153088 | True |
| 20623_PF9 | Banashankari Bus Station - Platform 9 | VERIFIED_INTERNAL_ROAD | 0.101 | - | 173153088 | True |
| 20624 | Banashankari Bus Station | VERIFIED_INTERNAL_ROAD | 8.378 | - | 173153088 | True |
| 20686 | Kuvempunagara Bus Station(BTM Layout) | VERIFIED_INTERNAL_ROAD | 2.243 | - | 1167293937 | True |
| 20741 | Depot-06 Gate | VERIFIED_INTERNAL_ROAD | 35.933 | - | 330047073 | True |
| 20742 | Depot-06 Gate | VERIFIED_INTERNAL_ROAD | 25.635 | - | 330047073 | True |
| 20743 | Depot-06 Indiranagara | VERIFIED_INTERNAL_ROAD | 26.19 | - | 330047073 | True |
| 20746 | Depot-16 Deepanajalinagara | VERIFIED_ENTRANCE | 23.075 | 7164440803 | 1281116578 | True |
| 20748 | Depot-25 Gate (Central Silk Board) | VERIFIED_INTERNAL_ROAD | 24.415 | - | 232239392 | True |
| 20749 | Depot-25 Gate | VERIFIED_INTERNAL_ROAD | 66.231 | - | 232239392 | True |

## 3. Sample Potential Access (Non-Routable, Review Needed)
| stop_id | stop_name | length_m | restrictions | evidence |
| :--- | :--- | :---: | :--- | :--- |
| 20745 | Depot-13 Kathriguppe | 15.267 | private (restricted_access:private) | Potential internal road way 1102575780 (service) at 15.3m, non-routable due to restricted_access:private |
| 20747 | Depot-22 Peenya | 36.216 | private (restricted_access:private) | Potential internal road way 1231054367 (service) at 36.2m, non-routable due to restricted_access:private |
| 20921_PF14 | Kempegowda Bus Station - Platform 14 | 2.16 | none (disconnected_from_public_road) | Potential internal road way 372024529 (service) at 2.2m, non-routable due to disconnected_from_public_road |
| 20921_PF20 | Kempegowda Bus Station - Platform 20 | 2.49 | none (disconnected_from_public_road) | Potential internal road way 372030259 (service) at 2.5m, non-routable due to disconnected_from_public_road |
| 20921_PF20B | Kempegowda Bus Station - Platform 20B | 0.695 | none (disconnected_from_public_road) | Potential internal road way 372030259 (service) at 0.7m, non-routable due to disconnected_from_public_road |
| 20921_PF21 | Kempegowda Bus Station - Platform 21 | 0.976 | none (disconnected_from_public_road) | Potential internal road way 372030259 (service) at 1.0m, non-routable due to disconnected_from_public_road |
| 20921_PF22 | Kempegowda Bus Station - Platform 22 | 0.297 | none (disconnected_from_public_road) | Potential internal road way 372030259 (service) at 0.3m, non-routable due to disconnected_from_public_road |
| 20921_PF23 | Kempegowda Bus Station - Platform 23 | 1.142 | none (disconnected_from_public_road) | Potential internal road way 372030259 (service) at 1.1m, non-routable due to disconnected_from_public_road |
| 20921_PF23A | Kempegowda Bus Station - Platform 23A | 0.001 | none (disconnected_from_public_road) | Potential internal road way 372030259 (service) at 0.0m, non-routable due to disconnected_from_public_road |
| 20921_PF23B | Kempegowda Bus Station - Platform 23B | 0.229 | none (disconnected_from_public_road) | Potential internal road way 372030259 (service) at 0.2m, non-routable due to disconnected_from_public_road |
| 20921_PF7 | Kempegowda Bus Station - Platform 7 | 2.703 | none (disconnected_from_public_road) | Potential internal road way 372024529 (service) at 2.7m, non-routable due to disconnected_from_public_road |
| 20921_PF8A | Kempegowda Bus Station - Platform 8A | 2.236 | none (disconnected_from_public_road) | Potential internal road way 372023992 (service) at 2.2m, non-routable due to disconnected_from_public_road |
| 20921_PF8B | Kempegowda Bus Station - Platform 8B | 2.171 | none (disconnected_from_public_road) | Potential internal road way 372023992 (service) at 2.2m, non-routable due to disconnected_from_public_road |
| 21498 | Depot-10 Gate | 99.822 | access=private | Potential OSM gate/entrance node 13640239328 at 99.8m, non-routable due to access=private |
| 21500 | Depot-10 Hennuru | 17.874 | private (restricted_access:private) | Potential internal road way 1185028729 (service) at 17.9m, non-routable due to restricted_access:private |

## 4. Sample Unmatched / No Access Evidence Stops
| stop_id | stop_name | prior_status | nearest_public_m | evidence |
| :--- | :--- | :--- | :---: | :--- |
| 24535 | Chikka Puttaiahnapalya | UNMATCHED | N/A | No bus-accessible road within 250.0m |
| 27560 | Oxford Medical College Yadavanahalli | UNMATCHED | 114.971 | Nearest public road at 115.0m without gate/internal road evidence |
| 29943 | Bettakote | UNMATCHED | N/A | No bus-accessible road within 250.0m |
| 30211 | BSF Yelahanka | UNMATCHED | N/A | No bus-accessible road within 250.0m |
| 32135 | BSF Yelahanka | UNMATCHED | N/A | No bus-accessible road within 250.0m |
| 32285 | Chikka Puttaiahnapalya | UNMATCHED | N/A | No bus-accessible road within 250.0m |
| 34575 | Shobha Tulip JP Nagara | UNMATCHED | 191.027 | Nearest public road at 191.0m without gate/internal road evidence |
| 35330 | Sheganayakanahalli | UNMATCHED | N/A | No bus-accessible road within 250.0m |
| 36621 | Govt Film and Television Institute | UNMATCHED | N/A | No bus-accessible road within 250.0m |
| 38504 | Hakki Pikki Colony | UNMATCHED | N/A | No bus-accessible road within 250.0m |
| 39144 | Kateramma Temple Kambalipura | UNMATCHED | 224.342 | Nearest public road at 224.3m without gate/internal road evidence |
