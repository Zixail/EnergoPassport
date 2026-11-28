"""Генератор демонстрационных снимков счётчиков и квитанций ЖКХ для проверки RapidOCR.

Создаёт набор синтетических файлов (PNG и TXT) в `data/sample_receipts/`
(и при наличии каталога `frontend/public/sample-receipts/` — копирует их туда для веб-стенда).

Запуск из корня репозитория:
    python -m data.generate_receipt_images
"""

from __future__ import annotations

from pathlib import Path
import shutil

from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
)


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).is_file():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def _render_card(lines: list[str], width: int = 860, height: int = 300) -> Image.Image:
    img = Image.new("RGB", (width, height), (252, 253, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([(12, 12), (width - 12, height - 12)], outline=(205, 214, 232), width=2)
    font_main = _load_font(28)
    y = 32
    for line in lines:
        draw.text((34, y), line, fill=(22, 26, 36), font=font_main)
        y += 46
    return img


def generate_sample_receipts(output_dir: Path | None = None) -> list[Path]:
    repo_root = Path(__file__).resolve().parents[1]
    target_dir = output_dir or (repo_root / "data" / "sample_receipts")
    target_dir.mkdir(parents=True, exist_ok=True)

    created: list[Path] = []

    # 1. Квитанция ТСО по отоплению (Мурманск, ОПС 183038)
    p1 = target_dir / "01_teplo_183038_murmansk.png"
    _render_card(
        [
            "АО Почта России  ОПС 183038",
            "Ресурс: Отопление Гкал",
            "Счётчик № ТЭ-183038-01   Период 2026-12",
            "Текущее показание: 332.80",
            "Итого к оплате: 49620.00",
        ],
        height=300,
    ).save(p1, format="PNG")
    created.append(p1)

    # 2. Ведомость электропотребления (Санкт-Петербург, ОПС 190013)
    p2 = target_dir / "02_elektro_190013_spb.png"
    _render_card(
        [
            "АО Почта России  ОПС 190013",
            "Электроэнергия   Счётчик № ЭЭ-190013-01",
            "Период 2026-12",
            "Показание: 38250.5",
            "К оплате: 29840.00",
        ],
        height=300,
    ).save(p2, format="PNG")
    created.append(p2)

    # 3. Счёт холодного водоснабжения ХВС (Сочи, ОПС 354000)
    p3 = target_dir / "03_hvs_354000_sochi.png"
    _render_card(
        [
            "АО Почта России  ОПС 354000",
            "Холодное водоснабжение ХВС",
            "Прибор № ХВ-354000-01   Период 2026-12",
            "Показание: 584.20",
            "Итого: 3563.62",
        ],
        height=300,
    ).save(p3, format="PNG")
    created.append(p3)

    # 4. Крупное фото табло счётчика без реквизитов ОПС
    p4 = target_dir / "04_tablo_schetchika_24680.png"
    dial = Image.new("RGB", (520, 160), (248, 250, 252))
    d_draw = ImageDraw.Draw(dial)
    d_draw.rectangle([(16, 16), (504, 144)], outline=(148, 163, 184), width=3)
    d_draw.text((135, 52), "24680.4", fill=(15, 23, 42), font=_load_font(44))
    dial.save(p4, format="PNG")
    created.append(p4)

    # 5. Текстовая выгрузка ведомости ТСО (.txt)
    p5 = target_dir / "05_vedomost_teplo_101004_moscow.txt"
    p5.write_text(
        "АО Почта России | ОПС 101004 | Отопление Гкал\n"
        "Счётчик № ТЭ-101004-01 | Период: 2026-12\n"
        "Текущее показание: 248.90\n"
        "Итого к оплате: 18450.00 руб.\n",
        encoding="utf-8",
    )
    created.append(p5)

    # 6. Пустой снимок без цифр (проверка честного отказа recognized=false)
    p6 = target_dir / "06_pustoy_kadr_bez_pokazaniy.png"
    blank = Image.new("RGB", (480, 180), (238, 242, 250))
    b_draw = ImageDraw.Draw(blank)
    b_draw.rectangle([(40, 40), (440, 140)], outline=(190, 200, 220), width=2)
    blank.save(p6, format="PNG")
    created.append(p6)

    public_dir = repo_root / "frontend" / "public" / "sample-receipts"
    if (repo_root / "frontend").is_dir():
        public_dir.mkdir(parents=True, exist_ok=True)
        for src in created:
            shutil.copy2(src, public_dir / src.name)

    return created


if __name__ == "__main__":
    paths = generate_sample_receipts()
    for item in paths:
        print(item)
