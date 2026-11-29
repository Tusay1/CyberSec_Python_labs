"""Розбір HTML-сторінки в первинні записи (без читання файлів і аналізу чисел)."""

from bs4 import BeautifulSoup, Tag
from bs4.exceptions import ParserRejectedMarkup

CONTAINER_SELECTOR = "main#measurements"
CARD_SELECTOR = "article.measurement"

RAW_COLUMNS = (
    "source_file",
    "card_index",
    "record_id",
    "observed_at",
    "group",
    "x",
    "y",
)


class PageStructureError(ValueError):
    """Сторінка не має очікуваного контейнера або карток."""


def _text(card: Tag, selector: str) -> str:
    """Текст першого елемента картки без крайніх пробілів або порожній рядок."""
    element = card.select_one(selector)
    return "" if element is None else element.get_text(" ", strip=True)


def _attribute(element: Tag | None, name: str) -> str:
    """Значення атрибута без крайніх пробілів або порожній рядок."""
    if element is None:
        return ""
    return str(element.get(name, "")).strip()


def parse_page(html: str, source_file: str) -> list[dict[str, str | int]]:
    """Повернути первинні записи всіх карток із контейнера вимірювань.

    Поля x та y лишаються рядками. Кожне поле шукається лише всередині
    своєї картки, тому пропущений елемент не зсуває значення інших карток.
    """
    try:
        soup = BeautifulSoup(html, "html.parser")
    except ParserRejectedMarkup as exc:
        raise PageStructureError(f"{source_file}: HTML не вдалося розібрати") from exc

    container = soup.select_one(CONTAINER_SELECTOR)
    if container is None:
        raise PageStructureError(
            f"{source_file}: немає контейнера {CONTAINER_SELECTOR}"
        )
    cards = container.select(CARD_SELECTOR)
    if not cards:
        raise PageStructureError(
            f"{source_file}: у контейнері немає карток {CARD_SELECTOR}"
        )

    return [
        {
            "source_file": source_file,
            "card_index": index,
            "record_id": _attribute(card, "data-id"),
            "observed_at": _attribute(card.select_one("time"), "datetime"),
            "group": _text(card, ".group"),
            "x": _text(card, ".x"),
            "y": _text(card, ".y"),
        }
        for index, card in enumerate(cards, start=1)
    ]
