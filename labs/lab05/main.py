"""CLI ЛР №5: з двох HTML-сторінок створити відтворюваний аналітичний звіт.

Приклад (з кореня репозиторію):
    python -m labs.lab05.main --input-dir labs/lab05/data/variant_01 \
        --output-dir labs/lab05/results/run_01
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd

from labs.lab05.analysis import (
    build_raw_frame,
    build_summary,
    clean_records,
    summarize_groups,
)
from labs.lab05.parsing import parse_page
from shared.student import VARIANT_NUMBER

PAGE_FILES = ("page_1.html", "page_2.html")
VARIANT_COUNT = 15

# Реалізовано лише власний варіант: 1 — каталог товарів.
# x — маса (г), y — ціна (грн), відбір y >= 1000.
IMPLEMENTED_VARIANT = 1
THRESHOLD = 1000


class PipelineError(Exception):
    """Помилка запуску зі зрозумілим для користувача повідомленням."""


def resolve_variant(number: Any) -> int:
    """Перевірити номер зі shared/student.py і звести до 1–15.

    У shared/student.py записано номер у списку групи (16), а методичка має
    15 варіантів і не описує такий випадок. Як і в ЛР №4, номер береться по
    колу: 16 → 1.
    """
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise ValueError("VARIANT_NUMBER має бути цілим додатним числом")
    variant = (number - 1) % VARIANT_COUNT + 1
    if variant != IMPLEMENTED_VARIANT:
        raise ValueError(
            f"реалізовано лише варіант {IMPLEMENTED_VARIANT}, "
            f"а VARIANT_NUMBER={number} відповідає варіанту {variant}"
        )
    return variant


def check_output_dir(output_dir: Path) -> None:
    """Переконатися, що каталог результатів новий або порожній."""
    try:
        if not output_dir.exists() and not output_dir.is_symlink():
            return
        if not output_dir.is_dir():
            raise PipelineError(f"шлях результатів не є каталогом: {output_dir}")
        if any(output_dir.iterdir()):
            raise PipelineError(
                f"каталог результатів не порожній: {output_dir}. "
                "Нічого не перезаписано, вкажіть новий або порожній каталог"
            )
    except OSError as exc:
        raise PipelineError(
            f"не вдалося перевірити каталог {output_dir}: {exc.strerror}"
        ) from exc


def read_page(path: Path) -> str:
    """Прочитати HTML-сторінку в кодуванні UTF-8."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise PipelineError(f"файл не знайдено: {path}") from exc
    except UnicodeDecodeError as exc:
        raise PipelineError(f"файл не в кодуванні UTF-8: {path}") from exc
    except OSError as exc:
        raise PipelineError(f"не вдалося прочитати {path}: {exc.strerror}") from exc


def load_records(input_dir: Path) -> pd.DataFrame:
    """Прочитати й розібрати page_1.html та page_2.html саме в цьому порядку."""
    records = []
    for name in PAGE_FILES:
        path = input_dir / name
        html = read_page(path)
        try:
            records.extend(parse_page(html, name))
        except ValueError as exc:
            raise PipelineError(f"структура сторінки {path}: {exc}") from exc
    return build_raw_frame(records)


def _to_csv(frame: pd.DataFrame) -> str:
    return frame.to_csv(index=False, lineterminator="\n")


def render_outputs(raw: pd.DataFrame, variant: int, source: Path) -> dict[str, str]:
    """Виконати весь аналіз і повернути вміст чотирьох вихідних файлів."""
    clean, rejected, quality = clean_records(raw)
    if clean.empty:
        raise PipelineError(
            f"після очищення даних з {source} не залишилося придатних рядків "
            f"(карток: {quality['raw_count']}, "
            f"відхилено: {quality['rejected_count']})"
        )
    groups = summarize_groups(clean, THRESHOLD)
    summary = build_summary(clean, quality, variant, THRESHOLD)
    dates = [value.date().isoformat() for value in clean["observed_at"]]
    return {
        "clean.csv": _to_csv(clean.assign(observed_at=dates)),
        "rejected.csv": _to_csv(rejected),
        "group_summary.csv": _to_csv(groups),
        "summary.json": json.dumps(
            summary, ensure_ascii=False, indent=2, allow_nan=False
        )
        + "\n",
    }


def write_outputs(outputs: dict[str, str], output_dir: Path) -> None:
    """Записати підготовлені файли; режим "x" не дає перезаписати наявні."""
    path = output_dir
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        for name, content in outputs.items():
            path = output_dir / name
            with path.open("x", encoding="utf-8", newline="") as stream:
                stream.write(content)
    except (OSError, UnicodeEncodeError) as exc:
        detail = getattr(exc, "strerror", None) or "помилка кодування"
        raise PipelineError(
            f"запис не вдався ({path}: {detail}). Результат неповний"
        ) from exc


def build_parser() -> argparse.ArgumentParser:
    """Створити парсер аргументів командного рядка."""
    parser = argparse.ArgumentParser(
        prog="python -m labs.lab05.main",
        description="Аналіз HTML-сторінок каталогу товарів (варіант 1).",
    )
    parser.add_argument(
        "--input-dir", required=True, type=Path, help="каталог із page_1/2.html"
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
        help="новий або порожній каталог результатів",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Запустити аналіз; коди завершення: 0, 1 (дані/файли), 2 (аргументи)."""
    args = build_parser().parse_args(argv)

    try:
        variant = resolve_variant(VARIANT_NUMBER)
    except ValueError as exc:
        print(f"Помилка варіанта: {exc}.", file=sys.stderr)
        return 2

    try:
        check_output_dir(args.output_dir)
        raw = load_records(args.input_dir)
        outputs = render_outputs(raw, variant, args.input_dir)
        write_outputs(outputs, args.output_dir)
    except PipelineError as exc:
        print(f"Помилка: {exc}.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(
            f"Помилка обчислення для даних з {args.input_dir}: {exc}.",
            file=sys.stderr,
        )
        return 1

    quality = json.loads(outputs["summary.json"])["quality"]
    print(
        f"Готово: карток {quality['raw_count']}, "
        f"відхилено {quality['rejected_count']}, "
        f"дублікатів {quality['duplicate_count']}, "
        f"чистих рядків {quality['clean_count']} "
        f"(без y: {quality['missing_y_count']})."
    )
    print(f"Файли записано в {args.output_dir}: {', '.join(outputs)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
