"""Тести ЛР №5: парсинг, очищення, зведення, кореляція та CLI (без мережі)."""

import json
import math
from pathlib import Path

import pandas as pd
import pytest

from labs.lab05 import main
from labs.lab05.analysis import (
    CalculationError,
    build_raw_frame,
    build_summary,
    clean_records,
    correlate,
    numpy_summary,
    summarize_groups,
)
from labs.lab05.parsing import PageStructureError, parse_page

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "variant_01"
OUTPUT_NAMES = ["clean.csv", "group_summary.csv", "rejected.csv", "summary.json"]


def record(index=1, **changes):
    """Придатний первинний запис, у якому можна замінити окремі поля."""
    base = {
        "source_file": "page_1.html",
        "card_index": index,
        "record_id": f"id-{index}",
        "observed_at": "2026-10-19",
        "group": "group-1",
        "x": str(index),
        "y": str(index * 10),
    }
    return base | changes


def clean_of(*records):
    return clean_records(build_raw_frame(list(records)))


def card(record_id="a", x="1", y="10", group="group-1", day="2026-10-19"):
    return (
        f'<article class="measurement featured" data-id="{record_id}">'
        f'<h2>Картка <span>7</span></h2><time datetime="{day}">дата</time>'
        f'<span class="group"> {group} </span>'
        f'<span class="x"> {x} </span><span class="y"> {y} </span></article>'
    )


def page(*cards):
    return f'<main id="measurements">{"".join(cards)}</main>'


def write_pages(directory, first, second=None):
    directory.mkdir()
    (directory / "page_1.html").write_text(first, encoding="utf-8")
    (directory / "page_2.html").write_text(
        second if second is not None else page(card("b", x="2", y="20")),
        encoding="utf-8",
    )
    return directory


def run_cli(capsys, input_dir, output_dir):
    code = main.main(["--input-dir", str(input_dir), "--output-dir", str(output_dir)])
    out, err = capsys.readouterr()
    return code, out, err


# --- Розбір HTML ---


def test_parse_takes_only_cards_inside_container():
    html = (
        '<aside><span class="y">999999</span></aside>'
        + card("outside")
        + page(card("inside", x="0", y="50,00"))
    )
    assert parse_page(html, "page_1.html") == [
        {
            "source_file": "page_1.html",
            "card_index": 1,
            "record_id": "inside",
            "observed_at": "2026-10-19",
            "group": "group-1",
            "x": "0",
            "y": "50,00",
        }
    ]


def test_parse_missing_elements_become_empty_without_shifting_values():
    html = page(
        '<article class="measurement"><span class="x">5</span></article>',
        card("second", y="—"),
    )
    first, second = parse_page(html, "page_2.html")
    assert first == {
        "source_file": "page_2.html",
        "card_index": 1,
        "record_id": "",
        "observed_at": "",
        "group": "",
        "x": "5",
        "y": "",
    }
    assert (second["card_index"], second["record_id"], second["y"]) == (
        2,
        "second",
        "—",
    )


@pytest.mark.parametrize(
    "html",
    [
        "",
        "<main>" + card() + "</main>",
        '<main id="measurements"></main>',
        '<main id="measurements"></main>' + card(),
    ],
)
def test_parse_rejects_wrong_page_structure(html):
    with pytest.raises(PageStructureError):
        parse_page(html, "page_1.html")


# --- Очищення ---


def test_decimal_comma_missing_y_and_bad_text():
    clean, rejected, quality = clean_of(
        record(1, x=" 2,5 ", y="12,5"),
        record(2, y="—"),
        record(3, y=""),
        record(4, y="abc"),
        record(5, x="0", y="0"),
    )
    assert clean["record_id"].tolist() == ["id-1", "id-2", "id-3", "id-5"]
    assert clean.loc[0, "x"] == pytest.approx(2.5)
    assert clean.loc[0, "y"] == pytest.approx(12.5)
    assert clean["y"].isna().tolist() == [False, True, True, False]
    assert clean.loc[3, "y"] == 0.0
    assert pd.api.types.is_float_dtype(clean["x"])
    assert pd.api.types.is_float_dtype(clean["y"])
    assert pd.api.types.is_datetime64_dtype(clean["observed_at"])
    assert rejected["record_id"].tolist() == ["id-4"]
    assert rejected.loc[0, "y"] == "abc"
    assert rejected.loc[0, "reason"].startswith("y ")
    assert quality["missing_y_count"] == 2


