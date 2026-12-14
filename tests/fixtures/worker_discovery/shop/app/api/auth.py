from app.auth.login import login

def login_endpoint(credentials):
    return login(credentials)
