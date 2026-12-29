"""Produce fictional fixtures including one image-only PDF."""
import pymupdf as pdf
from pathlib import Path

root = Path(__file__).parent
order = [('Network router',100,5000),('Ethernet switch',50,3000),
         ('Wireless keyboard',6,1200),('HDMI cable 3m',8,400),('Desk lamp LED',4,750)]
bill = [('Ethernet switch',50,3200),('Network router',105,5000),
        ('Cordless keyboard',6,1200),('3m HDMI cord',8,400),('LED desk lamp',4,750)]
receipt = [('2026-10-01','Nova Books',880),('2026-10-03','Lake Cafe',350),('2026-10-04','Metro Mart',1200)]
bank = [('2026-10-02','Nova Books',880),('2026-10-03','Lake Cafe',385),('2026-10-06','City Cabs',450)]
for name,title,rows in [('order','Purchase order  /  PO-042',order),('invoice','Invoice  /  INV-208',bill),
                        ('receipts','Receipt register',receipt),('statement','Bank statement  /  Debits',bank)]:
    doc=pdf.open()
    p=doc.new_page()
    p.draw_rect((0,0,595,120),fill=(.05,.2,.21))
    p.insert_text((44,49),'NORTHLINE    /    DEMO DOCUMENTS',fontsize=10,color=(.52,.95,.77))
    p.insert_text((44,89),title,fontsize=22,color=(1,1,1))
    headers = ('Item','Qty','Rate INR') if name in ('order','invoice') else ('Date','Merchant','Amount INR')
    for i,row in enumerate([headers]+rows):
        y=182+40*i
        for x,s in zip([45,335,440] if headers[0]=='Item' else [45,190,440],row):
            p.insert_text((x,y),str(s),fontsize=12,fontname='hebo' if not i else 'helv')
        p.draw_line((45,y+12),(550,y+12),color=(.8,.85,.86))
    doc.save(root/(name+'.pdf'))
    if name=='invoice':
        scan=pdf.open()
        scan.new_page().insert_image(p.rect,stream=p.get_pixmap(matrix=pdf.Matrix(2,2)).tobytes())
        scan.save(root/'scan.pdf',deflate=True)
