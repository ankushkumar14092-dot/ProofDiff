# ruff: noqa: S101

def legacy_limit(amount):
    assert amount <= 1000

def validate_amount(amount):
    assert amount > 0
