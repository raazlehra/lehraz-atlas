from app.billing.totals import compute_total

def test_total():
    assert compute_total([10]) == 10.5
