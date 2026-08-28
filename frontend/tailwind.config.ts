import type { Config } from "tailwindcss";

// Tailwind defaults only — no custom design system (design.md principle 4 / §8).
const config: Config = {
  content: [
    "./app/**/*.{ts,tsx}",
    "./components/**/*.{ts,tsx}",
    "./lib/**/*.{ts,tsx}",
  ],
  theme: { extend: {} },
  plugins: [],
};

export default config;
