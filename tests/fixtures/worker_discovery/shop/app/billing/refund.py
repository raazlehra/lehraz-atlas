from app.notifications.email import send_notice

def refund_order(recipient):
    return send_notice(recipient)
