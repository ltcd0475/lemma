/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        studio: {
          bg: "#F5F7FA",
          surface: "#FFFFFF",
          card: "#F8FAFC",
          cardHover: "#F1F5F9",
          well: "#EEF2F7",
          ink: "#0B0D12",
          border: "#E2E7F0",
          borderStrong: "#CBD5E1",
          text: "#0B0D12",
          muted: "#4B5565",
          subtle: "#697586",
        },
        accent: {
          blue: "#1D4ED8",
          blueHover: "#1E40AF",
          blueBright: "#2563EB",
          blueSoft: "#EFF6FF",
          blueBorder: "#BFDBFE",
          blueInk: "#1E3A8A",
        },
      },
      fontFamily: {
        sans: [
          '"Be Vietnam Pro"',
          "-apple-system",
          "BlinkMacSystemFont",
          '"Segoe UI"',
          "sans-serif",
        ],
        serif: [
          '"Newsreader"',
          "Georgia",
          '"Times New Roman"',
          "serif",
        ],
        mono: [
          '"Fira Code"',
          "ui-monospace",
          "SFMono-Regular",
          "monospace",
        ],
      },
      boxShadow: {
        bezel: "0 1px 2px rgba(11, 13, 18, 0.04)",
        popover: "0 18px 42px -12px rgba(11, 13, 18, 0.16)",
      },
      animation: {
        "wave-bar": "waveBar 1.2s ease-in-out infinite alternate",
        "pulse-subtle": "pulseSubtle 2.8s cubic-bezier(0.16, 1, 0.3, 1) infinite",
      },
      keyframes: {
        waveBar: {
          "0%": { transform: "scaleY(0.25)" },
          "100%": { transform: "scaleY(1.0)" },
        },
        pulseSubtle: {
          "0%, 100%": { opacity: "1" },
          "50%": { opacity: "0.55" },
        },
      },
    },
  },
  plugins: [],
};
