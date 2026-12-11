# Docker, API key, dan pgAdmin

Stack Docker terdiri dari web Nginx/React, FastAPI, worker, PostgreSQL 16/PostGIS, dan pgAdmin. Data database, konfigurasi API key, dan konfigurasi pgAdmin memakai volume persisten yang terpisah. Source dan database Windows lama tidak dihapus.

## Menjalankan

1. Nyalakan Docker Desktop dengan Linux containers.
2. Jalankan `python scripts/setup-docker.py` sekali untuk membuat `.env.docker` dengan password acak. File ini tidak masuk Git maupun image.
3. Jika versi Windows masih memakai port 3001, hentikan melalui `stop-local.cmd` terlebih dahulu.
4. Jalankan `start-docker.cmd`, atau:

```powershell
docker compose --env-file .env.docker up -d --build --wait --wait-timeout 240
```

Aplikasi: http://127.0.0.1:3001. pgAdmin: http://127.0.0.1:5052. PostgreSQL di host: `127.0.0.1:5435`. API diakses melalui `/api` dari web; tidak dipublikasikan langsung ke host. Port dapat diubah di `.env.docker`.

Migrasi database dijalankan service `migrate` sebelum API dan worker aktif. Frontend memakai hasil build, bukan development server Vite.

## Memasukkan API key

Buka **Status Sistem → Pengaturan API key**. Isi Elnusa, Petrofin, atau Google Routes, kemudian klik **Simpan API key**. Kolom kosong mempertahankan key sebelumnya. Status `Configured` berarti key tersimpan, bukan bukti autentikasi vendor berhasil. Klik **Sinkronisasi GPS** untuk menguji melalui job dan lihat hasilnya di riwayat.

Key baru berlaku pada proses berikutnya tanpa restart. Browser tidak dapat membaca key yang tersimpan; kolom dikosongkan setelah penyimpanan. Key berada di `/app/outputs/secrets/integrations.json` dalam volume `runtime_data`, terpisah dari database dan backup. Penyimpanan berupa file rahasia lokal (bukan enkripsi at rest); administrator host/Docker tetap dapat membacanya. Cadangkan secara sadar ke lokasi aman bila diperlukan.

Versi Windows memakai `outputs/secrets/integrations.json`. Nilai file mengungguli `.env`; `.env` tetap didukung untuk pengaturan manual. Jangan mengirim key melalui chat.

## Menggunakan pgAdmin

pgAdmin adalah alat administrasi; database aplikasi tetap PostgreSQL/PostGIS. Konfigurasi container mengikuti [dokumentasi pgAdmin](https://www.pgadmin.org/docs/pgadmin4/9.19/container_deployment.html).

1. Buka http://127.0.0.1:5052.
2. Login dengan `PGADMIN_EMAIL` dan `PGADMIN_PASSWORD` di `.env.docker`.
3. Server **MT Monitoring — PostgreSQL** sudah didaftarkan otomatis.
4. Saat diminta password database, gunakan `POSTGRES_PASSWORD` dari `.env.docker`.
5. Database: `mtmonitor`, user: `mtmonitor`, host dari pgAdmin: `db`, port: `5432`.

Jangan memakai `localhost:5435` dari dalam container pgAdmin: alamat tersebut hanya untuk aplikasi pada host Windows. Password awal pgAdmin dan PostgreSQL dipakai saat volume pertama kali dibuat; mengedit `.env.docker` saja tidak merotasi password database/akun yang sudah ada.

## Berhenti, log, dan backup

History koordinat GPS menggunakan retensi tiga tanggal kalender WIB: hari ini dan dua hari sebelumnya. Contoh, pada 18 November data mulai 16 November pukul 00.00 WIB dipertahankan. Worker memeriksa pembersihan setiap 60 detik saat berjalan melalui job `gps-retention`, tanpa membutuhkan browser. Riwayat dengan waktu GPS sebelum batas tersebut dihapus; data vendor lama tidak dimasukkan kembali ke history. Event clock in/out dan sampai depot, state tracking, shipment, serta master tetap disimpan. Referensi event ke observasi yang dihapus dikosongkan; waktu event dan sumber provider tetap utuh. Replay koordinat yang sudah melewati retensi tidak tersedia. Arsip backup yang telah dibuat tidak ikut diubah oleh pembersihan history.

```powershell
docker compose --env-file .env.docker ps
docker compose --env-file .env.docker logs --tail 100 api worker
docker compose --env-file .env.docker stop
```

`stop-docker.cmd` menghentikan layanan dan mempertahankan volume. Jangan memakai `down -v` karena menghapus volume data.

Buat backup melalui halaman Backup aplikasi. `pg_dump` versi 16 tersedia dalam image backend. Salin arsip ke host dengan:

```powershell
docker compose --env-file .env.docker cp worker:/app/outputs/backups ./outputs/docker-backups
```

## Data versi Windows

Volume Docker pertama kali adalah database baru. Untuk memindahkan data yang sudah dipakai, hentikan writer Windows dan ambil backup sebelum melakukan restore ke Docker. Jangan menjalankan worker Windows dan Docker terhadap database yang sama. File key Windows juga perlu dipindahkan secara sadar bila telah diisi. Database Windows pada port 5434 dipertahankan untuk rollback.
