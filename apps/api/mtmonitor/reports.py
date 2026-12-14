import copy
import io
import zipfile
from datetime import datetime, timezone
from xml.etree import ElementTree as ET
from .config import ROOT
from .domain import dt, WIB

READINESS={'IDLE':'PARKING_DEPOT','SUDAH SAMPAI DEPOT':'PARKING_DEPOT','FILLING SHED':'LOADING','OTW SPBU':'ON_TRIP','BONGKAR SPBU':'ON_TRIP','OTW DEPOT':'RETURNING'}
def readiness(snapshot):
    template=ROOT/'templates/MT_Readiness.xlsx';ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    ET.register_namespace('',ns);tag=lambda x:'{'+ns+'}'+x
    with zipfile.ZipFile(template) as z: files={n:z.read(n) for n in z.namelist()}
    tree=ET.fromstring(files['xl/worksheets/sheet1.xml']);data=tree.find(tag('sheetData'));old=list(data);sample=copy.deepcopy(old[1]) if len(old)>1 else None
    for row in old[1:]: data.remove(row)
    now=datetime.now(timezone.utc)
    for i,r in enumerate(snapshot['rows'],2):
        row=ET.SubElement(data,tag('row'),{'r':str(i)})
        eta=None if r.get('maintenance') else r.get('depot_eta',r.get('position_eta'))
        values=[r['plate'],'UNAVAILABLE' if r.get('maintenance') else READINESS[r['actual']],(dt(eta) if eta else now).astimezone(WIB).strftime('%Y-%m-%d %H:%M:%S')]
        for j,value in enumerate(values):
            attrs={'r':chr(65+j)+str(i),'t':'inlineStr'}
            if sample is not None and len(sample)>j and sample[j].get('s'): attrs['s']=sample[j].get('s')
            cell=ET.SubElement(row,tag('c'),attrs);ET.SubElement(ET.SubElement(cell,tag('is')),tag('t')).text=value
    end=max(1,len(snapshot['rows'])+1)
    for name in ['dimension','autoFilter']:
        el=tree.find(tag(name))
        if el is not None: el.set('ref',f'A1:C{end}')
    for el in tree.iter(tag('dataValidation')): el.set('sqref',f'B2:B{max(2,end)}')
    files['xl/worksheets/sheet1.xml']=ET.tostring(tree,encoding='utf-8',xml_declaration=True)
    book=ET.fromstring(files['xl/workbook.xml'])
    for el in book.iter(tag('definedName')):
        if el.get('name')=='_xlnm._FilterDatabase' and el.get('localSheetId')=='0': el.text=f"'MT Readiness'!$A$1:$C${end}"
    files['xl/workbook.xml']=ET.tostring(book,encoding='utf-8',xml_declaration=True)
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        for n,b in files.items(): z.writestr(n,b)
    return out.getvalue()
