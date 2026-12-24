/* Original H-Network Two-Tone Pill Mascot System (4 CLIs x 5 States) */
import { Match, Show, Switch, createUniqueId } from "solid-js";

export type AvatarMood = "idle" | "working" | "waiting" | "success" | "error";

interface AgentAvatarProps {
  size?: "xs" | "sm" | "md" | "lg" | "xl";
  mood?: AvatarMood;
  provider?: string | null;
  heroTilt?: boolean;
}

interface PaletteStops {
  s0: string;
  s1: string;
  s2: string;
  s3: string;
  ink: string;
  blush: string;
}

function cliPalette(provider?: string | null): PaletteStops {
  switch ((provider || "").toLowerCase()) {
    case "claude":
      return {
        s0: "#f5a587",
        s1: "#d97757",
        s2: "#9f4328",
        s3: "#ffb89e",
        ink: "#13161e",
        blush: "#fda4af",
      };
    case "codex":
      return {
        s0: "#c9b5ff",
        s1: "#9670ff",
        s2: "#5d39c7",
        s3: "#d7c7ff",
        ink: "#13161e",
        blush: "#f9a8d4",
      };
    case "agy":
    case "gemini":
      return {
        s0: "#8be0ff",
        s1: "#38bdf8",
        s2: "#0b74b8",
        s3: "#b3ecff",
        ink: "#13161e",
        blush: "#93c5fd",
      };
    case "grok":
      return {
        s0: "#7bf0c4",
        s1: "#2ec990",
        s2: "#117a55",
        s3: "#a8fae0",
        ink: "#13161e",
        blush: "#fda4af",
      };
    default:
      return {
        s0: "#8be0ff",
        s1: "#38bdf8",
        s2: "#0b74b8",
        s3: "#b3ecff",
        ink: "#13161e",
        blush: "#93c5fd",
      };
  }
}

function stateCapPalette(mood: AvatarMood): {
  s0: string;
  s1: string;
  s2: string;
  s3: string;
  stroke: string;
} {
  switch (mood) {
    case "working":
      return {
        s0: "#7ac6ff",
        s1: "#0a84ff",
        s2: "#004db3",
        s3: "#a8d8ff",
        stroke: "rgba(255, 255, 255, 0.42)",
      };
    case "waiting":
      return {
        s0: "#ffd073",
        s1: "#ff9f0a",
        s2: "#ad5d00",
        s3: "#ffe2a6",
        stroke: "rgba(255, 255, 255, 0.40)",
      };
    case "success":
      return {
        s0: "#72f5bc",
        s1: "#22c55e",
        s2: "#0f7a38",
        s3: "#b3ffd9",
        stroke: "rgba(255, 255, 255, 0.40)",
      };
    case "error":
      return {
        s0: "#ff8c85",
        s1: "#ff453a",
        s2: "#a61b14",
        s3: "#ffb8b3",
        stroke: "rgba(252, 165, 165, 0.56)",
      };
    default:
      return {
        s0: "#79f298",
        s1: "#30d158",
        s2: "#158034",
        s3: "#a5ffbe",
        stroke: "rgba(255, 255, 255, 0.38)",
      };
  }
}

