"""Build the sandbox database (read replica) and log file deterministically.

    python -m collectx.seed

Data covers 1-11 Dec 2026 (IST). The same seed always produces the same rows, so
investigation results and eval ground truth are reproducible.
"""
from __future__ import annotations

import json
import random
from datetime import date, datetime, time, timedelta, timezone

from .core import DB_PATH, IST, LOG_PATH, connect

SCHEMA = """
DROP TABLE IF EXISTS agents; DROP TABLE IF EXISTS accounts; DROP TABLE IF EXISTS payments;
DROP TABLE IF EXISTS dues; DROP TABLE IF EXISTS call_attempts; DROP TABLE IF EXISTS whatsapp_messages;
DROP TABLE IF EXISTS ptps;
CREATE TABLE agents (id INTEGER PRIMARY KEY, name TEXT, centre TEXT, joined_on TEXT);
CREATE TABLE accounts (id INTEGER PRIMARY KEY, customer_name TEXT, phone TEXT, bucket TEXT,
                       principal REAL, whatsapp_opt_in INTEGER, agent_id INTEGER);
CREATE TABLE payments (id INTEGER PRIMARY KEY, account_id INTEGER, agent_id INTEGER, amount REAL,
                       status TEXT, mode TEXT, paid_at TEXT, reversal_reason TEXT);
CREATE TABLE dues (id INTEGER PRIMARY KEY, account_id INTEGER, due_date TEXT, amount_due REAL);
CREATE TABLE call_attempts (id INTEGER PRIMARY KEY, agent_id INTEGER, account_id INTEGER, attempted_at TEXT,
                            result TEXT, carrier TEXT, connect_ms INTEGER, disposition TEXT);
CREATE TABLE whatsapp_messages (id INTEGER PRIMARY KEY, account_id INTEGER, template TEXT, sent_at TEXT,
                                status TEXT, error_code TEXT);
CREATE TABLE ptps (id INTEGER PRIMARY KEY, account_id INTEGER, agent_id INTEGER, promised_on TEXT,
                   promise_date TEXT, amount REAL, kept INTEGER);
"""

FIRST = ["Aarav", "Diya", "Kabir", "Isha", "Rohan", "Sneha", "Arjun", "Pooja", "Nikhil", "Kavya", "Siddharth",
         "Neha", "Manish", "Ritu", "Varun", "Anjali", "Karan", "Meghna", "Tarun", "Swati"]
LAST = ["Patil", "Joshi", "Kulkarni", "Deshmukh", "Sharma", "Gupta", "Singh", "Rathore", "Meena", "Jain", "Shah",
        "Kapoor", "Bhat", "Reddy"]
AGENTS = ["Amit Kale", "Bhavna Pawar", "Chetan Rao", "Divya Saini", "Farhan Qureshi", "Gauri Shinde",
          "Hitesh Jangid", "Jyoti Choudhary", "Lokesh Verma", "Mansi Thakur", "Naveen Bishnoi", "Payal Soni"]
START = date(2026, 12, 1)
DAYS = 11


