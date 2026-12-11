# Automatic MT & RTH Monitoring

Aplikasi monitoring lokal dari referensi Apps Script MT-Tracking: React/TypeScript, FastAPI, worker, PostgreSQL/PostGIS. Mendukung master MT/SPBU, impor SIOD atomik, tracking/replay, perhitungan RTH, routing, dan laporan MT Readiness.

## Docker

Jalankan Docker Desktop, lalu klik `start-docker.cmd`. Konfigurasi awal membuat password lokal di `.env.docker`. Panduan lengkap: [Docker dan pgAdmin](docs/DOCKER.md).

- Web di komputer ini: http://127.0.0.1:3001
- Web dari perangkat satu jaringan: buka `http://<IPv4-komputer-host>:3001`. Setel `LAN_HOST` ke IPv4 tersebut di `.env.docker` (Docker) atau `.env` (lokal), lalu jalankan ulang aplikasi jika IP berubah. Jalankan `ipconfig` di komputer host untuk melihat alamat IPv4 Wi-Fi atau Ethernet yang aktif.
- pgAdmin: http://127.0.0.1:5052
- API key: **Status Sistem → Pengaturan API key**
- Shipment ditarik otomatis dari SIOD setiap 10 menit. Lihat [integrasi SIOD](docs/SIOD.md).
- Hentikan dengan `stop-docker.cmd`; data volume dipertahankan.

## Pengembangan Windows

`start-local.cmd` dan `stop-local.cmd` menjalankan versi tanpa Docker. Konfigurasi `.env` terpisah dari `.env.docker`. Keduanya memakai port web 3001 secara default sehingga hanya satu mode dijalankan pada port tersebut.

```powershell
.venv\Scripts\python -m pytest apps/api/tests -q --basetemp outputs/pytest-local
node apps/web/build.mjs
```

Integrasi vendor/routing nyata memerlukan API key. Data operasional serta UAT produksi belum disertakan.
