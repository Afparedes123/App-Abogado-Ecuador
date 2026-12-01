import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        ecuador: {
          navy: "#0F1E36",
          slate: "#1E293B",
          gold: "#D4AF37",
          blue: "#1D4ED8",
        },
      },
    },
  },
  plugins: [],
};

export default config;
