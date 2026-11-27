/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        // Официальная цифровая палитра Почты России (pochta.ru/company/logo)
        post: {
          blue: '#1928DC', // POST DIGITAL BLUE (25, 40, 220)
          sky: '#86BBFF', // POST DIGITAL SKY (134, 187, 255)
          navy: '#121D9E', // Глубокий синий для контрастных состояний и hover
          black: '#2B2D34', // POST DIGITAL BLACK (43, 45, 51)
          metal: '#504F55', // DIGITAL METAL DARK (80, 79, 85)
          border: '#E1E0E2', // WARM METAL (225, 224, 226)
          surface: '#F6F7F9', // COLD METAL (246, 247, 249)
          light: '#EEF2FF', // Светлая подложка активных строк под #1928DC
          warm: '#FCF9F0', // DIGITAL CRAFT LIGHT (252, 249, 240)
          craft: '#E9E6DF', // DIGITAL CRAFT (233, 230, 223)
          craftDark: '#C5BAA6', // DIGITAL CRAFT DARK (197, 186, 166)
        },
      },
      fontFamily: {
        // Наборный фирменный шрифт Почты России для цифровых носителей — Golos
        sans: ['"Golos Text"', 'Golos', 'system-ui', '-apple-system', 'sans-serif'],
      },
    },
  },
  plugins: [],
};