@pytest.mark.parametrize("field", ["x", "y"])
@pytest.mark.parametrize(
    "value",
    ["abc", "-1", "-0,5", "nan", "NaN", "inf", "-inf", "1e400", "9" * 400, "1 000"],
)
def test_invalid_numbers_are_rejected(field, value):
    clean, rejected, _ = clean_of(record(**{field: value}))
    assert clean.empty
    assert rejected.loc[0, field] == value
    assert rejected.loc[0, "reason"].startswith(f"{field} ")


@pytest.mark.parametrize("value", ["", "—"])
def test_x_is_required(value):
    clean, rejected, _ = clean_of(record(x=value))
    assert clean.empty
    assert rejected.loc[0, "reason"].startswith("x ")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("record_id", ""),
        ("record_id", "   "),
        ("observed_at", ""),
        ("observed_at", "2026-02-30"),
        ("observed_at", "2026-2-3"),
        ("observed_at", "20261019"),
        ("observed_at", "2026-W43-1"),
        ("observed_at", "2026-10-19T00:00"),
        ("group", ""),
        ("group", "group-5"),
        ("group", "Group-1"),
    ],
)
def test_required_fields(field, value):
    clean, rejected, quality = clean_of(record(**{field: value}))
    assert clean.empty
    assert rejected.loc[0, "reason"]
    assert quality["rejected_count"] == 1


def test_first_valid_duplicate_is_kept_and_counted_separately():
    clean, rejected, quality = clean_of(
        record(1, record_id="dup", y="помилка"),
        record(2, record_id="dup", y="20"),
        record(3, record_id=" dup ", y="30", source_file="page_2.html"),
        record(4),
    )
    assert clean["record_id"].tolist() == ["dup", "id-4"]
    assert clean.loc[0, "y"] == 20.0
    assert (clean.loc[0, "source_file"], clean.loc[0, "card_index"]) == (
        "page_1.html",
        2,
    )
    assert len(rejected) == 1
    assert quality == {
        "raw_count": 4,
        "rejected_count": 1,
        "duplicate_count": 1,
        "clean_count": 2,
        "missing_y_count": 0,
    }


def test_large_valid_value_is_not_dropped():
    clean, _, _ = clean_of(record(1), record(2, y="1000000000"))
    assert clean["y"].tolist() == [10.0, 1e9]


# --- Контрольний приклад із розділу 6.2 ---


@pytest.fixture
def control():
    clean, _, quality = clean_of(record(1, y="10"), record(2, y="—"), record(3, y="30"))
    return clean, quality


def test_control_group_summary(control):
    clean, _ = control
    assert summarize_groups(clean, 30).to_dict("records") == [
        {
            "group": "group-1",
            "rows": 3,
            "known_y": 2,
            "missing_y": 1,
            "mean_y": 20.0,
            "median_y": 20.0,
            "above_count": 1,
        }
    ]


def test_control_summary_json(control):
    clean, quality = control
    summary = build_summary(clean, quality, variant=1, threshold=30)
    not_enough = {"pairs": 2, "r": None, "status": "insufficient_data"}
    assert summary == {
        "variant": 1,
        "threshold": 30,
        "quality": {
            "raw_count": 3,
            "rejected_count": 0,
            "duplicate_count": 0,
            "clean_count": 3,
            "missing_y_count": 1,
        },
        "numpy_summary": {"mean_y": 20.0, "std_y": pytest.approx(10.0)},
        "correlation": {"overall": not_enough, "by_group": {"group-1": not_enough}},
    }
    json.dumps(summary, allow_nan=False)


def test_groups_are_sorted_and_group_without_known_y():
    clean, _, _ = clean_of(
        record(1, group="group-3", y="5"), record(2, group="group-2", y="")
    )
    summary = summarize_groups(clean, 0)
    assert summary["group"].tolist() == ["group-2", "group-3"]
    assert math.isnan(summary.loc[0, "mean_y"])
    assert math.isnan(summary.loc[0, "median_y"])
    assert summary["above_count"].tolist() == [0, 1]


def test_mean_and_median_differ():
    clean, _, _ = clean_of(record(1, y="1"), record(2, y="2"), record(3, y="9"))
    row = summarize_groups(clean, 100).loc[0]
    assert (row["mean_y"], row["median_y"]) == (4.0, 2.0)


# --- Кореляція та обчислення ---


