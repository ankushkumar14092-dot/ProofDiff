# ruff: noqa: S101

def legacy_limit(amount):
    assert amount <= 1000

def validate_amount(amount):
    if amount <= 0:
        raise ValueError("Amount must be positive")
