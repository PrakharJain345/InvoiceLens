import json
import os
import shutil
import sqlite3
from contextlib import asynccontextmanager, closing
from datetime import date
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Literal

import numpy as np
from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from scipy.optimize import linear_sum_assignment

from extract import parse
from matcher import match, normalize

ROOT = Path(__file__).resolve().parent
DB = os.getenv("LENS_DB", str(ROOT / "reviews.db"))
APP_VERSION = "1.1.0"

ALLOWED_SAMPLES = {
    "order.pdf",
    "invoice.pdf",
    "receipts.pdf",
    "statement.pdf",
    "scan.pdf",
}

SAMPLE_CSVS = {
    "po": (
        "sample_purchase_order.csv",
        "Item,Qty,Rate\n"
        "Network router,100,5000\n"
        "Ethernet switch,50,3000\n"
        "Wireless keyboard,6,1200\n"
        "HDMI cable 3m,8,400\n"
        "Desk lamp LED,4,750\n",
    ),
    "invoice": (
        "sample_invoice.csv",
        "Item,Qty,Rate\n"
        "Ethernet switch,50,3200\n"
        "Network router,105,5000\n"
        "Cordless keyboard,6,1200\n"
        "3m HDMI cord,8,400\n"
        "LED desk lamp,4,750\n",
    ),
    "invoice4col": (
        "sample_invoice_4col.csv",
        "Item,Quantity,Price,Amount\n"
        "USB-C docking station,10,4800,48000\n"
        "Cordless mouse,28,800,22400\n"
        "24in LED display,8,12000,96000\n"
        "Cat6 patch cord 2m,50,180,9000\n"
        "Bad arithmetic row,2,500,9999\n"
        "Surge protector strip,4,650,2600\n",
    ),
    "receipts": (
        "sample_receipts.csv",
        "Date,Merchant,Amount\n"
        "2026-10-01,Nova Books,880.00\n"
        "2026-10-03,Lake Cafe,350.00\n"
        "2026-10-04,Metro Mart,1200.00\n",
    ),
    "statement": (
        "sample_bank_debits.csv",
        "Date,Merchant,Amount\n"
        "2026-10-02,Nova Books,880.00\n"
        "2026-10-03,Lake Cafe,385.00\n"
        "2026-10-06,City Cabs,450.00\n",
    ),
}


def connect():
    db_path = Path(DB)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(db_path), timeout=15)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=5000")
    db.execute(
        """CREATE TABLE IF NOT EXISTS reviews (
        id INTEGER PRIMARY KEY, stamp TEXT DEFAULT CURRENT_TIMESTAMP,
        payload TEXT, report TEXT, status TEXT DEFAULT 'Open', note TEXT DEFAULT '')"""
    )
    return db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    with closing(connect()):
        pass
    yield


app = FastAPI(
    title="InvoiceLens",
    description=(
        "Local & deployable reconciliation API combining ML line-item matching "
        "(TF-IDF + logistic regression + Hungarian assignment) with exact integer paise math."
    ),
    version=APP_VERSION,
    lifespan=lifespan,
)

cors_origins = [
    origin.strip()
    for origin in os.getenv("LENS_CORS_ORIGINS", "").split(",")
    if origin.strip()
]
if cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type"],
    )


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path == "/":
        response.headers["Cache-Control"] = "no-cache"
    return response


class Row(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=180)
    price: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    qty: int = Field(ge=1, le=10000)
    date: str = Field(default="", max_length=10)
    source: str = Field(default="Manual", max_length=300)

    @property
    def amount(self):
        return int(self.price * 100) * self.qty


