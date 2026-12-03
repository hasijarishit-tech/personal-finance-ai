"""Generate a realistic synthetic year of personal transactions (INR) for a salaried
user in Bengaluru, plus a handful of deliberately anomalous transactions.

    python data/generate_sample.py

Outputs (deterministic, seed 42):
    data/sample_transactions.csv        <- what the app loads
    data/sample_anomaly_manifest.json   <- which rows were injected (for tests/demos only;
                                           the app never reads this)
"""
from __future__ import annotations

import csv
import json
import random
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
rng = random.Random(42)

START = date(2025, 11, 1)
END = date(2026, 11, 13)

rows = []


def add(d, hh, mm, merchant, amount, typ, cat, desc, loc="Bengaluru", direction="Debit", tag=None):
    rows.append({
        "dt": datetime(d.year, d.month, d.day, hh, mm), "merchant": merchant, "amount": round(amount, 2),
        "direction": direction, "type": typ, "category": cat, "description": desc, "location": loc, "tag": tag,
    })


def hour_between(lo, hi):
    return rng.randint(lo, hi), rng.randint(0, 59)


def variants(*names):
    return rng.choice(names)


# ------------------------------------------------------------------ fixed monthly
def monthly(d):
    day = d.day
    if day == 1:
        add(d, 9, 30, "ACME TECHNOLOGIES PVT LTD", 135000, "Transfer", "Income", "NEFT-ACME TECHNOLOGIES SALARY", direction="Credit")
    if day == 3:
        add(d, 10, 15, "Sharma Properties", 26000, "Transfer", "Rent", "NEFT-SHARMA PROPERTIES-RENT")
    if day == 4:
        add(d, 3, 15, "NETFLIX.COM", 649, "Auto-debit", "Subscriptions", "ACH D- NETFLIX", "Online")
    if day == 5:
        add(d, 9, 0, "ZERODHA COIN SIP", 5000, "Auto-debit", "Investments", "NACH-ZERODHA SIP")
    if day == 6:
        add(d, 4, 40, "SPOTIFY INDIA", 119, "Auto-debit", "Subscriptions", "ACH D- SPOTIFY", "Online")
    if day == 8:
        add(d, 6, 5, "JIO PREPAID RECHARGE", 749, "Auto-debit", "Utilities", "ACH D- RELIANCE JIO", "Online")
    if day == 10:
        add(d, 5, 20, "CULT.FIT", 1499, "Auto-debit", "Health", "ACH D- CULTFIT MEMBERSHIP")
    if day == 12:
        add(d, 11, 0, "BESCOM ELECTRICITY", rng.randint(1500, 2800), "UPI", "Utilities", "UPI-BESCOM-BILL PAYMENT")
    if day == 14:
        add(d, 7, 45, "ACT FIBERNET", 1049, "Auto-debit", "Utilities", "ACH D- ACT FIBERNET", "Online")
    if day == 21:
        add(d, 2, 30, "HDFC LIFE INSURANCE", 2500, "Auto-debit", "Insurance", "NACH-HDFC LIFE PREMIUM")
    if day == 28 and d.month in (1, 4, 7, 10):
        add(d, 14, 0, "SAVINGS INTEREST", rng.randint(900, 1400), "Transfer", "Income", "INTEREST CREDIT", direction="Credit")


# ------------------------------------------------------------------ daily habits
DINING_APPS = [("Swiggy", ["SWIGGY", "Swiggy*Order 48291", "UPI-SWIGGY"]), ("Zomato", ["ZOMATO", "UPI-ZOMATO-ORDER", "Zomato Online"])]
CAFES = ["Starbucks", "Third Wave Coffee", "Chai Point"]
RESTAURANTS = ["Toit Brewpub", "Truffles", "MTR 1924", "Corner House", "Empire Restaurant", "Meghana Foods",
               "Biriyani Zone", "Vidyarthi Bhavan", "Cafe Coffee Day", "Pizza Express", "Burma Burma", "Social Offline"]
