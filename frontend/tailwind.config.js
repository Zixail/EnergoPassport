/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        // Дизайн-система портала pochta.ru / pochta.ru/business (тема portal)
        post: {
          blue: '#1937FF', // fill.brand.deep.base — основной акцент и CTA
          navy: '#1A34E8', // text.brand.deep.base — ссылки, логотип и hover
          active: '#1A32D1', // brand active
          sky: '#86BBFF', // POST DIGITAL SKY
          black: '#252630', // neutralA[11] — основной цвет текста и крупных цифр
          metal: '#595967', // neutral[10] — вторичные подписи
          border: '#EBECF5', // neutral[3] — мягкие разделители
          inputBorder: '#D6D8EB', // neutral[5] — рамка полей ввода
          canvas: '#F6F6FC', // neutral[1] — воздушный фон страницы
          surface: '#F2F2FA', // neutral[2] — мягкая лавандово-серая подложка плашек и вторичных кнопок
          light: '#F0F4FF', // blue[1] — подсветка активных пунктов
          warm: '#F2F2FA', // единая мягкая подложка инфо-плиток в стиле pochta.ru/business
          craft: '#E9E6DF', // DIGITAL CRAFT
          craftDark: '#D6D8EB', // мягкий контур плашек
        },
      },
      fontFamily: {
        // Основная и единственная гарнитура портала pochta.ru — Golos
        sans: ['"Golos Text"', 'Golos', 'system-ui', '-apple-system', 'sans-serif'],
      },
      boxShadow: {
        card: '0 2px 14px 0 rgba(10, 20, 110, 0.04)',
        header: 'inset 0 -1px 0 0 rgba(10, 20, 110, 0.07)',
      },
    },
  },
  plugins: [],
};
