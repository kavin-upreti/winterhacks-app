"""The tables the screens need besides the akinator's: categories and danger checks."""

from dataclasses import dataclass
from functools import cache

from triage.engine import read_csv


@dataclass(frozen=True)
class Category:
    id: str
    label: str
    do_now: str  # the one thing to do right away, shown as soon as they pick this
    photo_helps: bool


@dataclass(frozen=True)
class DangerCheck:
    id: str
    text: str
    categories: tuple[str, ...]  # ("*",) = asked for every category


@cache
def categories() -> dict[str, Category]:
    return {
        row["id"]: Category(row["id"], row["label"], row["do_now"], row["photo_helps"] == "yes")
        for row in read_csv("categories.csv")
    }


@cache
def danger_checks() -> list[DangerCheck]:
    return [DangerCheck(row["id"], row["text"], tuple(row["categories"].split("|"))) for row in read_csv("danger.csv")]


def danger_checks_for(category: str) -> list[DangerCheck]:
    """The danger questions to ask after this category."""
    return [check for check in danger_checks() if "*" in check.categories or category in check.categories]