function PillMascotSvg(props: {
  mood: AvatarMood;
  provider?: string | null;
  compact?: boolean;
  heroTilt?: boolean;
}) {
  const uid = createUniqueId();
  const lId = `pl-${uid}`;
  const rId = `pr-${uid}`;
  const gId = `pg-${uid}`;
  const bId = `pb-${uid}`;
  const cId = `pc-${uid}`;
  const cli = () => cliPalette(props.provider);
  const st = () => stateCapPalette(props.mood);

  const bodyTransform = () => {
    if (props.heroTilt) {
      if (props.mood === "working") return "translate(0, -3) rotate(-12 80 48)";
      if (props.mood === "waiting") return "translate(-3, 2) rotate(11 80 48)";
      if (props.mood === "success") return "translate(0, -7) rotate(-8.5 80 48)";
      return "rotate(-8.5 80 48)";
    }
    if (props.mood === "working") return "translate(0, -3) rotate(-9 80 48)";
    if (props.mood === "waiting") return "translate(-4, 2) rotate(11 80 48)";
    if (props.mood === "success") return "translate(0, -7)";
    return undefined;
  };

  return (
    <svg
      class={`mascot-svg mascot-pill-svg hui-pill--gel ${props.heroTilt ? "is-hero-tilted" : ""}`}
      viewBox={props.heroTilt ? "0 -10 160 120" : "0 0 160 100"}
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={lId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color={cli().s0} />
          <stop offset="46%" stop-color={cli().s1} />
          <stop offset="84%" stop-color={cli().s2} />
          <stop offset="100%" stop-color={cli().s3} />
        </linearGradient>
        <linearGradient id={rId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color={st().s0} />
          <stop offset="46%" stop-color={st().s1} />
          <stop offset="84%" stop-color={st().s2} />
          <stop offset="100%" stop-color={st().s3} />
        </linearGradient>
        <linearGradient id={gId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#ffffff" stop-opacity="0.72" />
          <stop offset="56%" stop-color="#ffffff" stop-opacity="0.16" />
          <stop offset="100%" stop-color="#ffffff" stop-opacity="0" />
        </linearGradient>
        <linearGradient id={bId} x1="0" y1="1" x2="0" y2="0">
          <stop offset="0%" stop-color="#ffffff" stop-opacity="0.40" />
          <stop offset="100%" stop-color="#ffffff" stop-opacity="0" />
        </linearGradient>
        <clipPath id={cId}>
          <rect x="24" y="20" width="112" height="56" rx="28" />
        </clipPath>
      </defs>

      <Show
        when={props.mood !== "error"}
        fallback={
          /* Cracked jagged seam separating CLI left cap and coral error right cap */
          <g class="pill-cracked-group">
            <g transform="translate(-5, 3) rotate(-9 54 50)">
              <path
                d="M52 22 H79 L74 36 L81 48 L73 62 L79 78 H52 A28 28 0 0 1 52 22 Z"
                fill={`url(#${lId})`}
                stroke="#ffffff"
                stroke-opacity="0.28"
                stroke-width="1.6"
              />
              <rect
                x="34"
                y="29"
                width="34"
                height="8"
                rx="4"
                fill="#ffffff"
                fill-opacity="0.32"
              />
              <path
                d="M48 41 L60 45"
                stroke="#1e0909"
                stroke-width="2.6"
                stroke-linecap="round"
              />
              <circle cx="55" cy="50" r="3.8" fill="#1e0909" />
              <circle cx="53.8" cy="48.6" r="1.4" fill="#ffffff" />
            </g>
            <g transform="translate(5, -1) rotate(9 106 50)">
              <path
                d="M84 22 H108 A28 28 0 0 1 108 78 H84 L78 62 L86 48 L79 36 Z"
                fill={`url(#${rId})`}
                stroke="#fca5a5"
                stroke-opacity="0.52"
                stroke-width="1.6"
              />
              <rect
                x="90"
                y="29"
                width="34"
                height="8"
                rx="4"
                fill="#ffffff"
                fill-opacity="0.30"
              />
              <path
                d="M112 41 L100 45"
                stroke="#1e0909"
                stroke-width="2.6"
                stroke-linecap="round"
              />
              <circle cx="105" cy="50" r="3.8" fill="#1e0909" />
              <circle cx="103.8" cy="48.6" r="1.4" fill="#ffffff" />
            </g>
            <path
              d="M77 12 L80 18 M86 14 L82 19 M80 83 L80 90"
              stroke="#fca5a5"
              stroke-width="2"
              stroke-linecap="round"
            />
          </g>
        }
      >
        <Show when={props.mood === "working"}>
          <path
            d="M18 32 A26 26 0 0 1 32 14"
            fill="none"
            stroke="#7dd3fc"
            stroke-width="2.2"
            stroke-linecap="round"
            opacity="0.76"
          />
          <path
            d="M142 64 A26 26 0 0 1 128 82"
            fill="none"
            stroke="#7dd3fc"
            stroke-width="2.2"
            stroke-linecap="round"
            opacity="0.76"
          />
        </Show>

        <Show when={props.mood === "success"}>
          <ellipse
            cx="80"
            cy="86"
            rx="34"
            ry="5"
            fill="#4ade80"
            fill-opacity="0.20"
          />
        </Show>

        <g
          class="pill-body-group"
          transform={bodyTransform()}
        >
          <g clip-path={`url(#${cId})`}>
            <rect x="24" y="20" width="56" height="56" fill={`url(#${lId})`} />
            <rect x="80" y="20" width="56" height="56" fill={`url(#${rId})`} />
            <line
              x1="79.2"
              y1="20"
              x2="79.2"
              y2="76"
              stroke="#040912"
              stroke-opacity="0.34"
              stroke-width="2.2"
            />
            <line
              x1="81.4"
              y1="20"
              x2="81.4"
              y2="76"
              stroke="#ffffff"
              stroke-opacity="0.44"
              stroke-width="1.4"
            />
            <rect
              x="31"
              y="23"
              width="98"
              height="22"
              rx="11"
              fill={`url(#${gId})`}
            />
            <Show when={!props.compact}>
              <ellipse
                cx="52"
                cy="30"
                rx="14"
                ry="3.6"
                fill="#ffffff"
                fill-opacity="0.50"
              />
            </Show>
            <rect
              x="34"
              y="66"
              width="92"
              height="7"
              rx="3.5"
              fill={`url(#${bId})`}
            />
          </g>
          <rect
            x="24.6"
            y="20.6"
            width="110.8"
            height="54.8"
            rx="27.4"
            fill="none"
            stroke={st().stroke}
            stroke-width={props.compact ? "2.4" : "1.4"}
          />

          <Switch>
            <Match when={props.mood === "working"}>
              <g class="mascot-eyes">
                <ellipse cx="64" cy="45" rx="4.6" ry="7.2" fill="#0b1220" />
                <ellipse cx="96" cy="45" rx="4.6" ry="7.2" fill="#0b1220" />
                <circle cx="65.6" cy="42.5" r="1.9" fill="#ffffff" />
                <circle cx="97.6" cy="42.5" r="1.9" fill="#ffffff" />
              </g>
              <circle cx="80" cy="58" r="3.4" fill="#0b1220" />
            </Match>
            <Match when={props.mood === "waiting"}>
              <g class="mascot-eyes">
                <ellipse cx="64" cy="47" rx="4.2" ry="6.2" fill="#1c1107" />
                <ellipse cx="96" cy="47" rx="4.2" ry="6.2" fill="#1c1107" />
                <circle cx="62.8" cy="44.8" r="1.7" fill="#ffffff" />
                <circle cx="94.8" cy="44.8" r="1.7" fill="#ffffff" />
              </g>
              <line
                x1="73"
                y1="59"
                x2="87"
                y2="59"
                stroke="#1c1107"
                stroke-width="2.6"
                stroke-linecap="round"
              />
            </Match>
            <Match when={props.mood === "success"}>
              <ellipse
                cx="48"
                cy="54"
                rx="6"
                ry="3.2"
                fill="#fda4af"
                fill-opacity="0.45"
              />
              <ellipse
                cx="112"
                cy="54"
                rx="6"
                ry="3.2"
                fill="#fda4af"
                fill-opacity="0.45"
              />
              <path
                d="M58 49 Q64 41 70 49"
                fill="none"
                stroke="#062814"
                stroke-width="3"
                stroke-linecap="round"
              />
              <path
                d="M90 49 Q96 41 102 49"
                fill="none"
                stroke="#062814"
                stroke-width="3"
                stroke-linecap="round"
              />
              <path
                d="M71 56 Q80 66 89 56"
                fill="none"
                stroke="#062814"
                stroke-width="2.8"
                stroke-linecap="round"
              />
            </Match>
            <Match when={true}>
              <ellipse
                cx="48"
                cy="55"
                rx="6"
                ry="3.2"
                fill={cli().blush}
                fill-opacity="0.42"
              />
              <ellipse
                cx="112"
                cy="55"
                rx="6"
                ry="3.2"
                fill={cli().blush}
                fill-opacity="0.42"
              />
              <g class="mascot-eyes">
                <ellipse cx="64" cy="47" rx="4.4" ry="6.8" fill="#0b1220" />
                <ellipse cx="96" cy="47" rx="4.4" ry="6.8" fill="#0b1220" />
                <circle cx="62.5" cy="44.4" r="1.8" fill="#ffffff" />
                <circle cx="94.5" cy="44.4" r="1.8" fill="#ffffff" />
              </g>
              <path
                d="M73 57 Q80 63 87 57"
                fill="none"
                stroke="#0b1220"
                stroke-width="2.6"
                stroke-linecap="round"
              />
            </Match>
          </Switch>
        </g>

        <Show when={props.mood === "working"}>
          <circle cx="136" cy="20" r="4.5" fill="#7dd3fc" />
          <circle cx="145" cy="28" r="2.2" fill="#e0f2fe" />
        </Show>

        <Show when={props.mood === "waiting"}>
          <g transform="translate(128, 12)">
            <circle
              cx="11"
              cy="11"
              r="11"
              fill="#0b1626"
              stroke="#f59e0b"
              stroke-width="1.8"
            />
            <text
              x="11"
              y="15.5"
              text-anchor="middle"
              fill="#fcd34d"
              font-family="IBM Plex Mono, ui-monospace, monospace"
              font-size="13"
              font-weight="700"
            >
              ?
            </text>
          </g>
        </Show>

        <Show when={props.mood === "success"}>
          <path
            d="M22 24 L25 18 L28 24 L34 27 L28 30 L25 36 L22 30 L16 27 Z"
            fill="#86efac"
          />
          <circle cx="138" cy="22" r="3.5" fill="#86efac" />
        </Show>
      </Show>
    </svg>
  );
}

/** Split two-tone capsule icon for uncertain-outcome recovery cards. */
export function SplitPillMascot(props: { provider?: string | null }) {
  const uid = createUniqueId();
  const lId = `spl-${uid}`;
  const rId = `spr-${uid}`;
  const cli = () => cliPalette(props.provider);

  return (
    <svg class="split-pill-svg" viewBox="0 0 156 90" aria-hidden="true">
      <defs>
        <linearGradient id={lId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color={cli().s0} />
          <stop offset="45%" stop-color={cli().s1} />
          <stop offset="100%" stop-color={cli().s2} />
        </linearGradient>
        <linearGradient id={rId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#fef3c7" />
          <stop offset="45%" stop-color="#f59e0b" />
          <stop offset="100%" stop-color="#b45309" />
        </linearGradient>
      </defs>
      <g transform="translate(-5, 2) rotate(-8 44 46)">
        <path
          d="M40 16 H68 V74 H40 A29 29 0 0 1 40 16 Z"
          fill={`url(#${lId})`}
          stroke="#ffffff"
          stroke-opacity="0.30"
          stroke-width="1.8"
        />
        <rect x="26" y="23" width="34" height="9" rx="4.5" fill="#ffffff" fill-opacity="0.34" />
        <ellipse cx="49" cy="45" rx="4.2" ry="6.2" fill="#1c1107" />
        <circle cx="47.6" cy="42.8" r="1.7" fill="#ffffff" />
      </g>
      <path
        d="M68 24 Q78 14 88 24"
        fill="none"
        stroke="#fcd34d"
        stroke-width="2"
        stroke-dasharray="3 3"
        stroke-linecap="round"
      />
      <text
        x="78"
        y="53"
        text-anchor="middle"
        fill="#fcd34d"
        font-family="IBM Plex Mono, ui-monospace, monospace"
        font-size="18"
        font-weight="700"
      >
        ?
      </text>
      <g transform="translate(5, -1) rotate(8 112 46)">
        <path
          d="M88 16 H116 A29 29 0 0 1 116 74 H88 Z"
          fill={`url(#${rId})`}
          stroke="#fde68a"
          stroke-opacity="0.50"
          stroke-width="1.8"
        />
        <rect x="94" y="23" width="34" height="9" rx="4.5" fill="#ffffff" fill-opacity="0.36" />
        <ellipse cx="107" cy="45" rx="4.2" ry="6.2" fill="#1c1107" />
        <circle cx="105.6" cy="42.8" r="1.7" fill="#ffffff" />
      </g>
    </svg>
  );
}

export function AgentAvatar(props: AgentAvatarProps) {
  const size = () => props.size || "sm";
  const mood = () => props.mood || "idle";

  return (
    <span
      class={`agent-mascot mascot-style-pill mascot-size-${size()} mascot-mood-${mood()} ${props.heroTilt ? "is-hero-tilted" : ""}`}
      aria-hidden="true"
    >
      <PillMascotSvg
        mood={mood()}
        provider={props.provider}
        compact={size() === "xs" || size() === "sm"}
        heroTilt={props.heroTilt}
      />
    </span>
  );
}
