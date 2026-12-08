import React, { useEffect, useState } from 'react';

declare const __PUBLIC_ASSET_FILES__: string[];

export type BackdropTab =
  | 'coverage'
  | 'network'
  | 'route-detail'
  | 'rankings'
  | 'compare'
  | 'scenarios'
  | 'models';

interface BackdropTheme {
  glowPrimary: string;
  glowSecondary: string;
  accent: string;
  secondary: string;
  gridColor: string;
}

const BACKDROP_THEMES: Record<BackdropTab, BackdropTheme> = {
  coverage: {
    glowPrimary: 'rgba(6, 182, 212, 0.28)',
    glowSecondary: 'rgba(59, 130, 246, 0.22)',
    accent: '#22d3ee',
    secondary: '#60a5fa',
    gridColor: 'rgba(34, 211, 238, 0.14)',
  },
  network: {
    glowPrimary: 'rgba(14, 165, 233, 0.28)',
    glowSecondary: 'rgba(16, 185, 129, 0.22)',
    accent: '#38bdf8',
    secondary: '#34d399',
    gridColor: 'rgba(56, 189, 248, 0.14)',
  },
  'route-detail': {
    glowPrimary: 'rgba(56, 189, 248, 0.26)',
    glowSecondary: 'rgba(244, 63, 94, 0.20)',
    accent: '#38bdf8',
    secondary: '#fb7185',
    gridColor: 'rgba(56, 189, 248, 0.12)',
  },
  rankings: {
    glowPrimary: 'rgba(99, 102, 241, 0.28)',
    glowSecondary: 'rgba(16, 185, 129, 0.22)',
    accent: '#818cf8',
    secondary: '#34d399',
    gridColor: 'rgba(129, 140, 248, 0.14)',
  },
  compare: {
    glowPrimary: 'rgba(244, 63, 94, 0.24)',
    glowSecondary: 'rgba(6, 182, 212, 0.26)',
    accent: '#fb7185',
    secondary: '#22d3ee',
    gridColor: 'rgba(251, 113, 133, 0.12)',
  },
  scenarios: {
    glowPrimary: 'rgba(245, 158, 11, 0.24)',
    glowSecondary: 'rgba(6, 182, 212, 0.25)',
    accent: '#fbbf24',
    secondary: '#22d3ee',
    gridColor: 'rgba(251, 191, 36, 0.12)',
  },
  models: {
    glowPrimary: 'rgba(16, 185, 129, 0.27)',
    glowSecondary: 'rgba(99, 102, 241, 0.25)',
    accent: '#34d399',
    secondary: '#818cf8',
    gridColor: 'rgba(52, 211, 153, 0.14)',
  },
};

function findPublicAssetForTab(tab: BackdropTab): string | undefined {
  const files = typeof __PUBLIC_ASSET_FILES__ !== 'undefined' ? __PUBLIC_ASSET_FILES__ : [];
  if (files.length === 0) return undefined;

  const exts = ['gif', 'webp', 'png', 'jpg', 'jpeg'];
  for (const prefix of [tab, 'bg']) {
    for (const ext of exts) {
      const match = files.find((f) => f.toLowerCase() === `${prefix}.${ext}`);
      if (match) return `/assets/${match}`;
    }
  }
  return undefined;
}