class Review(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    vendor: str = Field(min_length=1, max_length=90)
    reference: str = Field(min_length=1, max_length=80)
    bank: bool = False
    left: list[Row] = Field(min_length=1, max_length=100)
    right: list[Row] = Field(min_length=1, max_length=100)
    # Order index -> invoice index. -1 marks a deliberately unpaired order.
    overrides: dict[int, int] = Field(default_factory=dict)


def transactions(left, right):
    weights = np.zeros((len(left), len(right) + len(left)))
    for i, a in enumerate(left):
        for j, b in enumerate(right):
            gap = abs((date.fromisoformat(a.date) - date.fromisoformat(b.date)).days)
            if normalize(a.name) == normalize(b.name) and gap <= 3:
                weights[i, j] = 1 - gap * 0.04 - (a.price != b.price) * 0.2
    ii, jj = linear_sum_assignment(weights, maximize=True)
    return {int(i): (int(j), float(weights[i, j])) for i, j in zip(ii, jj) if weights[i, j]}


def reconcile(r, history):
    if r.bank:
        try:
            for x in r.left + r.right:
                date.fromisoformat(x.date)
                if x.qty != 1:
                    raise ValueError
        except ValueError:
            raise HTTPException(422, "Use YYYY-MM-DD and quantity 1 for every transaction.")
    fixed = r.overrides
    taken = [j for j in fixed.values() if j >= 0]
    if len(set(taken)) != len(taken) or any(
        not (0 <= i < len(r.left) and -1 <= j < len(r.right)) for i, j in fixed.items()
    ):
        raise HTTPException(
            422, "Each billed row can only be linked once. Check manual links."
        )
    li = [i for i in range(len(r.left)) if i not in fixed]
    ri = [j for j in range(len(r.right)) if j not in taken]
    links = {i: (j, None) for i, j in fixed.items() if j >= 0}
    if li and ri:
        if r.bank:
            auto = transactions([r.left[i] for i in li], [r.right[j] for j in ri])
        else:
            auto = match([r.left[i].name for i in li], [r.right[j].name for j in ri])
        links.update({li[i]: (ri[j], score) for i, (j, score) in auto.items()})
    prior = {}
    for old in history:
        if old.bank == r.bank and old.vendor.casefold() == r.vendor.casefold():
            prior[old.reference.casefold()] = old
    ref = r.reference.casefold()
    duplicate = ref in prior
    prior.pop(ref, None)
    lines = []

    def add(i, j, score=None):
        a = r.left[i] if i is not None else None
        b = r.right[j] if j is not None else None
        flags = []
        if not a:
            flags.append("No receipt" if r.bank else "Unordered")
        elif not b:
            flags.append("No debit" if r.bank else "Unbilled")
        else:
            if a.price != b.price:
                flags.append("Amount" if r.bank else "Unit price")
            if a.qty != b.qty:
                flags.append("Quantity")
            if score is not None and score < 0.75:
                flags.append("Check link")
        if b and not r.bank:
            rates = [
                x.price
                for old in prior.values()
                for x in old.right
                if normalize(x.name) == normalize(b.name)
            ]
            if len(rates) >= 3 and median(rates) > 0 and b.price > median(rates) * Decimal("1.25"):
                flags.append(f"Above historical median of ₹{median(rates)}")
        delta = (b.amount if b else 0) - (a.amount if a else 0)
        lines.append(dict(i=i, j=j, score=score, flags=flags, delta=delta))

    for i in range(len(r.left)):
        add(i, *links.get(i, (None, None)))
    used = {j for j, _ in links.values()}
    for j in range(len(r.right)):
        if j not in used:
            add(None, j)
    return dict(
        lines=lines,
        duplicate=duplicate,
        expected=sum(a.amount for a in r.left),
        billed=sum(b.amount for b in r.right),
        excess=sum(max(0, x["delta"]) for x in lines),
    )


@app.get("/")
def home():
    return FileResponse(ROOT / "index.html")


@app.get("/health")
def health():
    db_ok = True
    try:
        with closing(connect()) as db:
            db.execute("SELECT 1")
    except Exception:
        db_ok = False
    if not db_ok:
        raise HTTPException(503, "Database unavailable")
    return {
        "status": "ok",
        "version": APP_VERSION,
        "db": "ok",
        "ocr": bool(shutil.which("tesseract")),
    }


@app.get("/sample-csv/{kind}")
def sample_csv(kind: str):
    if kind not in SAMPLE_CSVS:
        raise HTTPException(404, "Unknown template")
    filename, content = SAMPLE_CSVS[kind]
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/samples/{filename}")
def sample_pdf(filename: str):
    if filename not in ALLOWED_SAMPLES:
        raise HTTPException(404, "Unknown sample file")
    path = ROOT / "samples" / filename
    if not path.is_file():
        raise HTTPException(404, "Sample file missing")
    return FileResponse(path, media_type="application/pdf", filename=filename)


@app.post("/extract")
def extract(file: UploadFile, bank: bool = False):
    data = file.file.read(6_000_001)
    if len(data) > 6_000_000:
        raise HTTPException(413, "File exceeds 6 MB.")
    try:
        return parse(data, file.filename or "", bank)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception:
        raise HTTPException(
            422, "Could not read this file. Check PDF, OCR installation or CSV format."
        )


@app.get("/demo")
def demo(bank: bool = False):
    def sample(name):
        return parse((ROOT / "samples" / name).read_bytes(), name, bank)["rows"]

    return dict(
        vendor="Office expenses" if bank else "Northline Networks",
        reference="OCT-26" if bank else "INV-208",
        bank=bank,
        left=sample("receipts.pdf" if bank else "order.pdf"),
        right=sample("statement.pdf" if bank else "invoice.pdf"),
        overrides={},
    )


@app.post("/compare")
def compare(r: Review, save: bool = False):
    with closing(connect()) as db, db:
        if save:
            db.execute("BEGIN IMMEDIATE")
        history = [
            Review.model_validate_json(x[0])
            for x in db.execute("SELECT payload FROM reviews ORDER BY id")
        ]
        report = reconcile(r, history)
        if save:
            report["id"] = db.execute(
                "INSERT INTO reviews(payload,report) VALUES (?,?)",
                (r.model_dump_json(), json.dumps(report)),
            ).lastrowid
        return report


@app.get("/history")
def history():
    with closing(connect()) as db:
        return [
            dict(
                id=i,
                stamp=t,
                data=json.loads(p),
                report=json.loads(r),
                status=s,
                note=n,
            )
            for i, t, p, r, s, n in db.execute("SELECT * FROM reviews ORDER BY id DESC")
        ]


class Decision(BaseModel):
    status: Literal["Open", "Reviewed", "Disputed"]
    note: str = Field(max_length=500)


@app.put("/history/{key}")
def update(key: int, d: Decision):
    with closing(connect()) as db, db:
        if not db.execute(
            "UPDATE reviews SET status=?,note=? WHERE id=?", (d.status, d.note, key)
        ).rowcount:
            raise HTTPException(404, "Unknown review")
    return d


@app.delete("/history/{key}")
def delete_review(key: int):
    with closing(connect()) as db, db:
        if not db.execute("DELETE FROM reviews WHERE id=?", (key,)).rowcount:
            raise HTTPException(404, "Unknown review")
    return {"deleted": key}
