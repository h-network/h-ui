import { createUniqueId } from "solid-js";

export type AvatarMood = "idle" | "working" | "waiting" | "offline";

interface AgentAvatarProps {
  size?: "xs" | "sm" | "md" | "lg" | "xl";
  mood?: AvatarMood;
  provider?: string | null;
}

function paletteForProvider(provider?: string | null): {
  top: string;
  mid: string;
  deep: string;
  rim: string;
} {
  switch ((provider || "").toLowerCase()) {
    case "claude":
      return { top: "#fed7aa", mid: "#e07a52", deep: "#9a3412", rim: "#fde68a" };
    case "codex":
      return { top: "#e9d5ff", mid: "#9b72f2", deep: "#4c1d95", rim: "#f472b6" };
    case "gemini":
      return { top: "#bae6fd", mid: "#3b82f6", deep: "#1e3a8a", rim: "#a5f3fc" };
    case "grok":
      return { top: "#a5f3fc", mid: "#14b8a6", deep: "#115e59", rim: "#99f6e4" };
    default:
      return { top: "#ddd6fe", mid: "#7c6cf6", deep: "#3730a3", rim: "#6ee7b7" };
  }
}

export function AgentAvatar(props: AgentAvatarProps) {
  const uid = createUniqueId();
  const orbId = `h-orb-${uid}`;
  const rimId = `h-rim-${uid}`;
  const colors = () => paletteForProvider(props.provider);
  const size = () => props.size || "sm";
  const mood = () => props.mood || "idle";

  return (
    <span
      class={`agent-mascot mascot-size-${size()} mascot-mood-${mood()}`}
      aria-hidden="true"
    >
      <svg class="mascot-svg" viewBox="0 0 64 64">
        <defs>
          <radialGradient id={orbId} cx="30%" cy="22%" r="74%">
            <stop offset="0%" stop-color={colors().top} />
            <stop offset="46%" stop-color={colors().mid} />
            <stop offset="100%" stop-color={colors().deep} />
          </radialGradient>
          <linearGradient id={rimId} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stop-color="#ffffff" stop-opacity="0.76" />
            <stop offset="52%" stop-color="#ffffff" stop-opacity="0.06" />
            <stop offset="100%" stop-color={colors().rim} stop-opacity="0.48" />
          </linearGradient>
        </defs>
        <rect x="6" y="6" width="52" height="52" rx="19" fill={`url(#${orbId})`} />
        <rect
          x="7"
          y="7"
          width="50"
          height="50"
          rx="18"
          fill="none"
          stroke={`url(#${rimId})`}
          stroke-width="2"
        />
        <ellipse
          cx="23"
          cy="17"
          rx="10"
          ry="4.5"
          fill="#ffffff"
          fill-opacity="0.36"
          transform="rotate(-18 23 17)"
        />
        <g class="mascot-eyes">
          <rect x="20" y="27" width="7" height="12" rx="3.5" fill="#10111a" />
          <rect x="37" y="27" width="7" height="12" rx="3.5" fill="#10111a" />
          <circle cx="22.3" cy="30.2" r="1.7" fill="#ffffff" />
          <circle cx="39.3" cy="30.2" r="1.7" fill="#ffffff" />
        </g>
        {mood() === "working" ? (
          <circle cx="32" cy="45.5" r="2.4" fill="#10111a" fill-opacity="0.72" />
        ) : mood() === "waiting" ? (
          <line
            x1="27.5"
            y1="45"
            x2="36.5"
            y2="45"
            stroke="#10111a"
            stroke-opacity="0.7"
            stroke-width="2.2"
            stroke-linecap="round"
          />
        ) : (
          <path
            d="M27.5 43.8 Q32 47.2 36.5 43.8"
            fill="none"
            stroke="#10111a"
            stroke-opacity="0.68"
            stroke-width="2.1"
            stroke-linecap="round"
          />
        )}
      </svg>
      <span class="mascot-ring" />
    </span>
  );
}
