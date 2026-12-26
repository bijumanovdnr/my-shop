"""Manual bookkeeping only: never collects, transfers or refunds funds."""
import time

LABELS={"pending":"Kutilmoqda","paid":"To‘landi","refunded":"Qaytarildi"}
CODES=("pending","paid","refunded")
NEXT={"pending":{"paid"},"paid":{"pending","refunded"},"refunded":set()}

def options(shop,row):
    oid=row["id"]
    return [(shop.button("💳 "+LABELS[s],f"apay:{oid}:{i}"),)
            for i,s in enumerate(CODES) if s in NEXT.get(row["payment"],set())]

def prompt(shop,row,target):
    oid=row["id"]
    if target not in NEXT.get(row["payment"],set()):
        return shop.send(shop.admin,"Bu to‘lov holatiga o‘tib bo‘lmaydi.")
    if target=="paid":
        from fulfillment import quote_ok
        if not quote_ok(shop,row):
            return shop.send(shop.admin,"⛔ Avval buyurtma oynasida xarid oldi xarajatini tekshiring. Mijozdan pul so‘ramang.")
    message={"paid":"Pulni haqiqatan olganingizni tasdiqlang.",
             "refunded":"Pulni haqiqatan mijozga qaytarib bo‘lganingizni tasdiqlang.",
             "pending":"Avvalgi to‘langan belgisini xato kiritgan bo‘lsangiz, bekor qiling. Bu pulni qaytarmaydi."}[target]
    return shop.send(shop.admin,f"💳 #{oid} · {shop.money(row['price']*row['quantity'])}\n{message}\nBot hech qanday pul o‘tkazmaydi.",
        reply_markup=shop.keys((shop.button("✅ Ha, belgilash",f"apayok:{oid}:{CODES.index(target)}"),),(shop.button("‹ Orqaga",f"aorder:{oid}"),)))

def change(shop,row,target):
    old=row["payment"]
    if target not in NEXT.get(old,set()):
        return False
    if target=="paid":
        from fulfillment import quote_ok
        if not quote_ok(shop,row):
            shop.send(shop.admin,"⛔ Xarajat tekshiruvi eskirgan yoki xavfli. To‘lov belgilanmadi.")
            return False
    with shop.db:
        updated=shop.db.execute("UPDATE orders SET payment=?,payment_at=? WHERE id=? AND payment=?",(target,int(time.time()),row["id"],old))
        if updated.rowcount!=1: return False
    shop.best_effort(row["uid"],f"💳 Buyurtma #{row['id']} · To‘lov: {LABELS[target]}.")
    return True
