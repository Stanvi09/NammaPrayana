# Calibration check (python model/calibration_check.py)

## Trip time, Silk Institute -> Madavara (weekday, no disruption)

| | minutes |
|---|---|
| BMRCL timetable (GTFS, departure -> arrival) | **60.01** |
| Simulator, off-peak (11-16 h) | 60.79 |
| Simulator, peak (8-9 h, 18-19 h) | 60.79 |
| Old simulator (invented running times) | 24.6 |
| Our timetable (GTFS running + dwell, 1-min stops at the two interchanges) | 60.87 |

Dwell: the GTFS gives a flat estimated dwell (26 s) at every station. Simulated at 13 h: Silk Institute 21 s, Thalaghattapura 19 s, Vajarahalli 20 s, Doddakallasandra 20 s, Konanakunte Cross 23 s, Yelachenahalli 23 s, JP Nagar 23 s, Banashankari 23 s, RV Road 32 s, Jayanagar 24 s, South End Circle 22 s, Lalbagh 22 s, National College 24 s, KR Market 22 s, Chickpete 23 s, Majestic 66 s, Mantri Sq Sampige Rd 25 s, Srirampura 21 s, Kuvempu Road 20 s, Rajajinagar 23 s, Mahalakshmi 22 s, Sandal Soap Factory 23 s, Yeshwantpur 25 s, Goraguntepalya 22 s, Peenya 20 s, Peenya Industry 19 s, Jalahalli 22 s, Dasarahalli 23 s, Nagasandra 23 s, Manjunathanagara 19 s, Chikkabidarakallu 20 s, Madavara 22 s. Majestic and RV Road are longer because about half the train changes there.

Running time per leg: simulator vs timetable differ by 3.7 s on average.

| Leg | km | timetable run (min) | simulated (min) |
|---|---|---|---|
| Silk Institute - Thalaghattapura | 1.672 | 1.95 | 1.87 |
| Thalaghattapura - Vajarahalli | 0.647 | 1.408 | 1.35 |
| Vajarahalli - Doddakallasandra | 1.418 | 1.683 | 1.62 |
| Doddakallasandra - Konanakunte Cross | 1.293 | 1.667 | 1.6 |
| Konanakunte Cross - Yelachenahalli | 1.016 | 1.617 | 1.55 |
| Yelachenahalli - JP Nagar | 1.387 | 1.833 | 1.76 |
| JP Nagar - Banashankari | 0.871 | 1.292 | 1.25 |
| Banashankari - RV Road | 1.284 | 2.133 | 2.03 |
| RV Road - Jayanagar | 0.964 | 1.317 | 1.27 |
| Jayanagar - South End Circle | 1.125 | 1.425 | 1.37 |
| South End Circle - Lalbagh | 0.77 | 1.358 | 1.31 |
| Lalbagh - National College | 0.892 | 1.242 | 1.19 |
| National College - KR Market | 1.287 | 1.65 | 1.59 |
| KR Market - Chickpete | 0.739 | 1.058 | 1.01 |
| Chickpete - Majestic | 0.688 | 1.45 | 1.4 |
| Majestic - Mantri Sq Sampige Rd | 1.906 | 2.25 | 2.15 |
| Mantri Sq Sampige Rd - Srirampura | 1.216 | 1.525 | 1.47 |
| Srirampura - Kuvempu Road | 0.737 | 1.125 | 1.08 |
| Kuvempu Road - Rajajinagar | 1.009 | 1.233 | 1.18 |
| Rajajinagar - Mahalakshmi | 0.771 | 1.275 | 1.22 |
| Mahalakshmi - Sandal Soap Factory | 0.99 | 1.367 | 1.31 |
| Sandal Soap Factory - Yeshwantpur | 1.232 | 1.525 | 1.47 |
| Yeshwantpur - Goraguntepalya | 1.019 | 1.608 | 1.54 |
| Goraguntepalya - Peenya | 1.354 | 1.433 | 1.37 |
| Peenya - Peenya Industry | 0.545 | 1.35 | 1.29 |
| Peenya Industry - Jalahalli | 0.807 | 1.117 | 1.07 |
| Jalahalli - Dasarahalli | 0.905 | 1.325 | 1.27 |
| Dasarahalli - Nagasandra | 1.448 | 1.992 | 1.91 |
| Nagasandra - Manjunathanagara | 0.697 | 1.05 | 1.01 |
| Manjunathanagara - Chikkabidarakallu | 0.57 | 1.158 | 1.11 |
| Chikkabidarakallu - Madavara | 1.884 | 2.333 | 2.24 |

## Entries: people boarding per platform per hour (weekday) vs BMRCL RTI ridership

* 381 platform-hours compared; median error 26.1%, correlation 0.909; whole-day total -1.1%.
* People left behind on a platform at the 9 h / 19 h peaks: -0.0 on average.

| Station | simulated / day | RTI / day |
|---|---|---|
| Silk Institute | 7,412 | 7,489 |
| Thalaghattapura | 3,056 | 3,100 |
| Vajarahalli | 5,460 | 5,547 |
| Doddakallasandra | 5,276 | 5,365 |
| Konanakunte Cross | 11,402 | 11,531 |
| Yelachenahalli | 9,648 | 9,796 |
| JP Nagar | 9,534 | 9,649 |
| Banashankari | 9,667 | 9,785 |
| RV Road | 29,475 | 29,892 |
| Jayanagar | 10,504 | 10,637 |
| South End Circle | 6,275 | 6,382 |
| Lalbagh | 5,829 | 5,931 |
| National College | 10,297 | 10,483 |
| KR Market | 7,036 | 7,124 |
| Chickpete | 7,958 | 8,092 |
| Majestic | 44,928 | 45,140 |
| Mantri Sq Sampige Rd | 3,722 | 3,715 |
| Srirampura | 1,120 | 1,120 |
| Kuvempu Road | 1,180 | 1,189 |
| Rajajinagar | 3,187 | 3,209 |
| Mahalakshmi | 1,683 | 1,706 |
| Sandal Soap Factory | 3,231 | 3,240 |
| Yeshwantpur | 2,344 | 2,281 |
| Goraguntepalya | 1,517 | 1,530 |
| Peenya | 449 | 457 |
| Peenya Industry | 188 | 205 |
| Jalahalli | 562 | 602 |
| Dasarahalli | 308 | 332 |
| Nagasandra | 155 | 138 |
| Manjunathanagara | 25 | 27 |
| Chikkabidarakallu | 3 | 5 |

Timetable: Unofficial BMRCL GTFS (github.com/Vonter/bmrcl-gtfs, ODbL): BMRCL published timetable + OpenStreetMap stations/shape. Intermediate-station times are estimated by the GTFS author.

Ridership: BMRCL hourly ridership (RTI), Aug-Sep 2025, github.com/Vonter/bmrcl-ridership-hourly (ODbL). Corridor flows from 2025-08-11 on (Yellow Line open).