const renderMotifSvg = (tab: BackdropTab, theme: BackdropTheme) => {
  switch (tab) {
    case 'coverage':
      // 3D Isometric Ledger Blocks & Cryptographic Hash Beams
      return (
        <svg className="w-full h-full" viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <defs>
            <linearGradient id="cov-face-a" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stopColor={theme.accent} stopOpacity="0.32" />
              <stop offset="100%" stopColor={theme.secondary} stopOpacity="0.06" />
            </linearGradient>
            <linearGradient id="cov-face-b" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={theme.secondary} stopOpacity="0.22" />
              <stop offset="100%" stopColor="#0f172a" stopOpacity="0.1" />
            </linearGradient>
          </defs>
          {/* Isometric ledger cubes */}
          {[
            { x: 760, y: 120, scale: 1.0 },
            { x: 920, y: 210, scale: 0.9 },
            { x: 790, y: 340, scale: 1.15 },
            { x: 970, y: 440, scale: 0.85 },
          ].map((b, idx) => (
            <g key={idx} transform={`translate(${b.x}, ${b.y}) scale(${b.scale})`}>
              {/* Top face */}
              <polygon points="70,0 140,35 70,70 0,35" fill="url(#cov-face-a)" stroke={theme.accent} strokeWidth="1.2" strokeOpacity="0.65" />
              {/* Left face */}
              <polygon points="0,35 70,70 70,135 0,100" fill="url(#cov-face-b)" stroke={theme.secondary} strokeWidth="1" strokeOpacity="0.45" />
              {/* Right face */}
              <polygon points="70,70 140,35 140,100 70,135" fill="rgba(15,23,42,0.45)" stroke={theme.accent} strokeWidth="1" strokeOpacity="0.4" />
            </g>
          ))}
          <g stroke={theme.accent} strokeWidth="1.4" strokeDasharray="6 6" strokeOpacity="0.55" fill="none">
            <path d="M 830 220 L 990 250 M 990 310 L 870 380 M 870 460 L 1030 480" />
            <circle cx="830" cy="220" r="5" fill={theme.accent} />
            <circle cx="990" cy="250" r="5" fill={theme.secondary} />
            <circle cx="870" cy="380" r="5" fill={theme.accent} />
          </g>
        </svg>
      );

    case 'network':
      // 3D Perspective Chicago Transit Grid & Radar Interchange Rings
      return (
        <svg className="w-full h-full" viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <defs>
            <linearGradient id="net-beam" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0%" stopColor={theme.accent} stopOpacity="0" />
              <stop offset="50%" stopColor={theme.accent} stopOpacity="0.7" />
              <stop offset="100%" stopColor={theme.secondary} stopOpacity="0" />
            </linearGradient>
          </defs>
          {/* Perspective street grid converging toward north horizon */}
          <g stroke={theme.accent} strokeOpacity="0.35" strokeWidth="1.1">
            {[160, 290, 420, 560, 700, 840, 980, 1110].map((x, i) => (
              <line key={i} x1={640 + (x - 640) * 0.45} y1="60" x2={x} y2="780" />
            ))}
            {[150, 230, 330, 450, 590, 740].map((y, i) => (
              <line key={i} x1="60" y1={y} x2="1160" y2={y} strokeOpacity={0.18 + i * 0.05} />
            ))}
          </g>
          {/* Glowing transit trunks */}
          <line x1="180" y1="330" x2="1140" y2="330" stroke="url(#net-beam)" strokeWidth="3" />
          <line x1="780" y1="90" x2="940" y2="760" stroke={theme.secondary} strokeWidth="2.4" strokeOpacity="0.55" />
          {/* Interchange radar rings */}
          <g transform="translate(865, 330)" fill="none">
            <circle r="22" stroke={theme.accent} strokeWidth="2" strokeOpacity="0.75" />
            <circle r="54" stroke={theme.secondary} strokeWidth="1.2" strokeDasharray="6 6" strokeOpacity="0.55" />
            <circle r="96" stroke={theme.accent} strokeWidth="1" strokeOpacity="0.35" />
            <circle r="6" fill={theme.accent} fillOpacity="0.9" />
          </g>
        </svg>
      );

    case 'route-detail':
      // 3D Layered Telemetry Waves & Vertical Horizon Pillars
      return (
        <svg className="w-full h-full" viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <defs>
            <linearGradient id="rd-wave-fill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={theme.accent} stopOpacity="0.34" />
              <stop offset="100%" stopColor={theme.accent} stopOpacity="0" />
            </linearGradient>
            <linearGradient id="rd-wave-fill-2" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={theme.secondary} stopOpacity="0.24" />
              <stop offset="100%" stopColor={theme.secondary} stopOpacity="0" />
            </linearGradient>
          </defs>
          {/* Depth grid verticals */}
          <g stroke={theme.accent} strokeOpacity="0.16" strokeWidth="1">
            {[150, 300, 450, 600, 750, 900, 1050].map((x) => (
              <line key={x} x1={x} y1="140" x2={x} y2="720" strokeDasharray="3 7" />
            ))}
          </g>
          {/* Back waveform */}
          <path
            d="M 0 560 C 200 410, 360 600, 560 440 C 760 280, 960 460, 1200 300 L 1200 800 L 0 800 Z"
            fill="url(#rd-wave-fill-2)"
          />
          <path
            d="M 0 560 C 200 410, 360 600, 560 440 C 760 280, 960 460, 1200 300"
            fill="none"
            stroke={theme.secondary}
            strokeWidth="2.2"
            strokeDasharray="8 6"
            strokeOpacity="0.65"
          />
          {/* Front waveform */}
          <path
            d="M 0 500 C 180 350, 380 540, 580 390 C 780 240, 980 410, 1200 230 L 1200 800 L 0 800 Z"
            fill="url(#rd-wave-fill)"
          />
          <path
            d="M 0 500 C 180 350, 380 540, 580 390 C 780 240, 980 410, 1200 230"
            fill="none"
            stroke={theme.accent}
            strokeWidth="2.6"
            strokeOpacity="0.78"
          />
          <circle cx="580" cy="390" r="7" fill={theme.accent} />
          <circle cx="980" cy="335" r="6" fill={theme.secondary} />
        </svg>
      );

    case 'rankings':
      // 3D Isometric Ascending Productivity Pillars
      return (
        <svg className="w-full h-full" viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <defs>
            <linearGradient id="rk-top" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stopColor={theme.secondary} stopOpacity="0.45" />
              <stop offset="100%" stopColor={theme.accent} stopOpacity="0.18" />
            </linearGradient>
            <linearGradient id="rk-side" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={theme.accent} stopOpacity="0.32" />
              <stop offset="100%" stopColor="#0f172a" stopOpacity="0.08" />
            </linearGradient>
          </defs>
          {[
            { x: 640, topY: 500, h: 220 },
            { x: 750, topY: 410, h: 310 },
            { x: 860, topY: 310, h: 410 },
            { x: 970, topY: 200, h: 520 },
          ].map((p, i) => (
            <g key={i}>
              <polygon
                points={`${p.x + 42},${p.topY - 22} ${p.x + 84},${p.topY} ${p.x + 42},${p.topY + 22} ${p.x},${p.topY}`}
                fill="url(#rk-top)"
                stroke={theme.secondary}
                strokeWidth="1.2"
                strokeOpacity="0.7"
              />
              <polygon
                points={`${p.x},${p.topY} ${p.x + 42},${p.topY + 22} ${p.x + 42},${p.topY + p.h} ${p.x},${p.topY + p.h - 22}`}
                fill="url(#rk-side)"
                stroke={theme.accent}
                strokeWidth="1"
                strokeOpacity="0.5"
              />
              <polygon
                points={`${p.x + 42},${p.topY + 22} ${p.x + 84},${p.topY} ${p.x + 84},${p.topY + p.h - 22} ${p.x + 42},${p.topY + p.h}`}
                fill="rgba(15, 23, 42, 0.55)"
                stroke={theme.accent}
                strokeWidth="1"
                strokeOpacity="0.35"
              />
            </g>
          ))}
        </svg>
      );

    case 'compare':
      // 3D Overlapping Corridor Rings & Intersection Lens
      return (
        <svg className="w-full h-full" viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <defs>
            <radialGradient id="cmp-lens" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor="#e2e8f0" stopOpacity="0.28" />
              <stop offset="100%" stopColor={theme.secondary} stopOpacity="0" />
            </radialGradient>
          </defs>
          <g fill="none">
            <circle cx="710" cy="360" r="210" fill="rgba(244, 63, 94, 0.08)" stroke={theme.accent} strokeWidth="2" strokeOpacity="0.65" />
            <circle cx="930" cy="360" r="210" fill="rgba(6, 182, 212, 0.08)" stroke={theme.secondary} strokeWidth="2" strokeOpacity="0.65" />
            <circle cx="820" cy="360" r="105" fill="url(#cmp-lens)" stroke="#e2e8f0" strokeWidth="1.2" strokeDasharray="5 5" strokeOpacity="0.55" />
          </g>
          {[
            { cx: 790, cy: 310 },
            { cx: 820, cy: 360 },
            { cx: 845, cy: 410 },
          ].map((pt, i) => (
            <circle key={i} cx={pt.cx} cy={pt.cy} r="6" fill={theme.secondary} fillOpacity="0.85" />
          ))}
        </svg>
      );

    case 'scenarios':
      // 3D Calibrated Sensitivity Arc & Headway Gauge
      return (
        <svg className="w-full h-full" viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <g transform="translate(860, 560)" fill="none">
            <path d="M -300 0 A 300 300 0 0 1 300 0" stroke={theme.accent} strokeWidth="2.2" strokeOpacity="0.6" />
            <path d="M -245 0 A 245 245 0 0 1 245 0" stroke={theme.secondary} strokeWidth="1.8" strokeDasharray="8 8" strokeOpacity="0.55" />
            <path d="M -180 0 A 180 180 0 0 1 180 0" stroke={theme.accent} strokeWidth="1.2" strokeOpacity="0.4" />
            <line x1="0" y1="0" x2="175" y2="-210" stroke={theme.accent} strokeWidth="3" strokeOpacity="0.8" />
            <circle cx="0" cy="0" r="14" fill="rgba(251, 191, 36, 0.35)" stroke={theme.accent} strokeWidth="2" />
          </g>
        </svg>
      );

    case 'models':
      // 3D Ensemble Tree & Neural Lattice
      return (
        <svg className="w-full h-full" viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          <g stroke={theme.accent} strokeWidth="1.5" strokeOpacity="0.48" fill="none">
            <line x1="650" y1="360" x2="820" y2="210" />
            <line x1="650" y1="360" x2="820" y2="360" />
            <line x1="650" y1="360" x2="820" y2="510" />
            <line x1="820" y1="210" x2="1010" y2="150" stroke={theme.secondary} />
            <line x1="820" y1="210" x2="1010" y2="290" stroke={theme.secondary} />
            <line x1="820" y1="360" x2="1010" y2="290" />
            <line x1="820" y1="360" x2="1010" y2="430" />
            <line x1="820" y1="510" x2="1010" y2="430" stroke={theme.secondary} />
            <line x1="820" y1="510" x2="1010" y2="570" stroke={theme.secondary} />
          </g>
          {[
            { x: 650, y: 360, r: 16, c: theme.accent },
            { x: 820, y: 210, r: 14, c: theme.secondary },
            { x: 820, y: 360, r: 14, c: theme.accent },
            { x: 820, y: 510, r: 14, c: theme.secondary },
            { x: 1010, y: 150, r: 11, c: theme.accent },
            { x: 1010, y: 290, r: 11, c: theme.secondary },
            { x: 1010, y: 430, r: 11, c: theme.accent },
            { x: 1010, y: 570, r: 11, c: theme.secondary },
          ].map((n, i) => (
            <g key={i}>
              <circle cx={n.x} cy={n.y} r={n.r * 1.8} fill={n.c} fillOpacity="0.14" />
              <circle cx={n.x} cy={n.y} r={n.r} fill="rgba(15,23,42,0.85)" stroke={n.c} strokeWidth="2" strokeOpacity="0.85" />
            </g>
          ))}
        </svg>
      );
  }
};

