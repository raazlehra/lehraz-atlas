from app.billing.totals import compute_total
from app.inventory.reserve import reserve_stock
from app.storage.orders import save_order

def checkout(items):
    if reserve_stock(items):
        return save_order(compute_total(items))
