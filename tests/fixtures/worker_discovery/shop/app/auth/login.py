from app.auth.tokens import verify_session

def login(credentials):
    return verify_session(credentials)
