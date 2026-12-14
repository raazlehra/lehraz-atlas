from app.storage.orders import delete_order

def cancel_order(order):
    return delete_order(order)
