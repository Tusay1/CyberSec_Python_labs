"""Очищення записів, групові зведення, обчислення NumPy та кореляція Пірсона.

Функції працюють лише з переданими даними: не читають і не записують файли.
"""

import re
from datetime import date
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from labs.lab05.parsing import RAW_COLUMNS

GROUPS = ("group-1", "group-2", "group-3", "group-4")
MISSING_Y_MARKERS = ("", "—")
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
MIN_PAIRS = 3

SUMMARY_COLUMNS = (
    "group",
    "rows",
    "known_y",
    "missing_y",
    "mean_y",
    "median_y",
    "above_count",
)


class CalculationError(ValueError):
    """Обчислення дало NaN або нескінченність."""


def build_raw_frame(records: list[dict[str, Any]]) -> pd.DataFrame:
    """Скласти первинну таблицю зі сталим набором стовпців."""
    return pd.DataFrame(records, columns=list(RAW_COLUMNS))


def is_real_date(text: str) -> bool:
    """Чи є рядок реальною календарною датою точно у форматі YYYY-MM-DD."""
    if not DATE_PATTERN.fullmatch(text):
        return False
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _to_number(text: pd.Series) -> pd.Series:
    """Перетворити рядки з десятковою комою або крапкою; невдалі → NaN."""
    prepared = text.str.strip().str.replace(",", ".", regex=False)
    return pd.to_numeric(prepared, errors="coerce").astype("float64")


def _is_valid_number(numbers: pd.Series) -> pd.Series:
    """Маска скінченних невід'ємних чисел."""
    return np.isfinite(numbers) & (numbers >= 0)


def clean_records(
    raw: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, int]]:
    """Очистити первинну таблицю.

    Повертає (clean, rejected, quality). Порядок рядків raw визначає,
    яка поява повторного record_id є першою.
    """
    raw = raw.reset_index(drop=True)
    record_id = raw["record_id"].str.strip()
    observed_at = raw["observed_at"]
    group = raw["group"].str.strip()
    x = _to_number(raw["x"])
    y = _to_number(raw["y"])
    y_allowed_missing = raw["y"].str.strip().isin(MISSING_Y_MARKERS)

    # Порядок перевірок: спочатку обов'язкові поля, потім числа.
    # Для рядка зберігається перша знайдена причина.
    checks = (
        (record_id != "", "порожній record_id"),
        (
            observed_at.map(is_real_date).astype(bool),
            "observed_at не є реальною датою у форматі YYYY-MM-DD",
        ),
        (group.isin(GROUPS), "невідома або порожня група"),
        (_is_valid_number(x), "x не є скінченним невід'ємним числом"),
        (
            y_allowed_missing | _is_valid_number(y),
            "y не є скінченним невід'ємним числом або дозволеним пропуском",
        ),
    )
    reason = pd.Series("", index=raw.index, dtype="object")
    for passed, message in checks:
        reason[(reason == "") & ~passed] = message

    valid = reason == ""
    rejected = raw[~valid].assign(reason=reason[~valid]).reset_index(drop=True)

    candidates = raw[valid].assign(
        record_id=record_id[valid],
        observed_at=pd.Series(
            [date.fromisoformat(text) for text in observed_at[valid]],
            index=raw.index[valid],
            dtype="object",
        ).astype("datetime64[s]"),
        group=group[valid],
        # Додавання 0.0 перетворює від'ємний нуль "-0" на звичайний 0.0.
        x=x[valid] + 0.0,
        y=y[valid].mask(y_allowed_missing[valid]) + 0.0,
    )
    clean = candidates.drop_duplicates(subset="record_id", keep="first").reset_index(
        drop=True
    )

    quality = {
        "raw_count": len(raw),
        "rejected_count": len(rejected),
        "duplicate_count": len(candidates) - len(clean),
        "clean_count": len(clean),
        "missing_y_count": int(clean["y"].isna().sum()),
    }
    accounted = (
        quality["rejected_count"] + quality["duplicate_count"] + quality["clean_count"]
    )
    if quality["raw_count"] != accounted:
        raise CalculationError("порушено баланс кількості записів після очищення")
    return clean, rejected, quality


def _require_finite(value: float, what: str) -> float:
    """Повернути звичайне число Python або повідомити про помилку обчислення."""
    if not np.isfinite(value):
        raise CalculationError(f"{what}: отримано NaN або нескінченність")
    return float(value)


def summarize_groups(clean: pd.DataFrame, threshold: float) -> pd.DataFrame:
    """Зведення за групами, відсортоване за назвою групи."""
    rows = []
    with np.errstate(over="ignore", invalid="ignore"):
        for name, frame in clean.groupby("group", sort=True):
            known = frame["y"].dropna()
            has_known = not known.empty
            rows.append(
                {
                    "group": name,
                    "rows": len(frame),
                    "known_y": len(known),
                    "missing_y": len(frame) - len(known),
                    "mean_y": _require_finite(known.mean(), f"середнє y ({name})")
                    if has_known
                    else None,
                    "median_y": _require_finite(known.median(), f"медіана y ({name})")
                    if has_known
                    else None,
                    "above_count": int((known >= threshold).sum()),
                }
            )
    summary = pd.DataFrame(rows, columns=list(SUMMARY_COLUMNS))
    return summary.astype({"mean_y": "float64", "median_y": "float64"})


def numpy_summary(y: pd.Series) -> dict[str, float | None]:
    """Середнє та стандартне відхилення (ddof=0) відомих значень y."""
    values = y.dropna().to_numpy(dtype="float64")
    if values.size == 0:
        return {"mean_y": None, "std_y": None}
    if not np.isfinite(values).all():
        raise CalculationError("серед значень y є нескінченні")
    with np.errstate(over="ignore", invalid="ignore"):
        mean = np.mean(values)
        std = np.std(values, ddof=0)
    return {
        "mean_y": _require_finite(mean, "середнє y"),
        "std_y": _require_finite(std, "стандартне відхилення y"),
    }


def correlate(frame: pd.DataFrame) -> dict[str, Any]:
    """Кореляція Пірсона за повними парами (x, y) одних і тих самих рядків."""
    complete = frame[frame["x"].notna() & frame["y"].notna()]
    x = complete["x"].to_numpy(dtype="float64")
    y = complete["y"].to_numpy(dtype="float64")
    pairs = int(x.size)

    if pairs < MIN_PAIRS:
        return {"pairs": pairs, "r": None, "status": "insufficient_data"}
    if (x == x[0]).all() or (y == y[0]).all():
        return {"pairs": pairs, "r": None, "status": "constant_input"}

    with np.errstate(over="ignore", invalid="ignore"):
        statistic = stats.pearsonr(x, y).statistic
    r = _require_finite(statistic, "коефіцієнт кореляції")
    return {"pairs": pairs, "r": r, "status": "ok"}


def build_summary(
    clean: pd.DataFrame, quality: dict[str, int], variant: int, threshold: float
) -> dict[str, Any]:
    """Скласти вміст summary.json лише зі звичайних типів Python."""
    return {
        "variant": variant,
        "threshold": threshold,
        "quality": dict(quality),
        "numpy_summary": numpy_summary(clean["y"]),
        "correlation": {
            "overall": correlate(clean),
            "by_group": {
                str(name): correlate(frame)
                for name, frame in clean.groupby("group", sort=True)
            },
        },
    }
