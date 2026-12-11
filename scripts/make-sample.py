"""Create synthetic SIOD examples only. Does not write the operational database."""
from pathlib import Path
import sys
from datetime import datetime
import openpyxl
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'apps/api'))
from mtmonitor.importer import HEADERS
b=openpyxl.Workbook();s=b.active;s.title='SIOD'
s.append(HEADERS)
s.append(['BM1234AB',datetime(2026,11,18,8),None,32,240,'0123;0456','Pengemudi contoh','Kernet contoh',datetime(2026,11,18,7)])
s.append(['BM5678CD',None,None,16,120,'0123','Pengemudi contoh 2','',datetime(2026,11,18,9)])
for c in [2,3,9]:
    for row in range(2,4): s.cell(row,c).number_format='yyyy-mm-dd hh:mm:ss'
for col in s.columns: s.column_dimensions[col[0].column_letter].width=25
target=ROOT/'templates/SIOD_Contoh.xlsx';b.save(target);print(target)
