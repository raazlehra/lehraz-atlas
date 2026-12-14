from lab.shipping import parcel_quote

def test_quote():
    assert parcel_quote(2, 3) == 6
