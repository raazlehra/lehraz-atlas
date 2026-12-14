from app.billing.refund import refund_order

def test_refund():
    assert refund_order("fixture")