GROCERS = [("BigBasket", ["BIGBASKET", "BigBasket*2K39"]), ("Blinkit", ["BLINKIT", "Blinkit Commerce"]), ("DMart", ["DMART AVENUE SUPERMARTS", "DMart Whitefield"])]
CABS = [("Uber", (120, 420)), ("Ola", (100, 350)), ("Rapido", (60, 180))]
FUEL = ["HP PETROL PUMP", "INDIAN OIL", "SHELL FUEL"]
SHOPS = [("Amazon", 0.09, (400, 3800)), ("Flipkart", 0.05, (400, 3500)), ("Myntra", 0.04, (600, 3000)), ("Decathlon", 0.012, (800, 3500))]
FRIENDS = ["Rohan Mehta", "Priya S", "Ankit Verma", "Neha Kapoor", "Karan Shah"]


def daily(d):
    weekend = d.weekday() >= 5
    # food delivery
    if rng.random() < (0.6 if weekend else 0.5):
        label, vs = rng.choices(DINING_APPS, weights=[3, 2])[0]
        hh, mm = hour_between(19, 22) if rng.random() < 0.6 else hour_between(12, 14)
        add(d, hh, mm, rng.choice(vs), rng.randint(180, 720), "UPI", "Dining", f"UPI-{label.upper()}-FOOD ORDER", "Bengaluru")
    if rng.random() < 0.27:
        hh, mm = hour_between(8, 11) if rng.random() < 0.6 else hour_between(16, 18)
        add(d, hh, mm, rng.choice(CAFES), rng.randint(120, 450), "Card", "Dining", "POS CAFE")
    if rng.random() < (0.16 if weekend else 0.04):
        hh, mm = hour_between(13, 15) if rng.random() < 0.4 else hour_between(19, 22)
        add(d, hh, mm, rng.choice(RESTAURANTS), rng.randint(700, 2400), rng.choice(["Card", "UPI"]), "Dining", "POS RESTAURANT")
    # groceries (~2 per week)
    if rng.random() < 0.29:
        label, vs = rng.choice(GROCERS)
        hh, mm = hour_between(18, 21) if rng.random() < 0.6 else hour_between(8, 10)
        add(d, hh, mm, rng.choice(vs), rng.randint(350, 2600), "UPI", "Groceries", f"UPI-{label.upper()}")
    # commute (weekdays)
    if not weekend and rng.random() < 0.65:
        r = rng.random()
        if r < 0.45:
            hh, mm = hour_between(8, 9) if rng.random() < 0.5 else hour_between(18, 19)
            add(d, hh, mm, "NAMMA METRO BMRCL", rng.randint(40, 110), "Card", "Transport", "BMRCL METRO RIDE")
        else:
            name, (lo, hi) = rng.choice(CABS)
            hh, mm = hour_between(8, 10) if rng.random() < 0.4 else hour_between(18, 22)
            add(d, hh, mm, name.upper() if rng.random() < 0.5 else name, rng.randint(lo, hi), "UPI", "Transport", f"UPI-{name.upper()}-RIDE")
    if weekend and rng.random() < 0.35:
        name, (lo, hi) = rng.choice(CABS)
        hh, mm = hour_between(11, 22)
        add(d, hh, mm, name, rng.randint(lo, hi), "UPI", "Transport", f"UPI-{name.upper()}-RIDE")
    # fuel
    if rng.random() < 0.085:
        hh, mm = hour_between(8, 20)
        add(d, hh, mm, rng.choice(FUEL), rng.randint(1200, 2400), "Card", "Fuel", "POS FUEL STATION")
    # shopping
    for name, p, (lo, hi) in SHOPS:
        if rng.random() < p * (1.4 if weekend else 0.9):
            hh, mm = hour_between(12, 23)
            add(d, hh, mm, name.upper() if rng.random() < 0.4 else name, rng.randint(lo, hi), "Card" if rng.random() < 0.6 else "UPI",
                "Shopping", f"ECOM {name.upper()}", "Online")
    # entertainment
    if rng.random() < (0.07 if weekend else 0.02):
        hh, mm = hour_between(17, 21)
        add(d, hh, mm, rng.choice(["BookMyShow", "PVR Cinemas"]), rng.randint(350, 1100), "Card", "Entertainment", "POS TICKETS")
    # health
    if rng.random() < 0.035:
        hh, mm = hour_between(9, 20)
        add(d, hh, mm, "APOLLO PHARMACY", rng.randint(120, 950), "UPI", "Health", "UPI-APOLLO PHARMACY")
    # ATM (~2/month)
    if rng.random() < 0.07:
        hh, mm = hour_between(10, 20)
        add(d, hh, mm, "ATM WDL KORAMANGALA", rng.choice([2000, 3000, 4000, 5000]), "ATM", "Cash Withdrawal", "ATM CASH WITHDRAWAL")
    # P2P transfers (~3/month)
    if rng.random() < 0.1:
        hh, mm = hour_between(10, 23)
        add(d, hh, mm, rng.choice(FRIENDS), rng.choice([200, 350, 500, 800, 1200, 2000, 2500]), "UPI", "Transfers", "UPI-P2P TRANSFER")


