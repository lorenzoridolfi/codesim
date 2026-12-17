"""Vary only the spelling of local identifiers."""


def total_price(items: list[int]) -> int:
    """Sum item prices.

    Args:
        items: Prices in cents.

    Returns:
        Total price in cents.
    """
    total = 0
    for item in items:
        total += item
    return total


def sum_rows(rows: list[int]) -> int:
    """Sum the rows of a ledger.

    Args:
        rows: Individual charges.

    Returns:
        Combined charge.
    """
    acc = 0
    for row in rows:
        acc += row
    return acc
