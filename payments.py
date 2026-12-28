"""Manual bookkeeping only: never collects, transfers or refunds funds."""
import time
import loyalty

LABELS={"pending":"Kutilmoqda","paid":"To‘landi","refunded":"Qaytarildi","partial":"Avans to‘landi"}
# Preserve existing callback indices for old payment records.
CODES=("pending","paid","refunded","partial")
NEXT={"pending":{"paid"},"paid":{"pending","refunded"},"refunded":set(),"partial":{"paid","refunded"}}

def targets(shop,row):
    p=loyalty.plan(shop,row["id"])
    if p:
        if row["payment"]=="pending" and row["status"] in ("yangi","qabul"): return {"partial"}
        if row["payment"]=="partial": return {"refunded","paid"} if row["status"]=="tayyor" else {"refunded"}
        if row["payment"]=="paid": return {"refunded"}
        return set()
    return NEXT.get(row["payment"],set()) if row["payment"]!="partial" else set()

def options(shop,row):
    oid=row["id"]
    return [(shop.button("💳 "+LABELS[s],f"apay:{oid}:{i}"),)
            for i,s in enumerate(CODES) if s in targets(shop,row)]

def guard(shop,row,target):
    p=loyalty.plan(shop,row["id"])
    if target=="partial" or target=="paid" and not p:
        from fulfillment import quote_ok, requires_quote, obj
        if not quote_ok(shop,row):
            shop.send(shop.admin,"⛔ Avval xarid oldi zaxirali xarajatni tekshiring. Mijozdan pul so‘ramang.")
            return False
        if p and requires_quote(shop,row):
            cost=obj(shop,f"fulfill:quote:{row['id']}").get("cost")
            if type(cost) is not int or cost>p["advance"] or p["total"]-p["discount"]-cost<max(10000*row["quantity"],(cost*15+99)//100):
                shop.send(shop.admin,"⛔ Amaldagi xarajat bu rejaning avansidan yuqori yoki foyda yetarli emas. Pulni belgilamang; mijoz bilan qayta kelishing.")
                return False
    return True

def prompt(shop,row,target):
    oid=row["id"]
    if target not in targets(shop,row): return shop.send(shop.admin,"Bu to‘lov holatiga o‘tib bo‘lmaydi.")
    if not guard(shop,row,target): return
    p=loyalty.plan(shop,oid)
    amount=row["price"]*row["quantity"]
    if p:
        if target=="partial" or target=="refunded" and row["payment"]=="partial": amount=p["advance"]
        elif target=="paid": amount=p["total"]-p["discount"]-p["advance"]
        else: amount=p["total"]-p["discount"]
    message={"partial":"Avansni haqiqatan olganingizni tasdiqlang.",
             "paid":"Ko‘rsatilgan pulni haqiqatan olganingizni tasdiqlang.",
             "refunded":"Ko‘rsatilgan pulni haqiqatan mijozga qaytarib bo‘lganingizni tasdiqlang.",
             "pending":"Avvalgi to‘langan belgisini xato kiritgan bo‘lsangiz, bekor qiling. Bu pulni qaytarmaydi."}[target]
    return shop.send(shop.admin,f"💳 #{oid} · {shop.money(amount)}\n{message}\nBot hech qanday pul o‘tkazmaydi.",
        reply_markup=shop.keys((shop.button("✅ Ha, belgilash",f"apayok:{oid}:{CODES.index(target)}"),),(shop.button("‹ Orqaga",f"aorder:{oid}"),)))

def change(shop,row,target,proof_record=None):
    old=row["payment"]
    if target in ("partial","paid"):
        import payment_receipts
        pending=payment_receipts.pending_proof(shop,row)
        if pending and (not proof_record or pending.get("id")!=proof_record.get("id")):
            shop.send(shop.admin,"Avval kutilayotgan chekni Cheklar bo‘limida bankdan tekshiring.")
            return False
    if target not in targets(shop,row) or not guard(shop,row,target): return False
    with shop.db:
        updated=shop.db.execute("UPDATE orders SET payment=?,payment_at=? WHERE id=? AND payment=?",(target,int(time.time()),row["id"],old))
        if updated.rowcount!=1: return False
        if proof_record is not None:
            import json
            proof_record={**proof_record,"state":"approved"}
            shop.db.execute("UPDATE settings SET value=? WHERE key=?",(json.dumps(proof_record),f"payment:proof:{proof_record['id']}"))
    fresh=shop.db.execute("SELECT * FROM orders WHERE id=?",(row["id"],)).fetchone()
    if target=="refunded": loyalty.release_discount(shop,fresh)
    loyalty.settle(shop,row["id"])
    shop.best_effort(row["uid"],f"💳 Buyurtma #{row['id']} · To‘lov: {LABELS[target]}."+
        ("\n"+loyalty.plan_text(shop,fresh) if loyalty.plan(shop,row["id"]) else ""))
    loyalty.invite(shop,fresh)
    return True

