import hashlib
import io
import math
import re
from datetime import datetime
import openpyxl
import xlrd
from openpyxl.utils.datetime import from_excel
from .domain import plate, destinations, iso, dt

HEADERS=['No. Polisi','Gate Out (State 80)','Waktu Kembali','Total volume[kL]','Prediksi jarak[km]','SPBU','Supir aktual','Kernet aktual','Tanggal Shipment']
FIELDS=['plate','gate_out','returned_at','volume','distance','destinations','driver','assistant','shipment_at']
def norm(v): return re.sub('[^a-z0-9]','',str(v).lower())

class ImportErrorDetail(ValueError):
    def __init__(self, errors):
        self.errors=errors
        super().__init__('Validasi SIOD gagal; snapshot lama tetap utuh.')

def parse_excel(content,filename):
    errors=[]
    if len(content)>10_000_000: raise ImportErrorDetail([{'message':'Ukuran maksimum 10.000.000 byte'}])
    ext=filename.lower().rsplit('.',1)[-1]
    if ext not in ('xlsx','xls'): raise ImportErrorDetail([{'message':'Gunakan file .xlsx atau .xls'}])
    try:
        if ext=='xlsx':
            book=openpyxl.load_workbook(io.BytesIO(content),data_only=False,read_only=True)
            sheet=book.worksheets[0]
            if (sheet.max_column and sheet.max_column>201) or (sheet.max_row and sheet.max_row>20001): raise ValueError('Maksimum 20.000 baris data dan 201 kolom')
            # SIOD's native OOXML export omits worksheet dimension metadata.
            # Scan actual cells with limits instead of relying on optional dimensions.
            sheet.reset_dimensions();cells=[]
            for i,row in enumerate(sheet.iter_rows(),1):
                if i>20001 or len(row)>201: raise ValueError('Maksimum 20.000 baris data dan 201 kolom')
                cells.append(row)
            rows=[[c.value for c in r] for r in cells]
            formulas={(i,j) for i,row in enumerate(cells) for j,c in enumerate(row) if c.data_type=='f'}
            convert=lambda v: from_excel(v,book.epoch)
        else:
            # xlrd does not expose formula cells. Scan BIFF FORMULA records before parsing.
            import struct
            from xlrd.compdoc import CompDoc
            cd=CompDoc(content)
            stream=cd.get_named_stream('Workbook') or cd.get_named_stream('Book')
            if not stream: raise ValueError('Workbook XLS tidak tersedia')
            offset=0;formulas=set();sheet_index=-1
            while offset+4<=len(stream):
                op,size=struct.unpack_from('<HH',stream,offset);payload=stream[offset+4:offset+4+size];offset+=size+4
                if op==0x0809 and len(payload)>=4 and struct.unpack_from('<H',payload,2)[0]==0x0010: sheet_index+=1
                if sheet_index==0 and op==0x0006 and len(payload)>=4: formulas.add(struct.unpack_from('<HH',payload))
            book=xlrd.open_workbook(file_contents=content);sheet=book.sheet_by_index(0)
            if sheet.ncols>201 or sheet.nrows>20001: raise ValueError('Maksimum 20.000 baris data dan 201 kolom')
            rows=[sheet.row_values(i) for i in range(sheet.nrows)]
            convert=lambda v: xlrd.xldate_as_datetime(v,book.datemode)
        if len(rows)<2: raise ValueError('Worksheet pertama kosong')
        header=[norm(v) for v in rows[0]]; ix=[]
        for name in HEADERS:
            hits=[i for i,v in enumerate(header) if v==norm(name)]
            if len(hits)!=1: errors.append({'row':1,'column':name,'message':'Header wajib hilang atau berulang'})
            ix.append(hits[0] if hits else -1)
        if errors: raise ImportErrorDetail(errors)
        result=[];seen=set()
        for i,row in enumerate(rows[1:],2):
            if all(v is None or str(v).strip()=='' for v in row): continue
            values={}
            for j,col in enumerate(ix):
                v=row[col] if col<len(row) else None
                try:
                    if (i-1,col) in formulas: raise ValueError('Formula tidak diperbolehkan')
                    empty=v is None or str(v).strip()==''
                    if j in (1,2,8):
                        if empty:
                            if j==8: raise ValueError('Tanggal Shipment wajib')
                            v=None
                        else:
                            if isinstance(v,bool): raise ValueError('Tanggal tidak valid')
                            if isinstance(v,(int,float)): v=convert(v)
                            if isinstance(v,str):
                                if not re.fullmatch(r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}(:\d{2})?',v.strip()): raise ValueError('Format YYYY-MM-DD HH:mm[:ss]')
                                v=datetime.fromisoformat(v.strip())
                            if not isinstance(v,datetime): raise ValueError('Tanggal tidak valid')
                            v=iso(v.replace(microsecond=0))
                    elif j in (3,4):
                        if empty and j==3: v=None
                        else:
                            if empty or isinstance(v,bool): raise ValueError('Angka nonnegatif wajib')
                            v=float(v)
                            if not math.isfinite(v) or v<0: raise ValueError('Angka harus finite dan ≥0')
                    elif j==0:
                        v=plate(v or '')
                        if not v: raise ValueError('Nomor polisi wajib')
                    elif j==5:
                        v=destinations(v or '')
                        if not v: raise ValueError('Tujuan wajib')
                    else: v='' if empty else str(v)
                    values[FIELDS[j]]=v
                except (ValueError,TypeError,OverflowError) as e: errors.append({'row':i,'column':HEADERS[j],'message':str(e)})
            if len(values)!=9: continue
            if values['gate_out'] and dt(values['gate_out'])<dt(values['shipment_at']): errors.append({'row':i,'column':HEADERS[1],'message':'Gate Out sebelum Tanggal Shipment'})
            if values['returned_at'] and dt(values['returned_at'])<dt(values['gate_out'] or values['shipment_at']): errors.append({'row':i,'column':HEADERS[2],'message':'Waktu Kembali terlalu awal'})
            key=values['plate']+'|'+values['shipment_at']
            if key in seen: errors.append({'row':i,'column':'No. Polisi / Tanggal Shipment','message':'Duplikat shipment; gabungkan tujuan dalam satu sel'})
            seen.add(key);values['id']=hashlib.sha256(key.encode()).hexdigest()[:32];values['source_row']=i;result.append(values)
        if errors: raise ImportErrorDetail(errors)
        if not result: raise ValueError('Tidak ada baris shipment')
        return result
    except ImportErrorDetail: raise
    except Exception as e: raise ImportErrorDetail([{'message':str(e) if isinstance(e,ValueError) else 'File Excel rusak atau tidak dapat dibaca'}]) from e