export interface PageBackdropProps {
  tab: BackdropTab;
  /** Optional explicit asset override under frontend/public/assets/... */
  assetSrc?: string;
}

export const PageBackdrop: React.FC<PageBackdropProps> = ({ tab, assetSrc }) => {
  const [assetFailed, setAssetFailed] = useState(false);
  const theme = BACKDROP_THEMES[tab];
  const resolvedAsset = assetSrc || findPublicAssetForTab(tab);

  useEffect(() => {
    setAssetFailed(false);
  }, [resolvedAsset]);

  return (
    <div
      className="fixed inset-0 lg:left-64 pointer-events-none select-none overflow-hidden z-0"
      aria-hidden="true"
    >
      {/* Subtle 3D perspective architectural grid floor */}
      <div
        className="absolute inset-0 opacity-[0.35]"
        style={{
          backgroundImage: `linear-gradient(${theme.gridColor} 1px, transparent 1px), linear-gradient(90deg, ${theme.gridColor} 1px, transparent 1px)`,
          backgroundSize: '56px 56px',
          maskImage: 'radial-gradient(ellipse at 70% 25%, black 10%, transparent 78%)',
          WebkitMaskImage: 'radial-gradient(ellipse at 70% 25%, black 10%, transparent 78%)',
        }}
      />

      {/* User-provided image/GIF from frontend/public/assets/ when present */}
      {resolvedAsset && !assetFailed && (
        <img
          key={resolvedAsset}
          src={resolvedAsset}
          alt=""
          onError={() => setAssetFailed(true)}
          className="absolute inset-0 w-full h-full object-cover opacity-[0.30] saturate-125"
        />
      )}

      {/* Ambient dual-tone volumetric glows */}
      <div
        className="ambient-orb-primary absolute -top-24 -right-16 w-[620px] h-[620px] rounded-full blur-3xl"
        style={{
          background: `radial-gradient(circle, ${theme.glowPrimary} 0%, transparent 68%)`,
        }}
      />
      <div
        className="ambient-orb-secondary absolute -bottom-28 -left-20 w-[540px] h-[540px] rounded-full blur-3xl"
        style={{
          background: `radial-gradient(circle, ${theme.glowSecondary} 0%, transparent 70%)`,
        }}
      />

      {/* Rich 3D-styled vector artwork when no custom public asset overrides it */}
      {(!resolvedAsset || assetFailed) && (
        <div className="ambient-svg-drift absolute inset-0 opacity-[0.34]">
          {renderMotifSvg(tab, theme)}
        </div>
      )}

      {/* Soft edge vignette / radial scrim preserving high foreground readability */}
      <div
        className="absolute inset-0"
        style={{
          background:
            'radial-gradient(ellipse at 75% 22%, rgba(11, 17, 32, 0.25) 0%, rgba(11, 17, 32, 0.72) 55%, rgba(11, 17, 32, 0.94) 100%)',
        }}
      />
    </div>
  );
};
