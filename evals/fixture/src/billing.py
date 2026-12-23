"""Billing helpers."""


def add_totals(rows):
    """Return the sum of the amount column."""
    return sum(int(r["amount"]) for r in rows)


def report(rows):
    return "Total: %d" % add_totals(rows)
