/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        post: {
          blue: '#0055A5',
          navy: '#19376D',
          light: '#EBF3FA',
          surface: '#F8FAFC',
          warm: '#F5F2EB',
        },
      },
      fontFamily: {
        sans: ['"Golos Text"', 'Inter', 'system-ui', '-apple-system', 'sans-serif'],
      },
    },
  },
  plugins: [],
};
