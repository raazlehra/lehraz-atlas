from app.auth.login import login
from app.auth.tokens import verify_session

def test_login():
    assert login("fixture") and verify_session("fixture")
