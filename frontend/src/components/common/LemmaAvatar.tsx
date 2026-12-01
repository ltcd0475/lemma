import React from "react";

type LemmaAvatarSize = "xs" | "sm" | "md" | "lg";
type LemmaAvatarShape = "circle" | "rounded";

interface LemmaAvatarProps {
  size?: LemmaAvatarSize;
  shape?: LemmaAvatarShape;
  className?: string;
}

const SIZE_CLASSES: Record<LemmaAvatarSize, string> = {
  xs: "w-6 h-6",
  sm: "w-7 h-7",
  md: "w-9 h-9",
  lg: "w-14 h-14",
};

const SHAPE_CLASSES: Record<LemmaAvatarShape, string> = {
  circle: "rounded-full",
  rounded: "rounded-lg",
};

/** Native vector SVG mark & tutor avatar for Lemma (Origami Fox). */
export const LemmaAvatar: React.FC<LemmaAvatarProps> = ({
  size = "sm",
  shape = "circle",
  className = "",
}) => {
  return (
    <span
      className={`inline-flex items-center justify-center overflow-hidden bg-[#F7F3EB] ring-1 ring-[var(--border-strong)] shrink-0 select-none ${SIZE_CLASSES[size]} ${SHAPE_CLASSES[shape]} ${className}`.trim()}
    >
      <svg viewBox="0 0 100 100" fill="none" className="w-full h-full" aria-hidden="true">
        <path
          d="M 23.19 21.79 Q 23.00 19.00 25.33 20.55 L 41.67 31.45 Q 44.00 33.00 41.86 34.80 L 27.14 47.20 Q 25.00 49.00 24.81 46.21 Z"
          fill="#EB6325"
        />
        <path
          d="M 27.09 26.60 Q 27.00 25.00 28.29 25.94 L 36.71 32.06 Q 38.00 33.00 36.81 34.07 L 29.19 40.93 Q 28.00 42.00 27.91 40.40 Z"
          fill="#16181D"
        />
        <path
          d="M 76.81 21.79 Q 77.00 19.00 74.67 20.55 L 58.33 31.45 Q 56.00 33.00 58.14 34.80 L 72.86 47.20 Q 75.00 49.00 75.19 46.21 Z"
          fill="#EB6325"
        />
        <path
          d="M 72.91 26.60 Q 73.00 25.00 71.71 25.94 L 63.29 32.06 Q 62.00 33.00 63.19 34.07 L 70.81 40.93 Q 72.00 42.00 72.09 40.40 Z"
          fill="#16181D"
        />
        <path
          d="M 23.74 47.93 Q 23.00 44.00 26.60 42.26 L 42.79 34.47 Q 50.00 31.00 57.21 34.47 L 73.40 42.26 Q 77.00 44.00 76.26 47.93 L 75.11 54.10 Q 74.00 60.00 69.58 64.05 L 53.32 78.96 Q 50.00 82.00 46.68 78.96 L 30.42 64.05 Q 26.00 60.00 24.89 54.10 Z"
          fill="#EB6325"
        />
        <path
          d="M 26.18 57.70 Q 25.50 55.00 28.25 54.56 L 34.54 53.55 Q 38.00 53.00 39.36 56.23 L 47.14 74.77 Q 48.50 78.00 45.75 75.83 L 29.18 62.73 Q 27.00 61.00 26.32 58.30 Z"
          fill="#FFFFFF"
        />
        <path
          d="M 73.83 57.70 Q 74.50 55.00 71.75 54.56 L 65.46 53.55 Q 62.00 53.00 60.64 56.23 L 52.86 74.77 Q 51.50 78.00 54.25 75.83 L 70.82 62.73 Q 73.00 61.00 73.67 58.30 Z"
          fill="#FFFFFF"
        />
        <circle cx="38.5" cy="49.5" r="2.9" fill="#16181D" />
        <circle cx="61.5" cy="49.5" r="2.9" fill="#16181D" />
        <path
          d="M 46.34 77.12 Q 45.50 76.00 46.90 76.00 L 53.10 76.00 Q 54.50 76.00 53.66 77.12 L 50.84 80.88 Q 50.00 82.00 49.16 80.88 Z"
          fill="#16181D"
        />
      </svg>
    </span>
  );
};
