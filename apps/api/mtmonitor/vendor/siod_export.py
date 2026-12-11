"""Read-only SIOD/OpenERP legacy NET-RPC exporter; Python standard library only."""
import argparse
import csv
from datetime import datetime, timedelta, timezone, time as daytime
import getpass
import io
import json
import os
from pathlib import Path
import pickle
import socket
import sys
import tempfile
import math
import zipfile
from xml.sax.saxutils import escape

ALLOWED_METHODS = {'search', 'read', 'fields_get', 'export_data', 'context_get'}
MAX_PACKET = 64 * 1024 * 1024
JAKARTA = timezone(timedelta(hours=7), 'Asia/Jakarta')


def shipment_date_domain(definitions, now=None, storage='utc'):
    candidates = [(name, detail) for name, detail in definitions.items()
                  if ' '.join(str(detail.get('string', '')).casefold().split()) == 'tanggal shipment'
                  and detail.get('type') in ('date', 'datetime')]
    if len(candidates) != 1:
        raise ValueError('Field Tanggal Shipment tidak ditemukan secara unik; ekspor dihentikan.')
    field, detail = candidates[0]
    today = (now or datetime.now(JAKARTA)).astimezone(JAKARTA).date()
    yesterday = today - timedelta(days=1)
    tomorrow = today + timedelta(days=1)
    if detail['type'] == 'date':
        lower, upper = yesterday.isoformat(), tomorrow.isoformat()
    else:
        target_zone = timezone.utc if storage == 'utc' else JAKARTA
        lower = datetime.combine(yesterday, daytime.min, JAKARTA).astimezone(target_zone).strftime('%Y-%m-%d %H:%M:%S')
        upper = datetime.combine(tomorrow, daytime.min, JAKARTA).astimezone(target_zone).strftime('%Y-%m-%d %H:%M:%S')
    return [(field, '>=', lower), (field, '<', upper)], yesterday, today


class DataOnlyUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        raise pickle.UnpicklingError('Respons berisi objek executable; ditolak.')

    def persistent_load(self, pid):
        raise pickle.UnpicklingError('Persistent reference ditolak.')


def receive_exact(connection, length):
    chunks = bytearray()
    while len(chunks) < length:
        block = connection.recv(length - len(chunks))
        if not block:
            raise ConnectionError('Koneksi terputus sebelum respons lengkap.')
        chunks.extend(block)
    return bytes(chunks)


def decode_response(connection):
    header = receive_exact(connection, 8)
    try:
        size = int(header)
    except ValueError:
        raise ValueError('Server tidak mengirim framing NET-RPC yang diharapkan.') from None
    if not 0 < size <= MAX_PACKET:
        raise ValueError('Ukuran respons tidak valid/terlalu besar.')
    flag = receive_exact(connection, 1)
    if flag not in (b'0', b'1'):
        raise ValueError('Flag NET-RPC tidak valid.')
    data = DataOnlyUnpickler(io.BytesIO(receive_exact(connection, size)), encoding='utf-8').load()
    if flag == b'1':
        # Do not display a remote traceback that might contain credentials.
        raise RuntimeError('Server menolak permintaan. Periksa hak akses/metode pada log server bersama admin.')
    if not isinstance(data, (list, tuple)) or len(data) != 2:
        raise ValueError('Envelope respons tidak sesuai protokol klien SIOD.')
    return data[0]


class Client:
    def __init__(self, host, port, database, username, password, timeout=120):
        self.host, self.port = host, port
        self.database, self.username, self.password = database, username, password
        self.timeout = timeout
        self.uid = None

    def request(self, args):
        # The installed tiny_socket.pyo sends pickle([message, traceback]) with
        # an eight-character decimal size followed by a one-character error flag.
        payload = pickle.dumps([tuple(args), None], protocol=2)
        with socket.create_connection((self.host, self.port), self.timeout) as connection:
            connection.settimeout(self.timeout)
            connection.sendall(('%8d' % len(payload)).encode('ascii') + b'0' + payload)
            return decode_response(connection)

    def login(self):
        uid = self.request(('common', 'login', self.database, self.username, self.password))
        if type(uid) is not int or uid <= 0:
            raise ValueError('Login gagal; periksa database, username, dan password.')
        self.uid = uid

    def call(self, model, method, *args):
        if method not in ALLOWED_METHODS:
            raise ValueError('Metode di luar daftar baca/ekspor ditolak.')
        return self.request(('object', 'execute', self.database, self.uid, self.password, model, method, *args))


def choose(records, description, render):
    if not records:
        raise ValueError(description + ' tidak ditemukan/tidak dapat diakses.')
    if len(records) == 1:
        return records[0]
    raise ValueError(description + ' ambigu. Proses dihentikan; perlu penentuan preset/filter yang unik.')