@pytest.mark.parametrize(
    ("x", "y", "expected_r"),
    [([1, 2, 3], [3, 2, 1], -1.0), ([1, 2, 3], [2, 4, 6], 1.0)],
)
def test_pearson_for_paired_values(x, y, expected_r):
    result = correlate(pd.DataFrame({"x": x, "y": y}, dtype="float64"))
    assert (result["pairs"], result["status"]) == (3, "ok")
    assert result["r"] == pytest.approx(expected_r)


def test_pairs_stay_in_their_rows_when_y_is_missing():
    frame = pd.DataFrame({"x": [1.0, 100.0, 2.0, 3.0], "y": [3.0, None, 2.0, 1.0]})
    result = correlate(frame)
    assert result["pairs"] == 3
    assert result["r"] == pytest.approx(-1.0)


@pytest.mark.parametrize(("x", "y"), [([5, 5, 5], [1, 2, 3]), ([1, 2, 3], [7, 7, 7])])
def test_constant_column(x, y):
    result = correlate(pd.DataFrame({"x": x, "y": y}, dtype="float64"))
    assert result == {"pairs": 3, "r": None, "status": "constant_input"}


def test_pair_count_is_checked_before_constant_input():
    result = correlate(pd.DataFrame({"x": [5.0, 5.0], "y": [1.0, 1.0]}))
    assert result == {"pairs": 2, "r": None, "status": "insufficient_data"}


def test_non_finite_library_result_is_an_error(monkeypatch):
    class Result:
        statistic = float("nan")

    monkeypatch.setattr("labs.lab05.analysis.stats.pearsonr", lambda x, y: Result())
    with pytest.raises(CalculationError):
        correlate(pd.DataFrame({"x": [1.0, 2.0, 3.0], "y": [1.0, 2.0, 4.0]}))


def test_numpy_summary_without_known_values():
    assert numpy_summary(pd.Series([None, None], dtype="float64")) == {
        "mean_y": None,
        "std_y": None,
    }


def test_numpy_overflow_is_an_error():
    with pytest.raises(CalculationError):
        numpy_summary(pd.Series([1e308, 1e308]))


# --- CLI та файли ---


def test_full_run_on_own_variant(tmp_path, capsys):
    """Контрольні кількості з розділу 6.1 і статистики, обчислені вручну."""
    output = tmp_path / "new" / "run"
    code, out, err = run_cli(capsys, DATA_DIR, output)
    assert (code, err) == (0, "")
    assert "Готово" in out
    assert sorted(path.name for path in output.iterdir()) == OUTPUT_NAMES

    summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert (summary["variant"], summary["threshold"]) == (1, 1000)
    assert summary["quality"] == {
        "raw_count": 40,
        "rejected_count": 4,
        "duplicate_count": 2,
        "clean_count": 34,
        "missing_y_count": 2,
    }
    # Відомі y — це 50, 100, ..., 1600 (32 значення з кроком 50).
    assert summary["numpy_summary"]["mean_y"] == pytest.approx(825.0)
    assert summary["numpy_summary"]["std_y"] == pytest.approx(
        50 * math.sqrt((32**2 - 1) / 12)
    )
    assert summary["correlation"]["overall"]["pairs"] == 32
    by_group = summary["correlation"]["by_group"]
    assert [item["pairs"] for item in by_group.values()] == [8, 8, 8, 8]
    assert by_group["group-4"] == {"pairs": 8, "r": None, "status": "constant_input"}

    groups = pd.read_csv(output / "group_summary.csv")
    assert groups["rows"].tolist() == [9, 9, 8, 8]
    assert groups["known_y"].tolist() == [8, 8, 8, 8]
    assert groups["mean_y"].tolist() == [750.0, 800.0, 850.0, 900.0]
    assert groups["median_y"].tolist() == [750.0, 800.0, 850.0, 900.0]
    # 1000 рівно на порозі (V01-020, group-4) входить до відбору.
    assert groups["above_count"].tolist() == [3, 3, 3, 4]

    clean = pd.read_csv(output / "clean.csv")
    assert len(clean) == 34
    assert clean["y"].isna().sum() == 2
    assert clean.loc[0, "observed_at"] == "2026-10-19"
    assert len(pd.read_csv(output / "rejected.csv")) == 4


