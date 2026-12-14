from app.billing.cancel import cancel_order

def test_cancel():
    assert cancel_order("fixture")
