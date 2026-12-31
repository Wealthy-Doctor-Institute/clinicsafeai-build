"""Groups of items with the same type and value (R2.6, D-53, contract 0.12.0).

A file that names one person 140 times asks 140 questions with the same answer. Items of one type
whose values reduce to the same key form a group, and one decision can cover the group. A group
label ("g12") says nothing about its value and holds for one file only: groups are worked out again
after every change, because a decision, a new type or a linked name can move an item.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from contracts import Finding

from .names import NAME_TYPES, full_key
from .vault.tokens import normalize_value


@dataclass(frozen=True)
class GroupArgs:
    """
    Settings of the grouping.

    Attributes:
        grouped (tuple[str, ...]): Statuses of the items that belong to a group. Items the reviewer
            added, and the reviewer's own wording, are in no group.
        open (tuple[str, ...]): Statuses a group decision changes. An item replaced without a
            question, or already decided on its own, keeps its state (fail closed).
        prefix (str): First letter of a group label.
    """
    grouped: tuple[str, ...] = ("auto", "review", "removed_by_user", "kept_by_user")
    open: tuple[str, ...] = ("review",)
    prefix: str = "g"


ARGS = GroupArgs()


def group_key(category: str, value: str) -> tuple[str, str]:
    """
    Key under which items are the same value.

    Names are compared as the name linker compares them: given names first, without titles,
    credentials, accents or case, so "Liu, Grace" and "grace  liu" are one key and "John A. Smith"
    and "John B. Smith" are two (D-70). Every other type
    uses the vault's lookup key, so "(419) 555-0182" and "419.555.0182" are one key.

    Args:
        category (str): The item's type, a key of `contracts.CATEGORIES`.
        value (str): The item's text, or the full name the linker gave it.

    Returns:
        tuple[str, str]: The type and the reduced value. Two types never share a key.
    """
    if category in NAME_TYPES:
        if key := full_key(value):
            return category, " ".join(key)
    return category, normalize_value(category, value)


def assign_groups(findings: list[Finding], values: Mapping[str, str], hidden: Iterable[str],
                  args: GroupArgs = ARGS) -> None:
    """
    Sets `group` and `group_size` on every finding, in place.

    Labels are numbered in the order the findings are given, so a file read from the top shows
    g1 first.

    Args:
        findings (list[Finding]): The findings of one file, in reading order.
        values (Mapping[str, str]): finding_id -> the value to compare (the text, or a linked name).
        hidden (Iterable[str]): Unit ids of hidden content; their items are in no group, because
            they are never shown in the version to share.
        args (GroupArgs): Grouping settings.
    """
    hidden = set(hidden)
    members: dict[tuple[str, str], list[Finding]] = {}
    for f in findings:
        f.group, f.group_size = None, 1
        if f.status not in args.grouped or f.unit_id in hidden or f.finding_id not in values:
            continue
        key = group_key(f.category, values[f.finding_id])
        if key[1]:
            members.setdefault(key, []).append(f)
    for n, same in enumerate(members.values(), 1):
        for f in same:
            f.group, f.group_size = f"{args.prefix}{n}", len(same)


def still_open(findings: list[Finding], target: Finding, args: GroupArgs = ARGS) -> list[Finding]:
    """
    The items a group decision on `target` changes.

    Args:
        findings (list[Finding]): The findings of the file.
        target (Finding): The item the reviewer decided.
        args (GroupArgs): Grouping settings.

    Returns:
        list[Finding]: `target` first, then every other item of its group still to check.
    """
    if target.group is None:
        return [target]
    rest = [f for f in findings if f is not target and f.group == target.group and f.status in args.open]
    return [target, *rest]