# ------------------------------------------------------------------ one-offs (legit but unusual)
def one_offs():
    # Goa trip, Feb 2026: new merchants, new location, higher spend -> medium/high alerts the user can approve
    g = date(2026, 2, 13)
    add(g, 6, 30, "INDIGO AIRLINES", 5800, "Card", "Travel", "ECOM INDIGO AIRLINES BLR-GOI", "Online")
    add(g, 13, 20, "Treebo Beach Resort", 9000, "Card", "Travel", "POS TREEBO HOTEL GOA", "Goa")
    add(g, 20, 45, "Britto's Shack", 2100, "Card", "Dining", "POS RESTAURANT GOA", "Goa")
    g2 = date(2026, 2, 14)
    add(g2, 9, 15, "Cafe Bodega", 650, "UPI", "Dining", "UPI-CAFE BODEGA", "Goa")
    add(g2, 15, 5, "Scuba Goa Adventures", 4500, "Card", "Entertainment", "POS WATERSPORTS", "Goa")
    add(g2, 21, 30, "Thalassa", 3200, "Card", "Dining", "POS RESTAURANT GOA", "Goa")
    add(date(2026, 2, 15), 11, 10, "INDIGO AIRLINES", 5600, "Card", "Travel", "ECOM INDIGO AIRLINES GOI-BLR", "Online")
    # Mumbai work trip, Jul 2026
    m = date(2026, 7, 8)
    add(m, 7, 10, "IRCTC", 1850, "Net Banking", "Travel", "IRCTC TICKET BLR-MUM", "Online")
    add(m, 19, 20, "Leopold Cafe", 1400, "Card", "Dining", "POS RESTAURANT MUMBAI", "Mumbai")
    add(date(2026, 7, 9), 8, 40, "Ola", 320, "UPI", "Transport", "UPI-OLA-RIDE", "Mumbai")
    # Courses / gifts
    add(date(2026, 1, 9), 21, 10, "COURSERA", 3999, "Card", "Education", "ECOM COURSERA", "Online")
    add(date(2026, 3, 22), 20, 30, "UDEMY", 499, "Card", "Education", "ECOM UDEMY", "Online")
    add(date(2026, 5, 3), 17, 20, "Tanishq", 14500, "Card", "Jewellery", "POS TANISHQ GIFT", "Bengaluru")
    add(date(2026, 4, 11), 13, 0, "Amazon", 899, "Card", "Refund", "REFUND AMAZON ORDER", "Online", direction="Credit")