def _utc(d: date, t: time) -> str:
    return datetime.combine(d, t, tzinfo=IST).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def build(seed: int = 42) -> dict:
    rnd = random.Random(seed)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(DB_PATH)
    conn.executescript(SCHEMA)
    logs: list[dict] = []

    for i, name in enumerate(AGENTS, 1):
        conn.execute("INSERT INTO agents VALUES (?,?,?,?)", (i, name, "Pune" if i <= 6 else "Jaipur", "2025-0%d-01" % (i % 9 + 1)))

    for i in range(1, 301):
        conn.execute(
            "INSERT INTO accounts VALUES (?,?,?,?,?,?,?)",
            (i, f"{rnd.choice(FIRST)} {rnd.choice(LAST)}", f"9{rnd.randint(100000000, 999999999)}",
             rnd.choice(["0-30", "31-60", "61-90", "90+"]), rnd.choice([25000, 40000, 60000, 90000, 150000]),
             1 if rnd.random() < 0.82 else 0, rnd.randint(1, 12)),
        )

    pid = 0
    for d_i in range(DAYS):
        day = START + timedelta(days=d_i)
        # dues
        for acc in rnd.sample(range(1, 301), 60):
            conn.execute("INSERT INTO dues (account_id, due_date, amount_due) VALUES (?,?,?)",
                         (acc, day.isoformat(), rnd.choice([1500, 2500, 3200, 4800, 6000])))
        # payments: mostly business hours, some just after midnight IST (UTC previous day)
        for _ in range(rnd.randint(34, 46)):
            pid += 1
            if rnd.random() < 0.12:
                t = time(rnd.randint(0, 5), rnd.randint(0, 59), rnd.randint(0, 59))
                if t >= time(5, 30):
                    t = time(5, 10)
            else:
                t = time(rnd.randint(8, 22), rnd.randint(0, 59), rnd.randint(0, 59))
            reversed_ = rnd.random() < 0.07
            amount = float(rnd.choice([1500, 2500, 3200, 4800, 6000, 1250.5, 999.99]))
            acc = rnd.randint(1, 300)
            conn.execute(
                "INSERT INTO payments VALUES (?,?,?,?,?,?,?,?)",
                (pid, acc, rnd.randint(1, 12), amount, "reversed" if reversed_ else "success",
                 rnd.choice(["UPI", "NACH", "cash", "card"]), _utc(day, t),
                 rnd.choice(["NACH bounce", "cheque returned"]) if reversed_ else None),
            )
            if reversed_:
                logs.append({"ts": _utc(day, t).replace(" ", "T") + "+00:00", "level": "WARN", "module": "payments",
                             "event": "payment.reversed", "payment_id": pid, "amount": amount})
        # calls
        for _ in range(140):
            hour = rnd.choice([8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 18, 19, 19, 20])
            t = time(hour, rnd.randint(0, 59))
            carrier = rnd.choice(["TelcoA", "TelcoB", "TelcoC"])
            slow = carrier == "TelcoB" and 17 <= hour < 19
            connect_ms = rnd.randint(6200, 9800) if slow else rnd.randint(700, 2100)
            blocked = hour >= 19
            agent = rnd.randint(1, 12)
            acc = rnd.randint(1, 300)
            result = "blocked" if blocked else rnd.choice(["connected", "connected", "no_answer", "busy"])
            disposition = None if result != "connected" else rnd.choice(
                ["PTP", "PTP", "callback", "refused", "wrong_number", "paid_already"])
            conn.execute(
                "INSERT INTO call_attempts (agent_id, account_id, attempted_at, result, carrier, connect_ms, disposition)"
                " VALUES (?,?,?,?,?,?,?)",
                (agent, acc, _utc(day, t), result, carrier, None if blocked else connect_ms, disposition),
            )
            ts = _utc(day, t).replace(" ", "T") + "+00:00"
            if blocked:
                logs.append({"ts": ts, "level": "INFO", "module": "dialer", "event": "call.blocked",
                             "agent_id": agent, "account_id": acc, "code": "CALL_WINDOW_CLOSED",
                             "rule": "calling_hours.yaml 08:00-19:00 Asia/Kolkata"})
            elif slow:
                logs.append({"ts": ts, "level": "WARN", "module": "dialer", "event": "dialer.connect.slow",
                             "carrier": carrier, "connect_ms": connect_ms})
        # whatsapp
        for _ in range(50):
            acc = rnd.randint(1, 300)
            t = time(rnd.randint(9, 17), rnd.randint(0, 59))
            after_bad_release = day >= date(2026, 11, 29)
            template = "payment_reminder_v2" if after_bad_release else "payment_reminder_v3"
            if after_bad_release and rnd.random() < 0.93:
                status, code = "failed", "132001"
            elif rnd.random() < 0.05:
                status, code = "failed", "131026"
            else:
                status, code = rnd.choice(["delivered", "read", "read"]), None
            conn.execute("INSERT INTO whatsapp_messages (account_id, template, sent_at, status, error_code)"
                         " VALUES (?,?,?,?,?)", (acc, template, _utc(day, t), status, code))
            if status == "failed" and code == "132001" and rnd.random() < 0.3:
                logs.append({"ts": _utc(day, t).replace(" ", "T") + "+00:00", "level": "ERROR", "module": "whatsapp",
                             "event": "send.failed", "template": template, "error_code": code,
                             "provider_message": "Template is paused or not approved"})
        # promises to pay
        for _ in range(20):
            conn.execute("INSERT INTO ptps (account_id, agent_id, promised_on, promise_date, amount, kept)"
                         " VALUES (?,?,?,?,?,?)",
                         (rnd.randint(1, 300), rnd.randint(1, 12), day.isoformat(),
                          (day + timedelta(days=rnd.randint(1, 5))).isoformat(),
                          rnd.choice([1500, 2500, 3200]), 1 if rnd.random() < 0.58 else 0))
        # dashboard API access log
        logs.append({"ts": _utc(day, time(9, 5)).replace(" ", "T") + "+00:00", "level": "INFO",
                     "module": "dashboard", "event": "summary.served", "date": day.isoformat(), "cache": "miss"})

    conn.commit()
    conn.close()
    logs.sort(key=lambda r: r["ts"])
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("w", encoding="utf-8") as fh:
        for rec in logs:
            fh.write(json.dumps(rec) + "\n")
    return {"db": str(DB_PATH), "log": str(LOG_PATH), "payments": pid, "log_lines": len(logs)}


def ensure_built() -> None:
    if not DB_PATH.exists() or not LOG_PATH.exists():
        build()


if __name__ == "__main__":
    print(build())