def test_empty_rejected_has_header_and_all_y_missing(tmp_path, capsys):
    source = write_pages(
        tmp_path / "in", page(card("a", y="—")), page(card("b", x="2", y=""))
    )
    output = tmp_path / "out"
    output.mkdir()  # порожній наявний каталог дозволений
    assert run_cli(capsys, source, output)[0] == 0

    assert (output / "rejected.csv").read_text(encoding="utf-8") == (
        "source_file,card_index,record_id,observed_at,group,x,y,reason\n"
    )
    assert (output / "group_summary.csv").read_text(encoding="utf-8").splitlines()[
        1
    ] == "group-1,2,0,2,,,0"
    summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert summary["numpy_summary"] == {"mean_y": None, "std_y": None}
    assert summary["correlation"]["overall"] == {
        "pairs": 0,
        "r": None,
        "status": "insufficient_data",
    }


def test_non_empty_output_dir_is_not_overwritten(tmp_path, capsys):
    output = tmp_path / "out"
    output.mkdir()
    (output / "summary.json").write_text("старе", encoding="utf-8")
    code, out, err = run_cli(capsys, DATA_DIR, output)
    assert (code, out) == (1, "")
    assert "не порожній" in err
    assert str(output) in err
    assert (output / "summary.json").read_text(encoding="utf-8") == "старе"
    assert [path.name for path in output.iterdir()] == ["summary.json"]


def test_output_path_is_a_file(tmp_path, capsys):
    output = tmp_path / "file"
    output.write_text("x", encoding="utf-8")
    code, _, err = run_cli(capsys, DATA_DIR, output)
    assert code == 1
    assert "не є каталогом" in err


def assert_failed_without_output(capsys, source, output, message):
    code, out, err = run_cli(capsys, source, output)
    assert (code, out) == (1, "")
    assert message in err
    assert str(source) in err
    assert "Traceback" not in err
    assert not output.exists()


def test_missing_second_page(tmp_path, capsys):
    source = write_pages(tmp_path / "in", page(card()))
    (source / "page_2.html").unlink()
    assert_failed_without_output(capsys, source, tmp_path / "out", "не знайдено")


def test_invalid_utf8(tmp_path, capsys):
    source = write_pages(tmp_path / "in", page(card()))
    (source / "page_2.html").write_bytes(b"\xff\xfe\xfa")
    assert_failed_without_output(capsys, source, tmp_path / "out", "UTF-8")


def test_page_without_container(tmp_path, capsys):
    source = write_pages(tmp_path / "in", "<p>порожньо</p>")
    assert_failed_without_output(capsys, source, tmp_path / "out", "контейнера")


def test_no_valid_rows(tmp_path, capsys):
    source = write_pages(tmp_path / "in", page(card("")), page(card(x="-1")))
    assert_failed_without_output(capsys, source, tmp_path / "out", "придатних")


def test_calculation_error_happens_before_writing(tmp_path, capsys):
    source = write_pages(
        tmp_path / "in", page(card("a", y="1e308")), page(card("b", y="1e308"))
    )
    assert_failed_without_output(capsys, source, tmp_path / "out", "обчислення")


def test_write_failure_reports_incomplete_result(tmp_path, capsys, monkeypatch):
    real_open = Path.open

    def failing_open(self, mode="r", *args, **kwargs):
        if mode == "x" and self.name == "group_summary.csv":
            raise OSError(28, "No space left on device")
        return real_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", failing_open)
    output = tmp_path / "out"
    code, out, err = run_cli(capsys, DATA_DIR, output)
    assert (code, out) == (1, "")
    assert "Результат неповний" in err
    assert str(output / "group_summary.csv") in err


def test_missing_arguments_exit_with_code_2():
    with pytest.raises(SystemExit) as excinfo:
        main.main([])
    assert excinfo.value.code == 2


def test_resolve_variant_wraps_group_list_number():
    assert main.resolve_variant(16) == 1
    assert main.resolve_variant(1) == 1


@pytest.mark.parametrize("number", [0, -1, True, "16", 16.0, None, 2, 15])
def test_bad_or_unimplemented_variant(number):
    with pytest.raises(ValueError, match="VARIANT_NUMBER"):
        main.resolve_variant(number)


def test_variant_error_returns_2(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(main, "VARIANT_NUMBER", 2)
    code, _, err = run_cli(capsys, DATA_DIR, tmp_path / "out")
    assert code == 2
    assert "варіант" in err
    assert not (tmp_path / "out").exists()
