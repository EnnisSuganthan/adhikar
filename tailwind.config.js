/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        mist: "#F6F6F9",
        line: "#D5D5DC",
        slate: { tint: "#F1F5F9" },
        navy: "#1B365D",
        action: { DEFAULT: "#006CE0", hover: "#0052B4" },
        saffron: "#E87722",
        ink: { DEFAULT: "#0F141A", 2: "#4A505C" },
        pass: { fg: "#0F6B2F", bg: "#ECFDF3" },
        fail: { fg: "#C81E1E", bg: "#FFF5F5" },
        warn: { fg: "#9A3412", bg: "#FFFBEB" },
        drift: "#FEE2E2",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
        mono: ["'JetBrains Mono'", "ui-monospace", "monospace"],
        tamil: ["'Noto Sans Tamil'", "Inter", "sans-serif"],
        deva: ["'Noto Sans Devanagari'", "Inter", "sans-serif"],
      },
      borderRadius: { card: "12px" },
    },
  },
  plugins: [],
};
