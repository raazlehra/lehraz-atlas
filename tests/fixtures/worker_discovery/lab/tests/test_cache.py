from lab.cache import cache_limit

def test_cache():
    assert cache_limit() == 32
