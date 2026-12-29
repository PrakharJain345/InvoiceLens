"""Local PDF and CSV ingestion. Retain original lines for inspection."""
import csv
import re
import subprocess
import shutil
import pymupdf
from decimal import Decimal


def pdf_lines(data):
    with pymupdf.open(stream=data, filetype='pdf') as pdf:
        if pdf.needs_pass or not 1 <= len(pdf) <= 10:
            raise ValueError("Use an unlocked PDF of 1–10 pages.")
        for n, page in enumerate(pdf, 1):
            words = page.get_text("words")
            if len(words) < 5:
                if not shutil.which("tesseract"):
                    raise ValueError("Install Tesseract on PATH for scanned pages or paste rows.")
                scale = min(3, 2600 / max(page.rect.width, page.rect.height))
                pix = page.get_pixmap(matrix=pymupdf.Matrix(scale,scale), colorspace=pymupdf.csGRAY)
                output = subprocess.run(["tesseract","stdin","stdout","--psm","6"],
                    input=pix.tobytes("png"), capture_output=True, check=True, timeout=25)
                for line in output.stdout.decode().splitlines():
                    yield f'p{n} OCR',line
                continue
            # Reassemble cells that the PDF stores as separate blocks.
            line = []
            for x,y,_,bottom,word,*_ in sorted(words,key=lambda w:(w[1]+w[3],w[0])):
                mid = (y+bottom)/2
                if line and mid-baseline>4:
                    yield f'p{n}'," ".join(v for _,v in sorted(line))
                    line = []
                if not line:
                    baseline = mid
                line.append((x,word))
            if line:
                yield f'p{n}'," ".join(v for _,v in sorted(line))


def parse(data, filename, bank=False):
    if not data:
        raise ValueError("Uploaded file is empty.")
    if filename.lower().endswith('.pdf'):
        lines = pdf_lines(data)
    elif filename.lower().endswith('.csv'):
        try:
            text = data.decode('utf-8-sig')
        except UnicodeDecodeError:
            raise ValueError("CSV must be UTF-8 encoded.")
        lines = ((f'row {i}', ' '.join(row)) for i,row in
                 enumerate(csv.reader(text.splitlines()),1))
    else:
        raise ValueError("Choose PDF or UTF-8 CSV.")
    rows, skipped = [], []
    has_total = False
    for source,raw in lines:
        line = re.sub(r'₹|(?:\bINR\b|\bRs\.?)\s*|(?<=\d),(?=\d{3}\b)', '', raw)
        line = re.sub(r'(?<=\d),(?=\d)', '', line).replace('|',' ')
        if not bank and re.search(r'\b(qty|quantity)\b.*\b(rate|price)\b',line,re.I):
            has_total = bool(re.search(r'\b(amount|total)\b',line,re.I))
            skipped.append(source+' · '+raw[:240])
            continue
        if has_total:
            extra = re.fullmatch(r'\s*(.+?)\s+(\d+)\s+(\d+(?:\.\d{1,2})?)\s+(\d+(?:\.\d{1,2})?)\s*',line)
            if not extra or Decimal(extra[2])*Decimal(extra[3])!=Decimal(extra[4]):
                skipped.append(source+' · '+raw[:240])
                continue
            line = ' '.join(extra.groups()[:3])
        if bank:
            m = re.fullmatch(r'\s*(\d{4}-\d\d-\d\d)\s+(.+?)\s+(\d+(?:\.\d{1,2})?)\s*',line)
        else:
            m = re.fullmatch(r'\s*(.+?)\s+(\d+)\s+(\d+(?:\.\d{1,2})?)\s*',line)
        if not m:
            if raw.strip():
                skipped.append(source+' · '+raw[:240])
            continue
        a,b,c = m.groups()
        rows.append(dict(name=b if bank else a,qty=1 if bank else int(b),
                         price=str(Decimal(c)),date=a if bank else '',source=source+' · '+raw[:240]))
    if len(rows)>100:
        raise ValueError("Limit each document to 100 rows.")
    return dict(rows=rows,skipped=skipped)