def discover(client, preset_name):
    context = client.call('res.users', 'context_get') or {}
    if not isinstance(context, dict):
        raise ValueError('Context pengguna tidak sesuai.')
    definition = client.call('ir.exports', 'fields_get', [], context)
    required = {'name', 'resource'}
    if not required.issubset(definition):
        raise ValueError('Struktur preset berbeda: name/resource tidak tersedia. Perlu penyesuaian.')
    ids = client.call('ir.exports', 'search', [('name', '=', preset_name)], 0, 100, False, context)
    records = client.call('ir.exports', 'read', ids, ['name', 'resource'], context) if ids else []
    preset = choose(records, 'Preset ekspor', lambda r: f"id={r['id']}, model={r['resource']}")
    model = preset['resource']
    if not isinstance(model, str) or not model:
        raise ValueError('Resource preset tidak valid.')
    line_definition = client.call('ir.exports.line', 'fields_get', [], context)
    if not {'name', 'export_id'}.issubset(line_definition):
        raise ValueError('Struktur kolom preset berbeda; perlu penyesuaian.')
    # Preserve ORM default ordering, as the SIOD preset reader does.
    line_ids = client.call('ir.exports.line', 'search', [('export_id', '=', preset['id'])], 0, 1000, False, context)
    line_records = client.call('ir.exports.line', 'read', line_ids, ['name'], context)
    by_id = {record['id']: record for record in line_records}
    fields = [by_id[i]['name'] for i in line_ids]
    if not fields:
        raise ValueError('Preset tidak memiliki kolom.')
    definitions = client.call(model, 'fields_get', [], context)
    status_candidates = []
    for name, detail in definitions.items():
        selection = detail.get('selection')
        if isinstance(selection, (list, tuple)):
            for value, label in selection:
                if str(label).strip().casefold() == 'proses pengiriman':
                    status_candidates.append({'field': name, 'value': value, 'label': detail.get('string', name)})
    status = choose(status_candidates, 'Status Proses Pengiriman', lambda r: f"{r['label']} ({r['field']}={r['value']})")
    titles = []
    cache = {model: definitions}
    for path in fields:
        current = model
        labels = []
        for part in path.split('/'):
            if current not in cache:
                cache[current] = client.call(current, 'fields_get', [], context)
            detail = cache[current].get(part)
            if not detail:
                raise ValueError(f'Kolom preset tidak dikenali: {path}')
            labels.append(detail.get('string', part))
            current = detail.get('relation')
        titles.append('/'.join(labels))
    return context, model, fields, titles, status


