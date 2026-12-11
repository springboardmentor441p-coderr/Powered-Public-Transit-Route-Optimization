# RouteRanker — Video Production Report

## 1. Final Deliverable Summary
- **Video File:** [RouteRanker_Project_Demonstration.mp4](file:///d:/Powered-Public-Transit-Route-Optimization/outputs/demo/RouteRanker_Project_Demonstration.mp4)
- **Narration Script:** [RouteRanker_Narration_Script.md](file:///d:/Powered-Public-Transit-Route-Optimization/outputs/demo/RouteRanker_Narration_Script.md)
- **File Size:** 28.65 MB
- **Duration:** `00:06:12.45` (372.45 seconds; 11,167 frames)
- **Resolution:** 1920 × 1080 (Full HD, 16:9)
- **Frame Rate:** 30 FPS (`29.98 fps`, `30 tbr`)
- **Video Codec:** H.264 High Profile (`libx264`, `yuv420p`, `+faststart`)
- **Audio Codec:** AAC-LC (`197 kb/s`, `44100 Hz`, Stereo)

---

## 2. Production Pipeline & Assets
1. **Live Application Capture (Playwright Chromium, 1920×1080):**
   - Recorded 10 real browser chapters against the running FastAPI backend (`http://127.0.0.1:8000`) and freshly built Next.js production server (`http://127.0.0.1:3005`) with WebGL/MapLibre enabled and zero developer tools, terminal windows, or desktop clutter.
2. **Voiceover Synthesis:**
   - Generated 10 chapter narration tracks (338.93s total speech) using Windows `System.Speech.Synthesis.SpeechSynthesizer` (`Microsoft David Desktop`).
3. **Motion Graphics, Captions & Audio Mixing:**
   - Generated 10 branded 1920×1080 section title cards (2.4s each), 1 closing summary card (3.5s), and 10 lower-third caption overlays using Pillow (`PIL 12.0.0`).
   - Synthesized a subtle ambient chord pad (`44100 Hz` stereo WAV) mixed at low background volume underneath the voiceover with 2-second fade-in/fade-out.
   - Encoded and assembled all segments via FFmpeg (`imageio-ffmpeg` `9.0.2`).

---

## 3. Chapter Breakdown

| Chapter | Application Route | Demonstrated Capabilities & Data Honesty |
| :--- | :--- | :--- |
| 01. Introduction & Problem Statement | `/` | Public product overview, Bengaluru study scope, and core transit-planning problem statement |
| 02. Executive Dashboard | `/app/dashboard` | 4,364 active routes, 9,669 urban stops, 57,256 scheduled trips/day, 1.52M road nodes, 3.15M edges, quality distribution |
| 03. Network Explorer | `/app/explorer` | Interactive MapLibre GL JS vector map, stop/route loading, route selection, and map zoom/pan |
| 04. Route Analysis | `/app/routes?routeId=1030` | Directional patterns, stop snapping, terminal access, and turn-restriction compliance |
| 05. Traffic Intelligence | `/app/traffic` | Honest `Feed Not Connected` / `Historical data unavailable` states when no TomTom API key is set |
| 06. Passenger Demand | `/app/demand` | Honest `Historical data unavailable` state; scheduled GTFS trips are never misrepresented as ridership |
| 07. Live Bus Tracking | `/app/vehicles` | Honest `Feed Not Connected` state when no live BMTC AVL/GPS feed is connected |
| 08. Multi-Objective Optimization | `/app/optimization` | Live `POST /api/v1/optimization/predictive` query, `Schedule & Topology Baseline`, `Optimal Trade-off` Pareto ranking, effective weights |
| 09. Network Scenarios | `/app/scenarios` | Saved corridor scenario (`SCN_BENGALURU_PILOT`), new network scenario creation (`Bengaluru_Network_Demo_Plan`), `Evaluate vs Baseline`, metric deltas |
| 10. Reports & Summary | `/app/reports` | Consolidated evaluation tables, CSV export capability, and closing summary |

---

## 4. Verification Results
- **OpenCV (`cv2.VideoCapture`):** Opened successfully; confirmed `1920x1080`, `29.98 fps`, `11,167` frames, and decoded frames at `1s`, `30s`, `120s`, `240s`, and `330s`.
- **FFmpeg Stream Inspection:** Confirmed `Stream #0:0 h264 (High), yuv420p, 1920x1080` and `Stream #0:1 aac (LC), 44100 Hz, stereo, 197 kb/s`.
- **Side Fix Applied During Production:** Updated [optimization/page.tsx](file:///d:/Powered-Public-Transit-Route-Optimization/frontend/src/app/app/optimization/page.tsx#L321) to format `predictiveResult.evaluation_mode` with `formatEvidenceQuality()` so `"Schedule & Topology Baseline"` displays instead of raw `"STATIC_EVALUATION"`.

