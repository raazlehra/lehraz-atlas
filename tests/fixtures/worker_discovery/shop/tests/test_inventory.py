from app.inventory.reserve import reserve_stock

def test_reservation():
    assert reserve_stock([1])
