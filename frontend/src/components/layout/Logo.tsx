/**
 * Знак в шапке. Официальный логотип Почты России положите в `src/assets/pochta-logo.svg`
 * (или `.png`) — он подхватится при сборке. Пока файла нет, показываем буквенный знак.
 */
const FILES = import.meta.glob('../../assets/pochta-logo.{svg,png}', {
  eager: true,
  query: '?url',
  import: 'default',
}) as Record<string, string>;

const OFFICIAL_LOGO = Object.values(FILES)[0];

export function Logo() {
  if (OFFICIAL_LOGO) {
    return (
      <img
        src={OFFICIAL_LOGO}
        alt="Почта России"
        className="h-9 w-auto shrink-0 rounded-xl bg-white px-2.5 py-1 shadow-sm sm:h-11"
      />
    );
  }
  return (
    <div
      aria-hidden="true"
      className="hidden h-10 w-10 items-center justify-center rounded-xl bg-white font-bold text-post-blue shadow-sm sm:flex"
    >
      ПЭ
    </div>
  );
}
