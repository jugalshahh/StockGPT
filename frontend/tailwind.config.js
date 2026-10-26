/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        dark: {
          900: "#0b0e14",
          800: "#121721",
          700: "#1a2232",
          600: "#242e42",
        },
        trade: {
          green: "#089981",
          greenLight: "#00b386",
          red: "#f23645",
          redLight: "#ff4d5a",
          blue: "#2962ff",
        }
      }
    },
  },
  plugins: [],
}