# ------------------------------------------------------------------ injected anomalies
def anomalies():
    A = "anomaly"
    # Sept: shopping spree (several big shopping txns in ~3 hours)
    d = date(2026, 9, 27)
    add(d, 13, 5, "Myntra", 6499, "Card", "Shopping", "ECOM MYNTRA", "Online", tag=A)
    add(d, 13, 40, "Flipkart", 7999, "Card", "Shopping", "ECOM FLIPKART", "Online", tag=A)
    add(d, 14, 25, "Myntra", 5299, "Card", "Shopping", "ECOM MYNTRA", "Online", tag=A)
    add(d, 15, 10, "Amazon", 4799, "Card", "Shopping", "ECOM AMAZON", "Online", tag=A)
    # Oct 5: very large purchase at a familiar merchant
    add(date(2026, 10, 5), 16, 20, "Amazon", 54999, "Card", "Shopping", "ECOM AMAZON", "Online", tag=A)
    # Oct 14: large ATM withdrawal abroad late at night
    add(date(2026, 10, 14), 23, 41, "ATM WDL KORAMANGALA", 40000, "ATM", "Cash Withdrawal", "ATM CASH WITHDRAWAL LAGOS", "Lagos", tag=A)
    # Oct 22: duplicate charge at a familiar merchant
    add(date(2026, 10, 22), 14, 5, "Swiggy", 486, "UPI", "Dining", "UPI-SWIGGY-FOOD ORDER", "Bengaluru", tag=A)
    add(date(2026, 10, 22), 14, 8, "Swiggy", 486, "UPI", "Dining", "UPI-SWIGGY-FOOD ORDER", "Bengaluru", tag=A)
    # Oct 30: unknown recurring-style debit in the small hours
    add(date(2026, 10, 30), 1, 31, "PREMIUM VPN SERVICES", 2499, "Auto-debit", "Subscriptions", "ACH D- PREMIUM VPN SVC", "Online", tag=A)
    # Nov 5: subscription price jump
    add(date(2026, 11, 5), 3, 15, "NETFLIX.COM", 1799, "Auto-debit", "Subscriptions", "ACH D- NETFLIX", "Online", tag=A)
    # Nov 9: the flagship example
    add(date(2026, 11, 9), 2, 47, "XYZ Store", 8999, "UPI", "Electronics", "UPI-XYZ STORE", "Online", tag=A)
    # Nov 11: high-value overseas jewellery at night
    add(date(2026, 11, 11), 3, 12, "Luxe Jewellers Dubai", 64500, "Card", "Jewellery", "POS LUXE JEWELLERS DUBAI", "Dubai", tag=A)
    # Nov 12: card-testing burst on a brand-new merchant
    d = date(2026, 11, 12)
    add(d, 4, 2, "QuickPay Global", 1, "Card", "Other", "ECOM QUICKPAY GLOBAL", "Singapore", tag=A)
    add(d, 4, 3, "QuickPay Global", 10, "Card", "Other", "ECOM QUICKPAY GLOBAL", "Singapore", tag=A)
    add(d, 4, 5, "QuickPay Global", 49, "Card", "Other", "ECOM QUICKPAY GLOBAL", "Singapore", tag=A)
    add(d, 4, 6, "QuickPay Global", 4999, "Card", "Other", "ECOM QUICKPAY GLOBAL", "Singapore", tag=A)
    # Nov 13: crypto top-up in the small hours
    add(date(2026, 11, 13), 0, 52, "CryptoSwift Exchange", 25000, "UPI", "Investments", "UPI-CRYPTOSWIFT EXCHANGE", "Online", tag=A)


def build():
    d = START
    while d <= END:
        monthly(d)
        daily(d)
        d += timedelta(days=1)
    one_offs()
    # Remove any generated Netflix Nov-5 debit so the injected price-jump replaces it
    rows[:] = [r for r in rows if not (r["merchant"] == "NETFLIX.COM" and r["dt"].date() == date(2026, 11, 5) and r["tag"] is None)]
    anomalies()
    rows.sort(key=lambda r: (r["dt"], r["merchant"]))
    rows[:] = [r for r in rows if START <= r["dt"].date() <= END]


def main():
    build()
    csv_path = HERE / "sample_transactions.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "time", "merchant", "description", "amount", "direction", "type", "category", "location"])
        for r in rows:
            w.writerow([r["dt"].strftime("%Y-%m-%d"), r["dt"].strftime("%H:%M"), r["merchant"], r["description"],
                        f"{r['amount']:.2f}", r["direction"], r["type"], r["category"], r["location"]])
    manifest = [
        {"date": r["dt"].strftime("%Y-%m-%d"), "time": r["dt"].strftime("%H:%M"), "merchant": r["merchant"], "amount": r["amount"]}
        for r in rows if r["tag"]
    ]
    (HERE / "sample_anomaly_manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"Wrote {len(rows)} transactions ({len(manifest)} injected anomalies) to {csv_path}")


if __name__ == "__main__":
    main()