def save_csv(folder, headers, rows):
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / ('shipment_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.csv')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8-sig', newline='', dir=folder,
                                         prefix='.shipment-', suffix='.tmp', delete=False) as output:
            temporary = Path(output.name)
            writer = csv.writer(output)
            writer.writerow(headers)
            for row in rows:
                if not isinstance(row, (list, tuple)) or len(row) != len(headers):
                    raise ValueError('Jumlah kolom respons ekspor tidak sesuai preset.')
                writer.writerow(['' if value is None or value is False else str(value).replace('\n', ' ').replace('\t', ' ') for value in row])
        os.replace(temporary, target)
        return target
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def save_xlsx(folder, headers, rows):
    """Write genuine XLSX without third-party packages or Excel automation."""
    if len(headers) > 16384 or len(rows) > 1048575:
        raise ValueError('Data melampaui batas lembar Excel.')
    def column(index):
        result = ''
        while index:
            index, remainder = divmod(index - 1, 26)
            result = chr(65 + remainder) + result
        return result
    def cell(value, address):
        if value is None or value is False:
            return f'<c r="{address}"/>'
        if type(value) in (int, float) and math.isfinite(value):
            return f'<c r="{address}"><v>{value}</v></c>'
        value = str(value).replace('\n', ' ').replace('\t', ' ')
        if len(value) > 32767:
            raise ValueError('Teks sel melampaui batas Excel.')
        if any(ord(ch) < 32 and ch not in '\r\n\t' for ch in value):
            raise ValueError('Data mengandung karakter XML tidak valid.')
        # Inline strings preserve leading zeros and never execute formula-like text.
        return f'<c r="{address}" t="inlineStr"><is><t xml:space="preserve">{escape(value)}</t></is></c>'
    sheet = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
    for number, row in enumerate([headers, *rows], 1):
        if not isinstance(row, (tuple, list)) or len(row) != len(headers):
            raise ValueError('Jumlah kolom respons ekspor tidak sesuai preset.')
        sheet.append(f'<row r="{number}">' + ''.join(cell(v, f'{column(i)}{number}') for i, v in enumerate(row, 1)) + '</row>')
    sheet.append('</sheetData></worksheet>')
    ns = 'http://schemas.openxmlformats.org/'
    files = {
        '[Content_Types].xml': f'<Types xmlns="{ns}package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
        '_rels/.rels': f'<Relationships xmlns="{ns}package/2006/relationships"><Relationship Id="rId1" Type="{ns}officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        'xl/workbook.xml': f'<workbook xmlns="{ns}spreadsheetml/2006/main" xmlns:r="{ns}officeDocument/2006/relationships"><sheets><sheet name="Shipment" sheetId="1" r:id="rId1"/></sheets></workbook>',
        'xl/_rels/workbook.xml.rels': f'<Relationships xmlns="{ns}package/2006/relationships"><Relationship Id="rId1" Type="{ns}officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        'xl/worksheets/sheet1.xml': ''.join(sheet),
    }
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / ('shipment_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.xlsx')
    fd, temporary = tempfile.mkstemp(dir=folder, prefix='.shipment-', suffix='.tmp')
    os.close(fd)
    try:
        with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name, content in files.items():
                archive.writestr(name, content.encode('utf-8'))
        os.replace(temporary, target)
        return target
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main():
    parser = argparse.ArgumentParser(description='Ekspor shipment SIOD melalui NET-RPC, tanpa GUI.')
    parser.add_argument('--host', default='10.101.133.64')
    parser.add_argument('--port', type=int, default=6070)
    parser.add_argument('--database', default='tembilahan_baru')
    parser.add_argument('--user', default='pusat')
    parser.add_argument('--preset', default='RTH TBH PUSAT')
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parent / 'hasil')
    parser.add_argument('--max-records', type=int, default=10000)
    parser.add_argument('--open-excel', action='store_true')
    parser.add_argument('--datetime-storage', choices=['utc', 'jakarta'], default='utc',
                        help='Penyimpanan datetime server: utc (default OpenERP) atau jakarta jika server dikustomisasi.')
    parser.add_argument('--check-connect', action='store_true', help='Uji TCP saja, tidak login/mengambil data.')
    args = parser.parse_args()
    if args.check_connect:
        with socket.create_connection((args.host, args.port), timeout=10):
            print('Koneksi TCP berhasil. Protokol dan login belum diuji.')
        return
    if not 1 <= args.max_records <= 100000:
        raise ValueError('Batas record tidak valid.')
    password = os.environ.pop('SIOD_PASSWORD', '') or getpass.getpass('Password SIOD (tidak tampil): ')
    client = Client(args.host, args.port, args.database, args.user, password)
    try:
        print('Login ke layanan SIOD...')
        client.login()
        context, model, fields, titles, status = discover(client, args.preset)
        definitions = client.call(model, 'fields_get', [], context)
        date_domain, yesterday, today = shipment_date_domain(definitions, storage=args.datetime_storage)
        domain = [(status['field'], '=', status['value']), *date_domain]
        print('Model:', model)
        print('Filter:', status['field'], '=', status['value'])
        print('Tanggal Shipment (WIB):', yesterday, '00:00 sampai', today, '23:59:59')
        print('Filter tanggal server:', date_domain, '| Penyimpanan datetime:', args.datetime_storage)
        print('Kolom preset:', ', '.join(titles))
        ids = client.call(model, 'search', domain,
                          0, args.max_records + 1, False, context)
        if len(ids) > args.max_records:
            raise ValueError('Record melewati batas. Ekspor dibatalkan agar tidak terpotong diam-diam.')
        print('Shipment ditemukan:', len(ids))
        if not ids:
            raise ValueError('Hasil kosong. Periksa filter; tidak membuat file kosong.')
        export_context = dict(context, import_compat=False)
        result = client.call(model, 'export_data', ids, fields, export_context)
        if not isinstance(result, dict) or not isinstance(result.get('datas'), list):
            raise ValueError('Struktur respons export_data berbeda; perlu penyesuaian.')
        path = save_xlsx(args.output, titles, result['datas'])
        print('BERHASIL:', path)
        print('Baris XLSX:', len(result['datas']), '(dapat berbeda dari jumlah shipment karena kolom relasi).')
        print('Periksa kesamaan dengan ekspor manual sebelum dipakai untuk monitoring.')
        if args.open_excel:
            # Open only in Excel, never through an arbitrary CSV file association.
            import shutil
            excel = shutil.which('excel.exe')
            candidates = [Path(os.environ.get(key, 'C:\\Program Files')) / sub
                          for key in ('ProgramFiles', 'ProgramFiles(x86)')
                          for sub in ('Microsoft Office/root/Office16/EXCEL.EXE', 'Microsoft Office/Office16/EXCEL.EXE')]
            excel = excel or next((str(p) for p in candidates if p.is_file()), None)
            if excel:
                import subprocess
                subprocess.Popen([excel, str(path)])
            else:
                print('Excel tidak ditemukan pada lokasi standar. Buka XLSX secara manual.')
    finally:
        client.password = ''
        password = ''


if __name__ == '__main__':
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print('\nDibatalkan.')
        sys.exit(130)
    except Exception as error:
        # Avoid tracebacks/request representations containing the password.
        print('GAGAL:', type(error).__name__)
        if isinstance(error, (ValueError, ConnectionError, TimeoutError, pickle.UnpicklingError)):
            print(str(error))
        else:
            print('Periksa koneksi/hak akses/kompatibilitas layanan. Password tidak dicatat.')
        sys.exit(1)
