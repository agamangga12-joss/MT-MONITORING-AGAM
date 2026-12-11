# Shipment otomatis dari SIOD

Aplikasi memakai protokol baca SIOD dari `export_shipments.py` pada paket `siod-cmd` milik pengguna. Modul referensi disalin ke `apps/api/mtmonitor/vendor/siod_export.py`; aplikasi tidak menjalankan CMD, membuka Excel, atau bergantung pada folder script lama saat berjalan.

Worker menjadwalkan job `siod-sync` setiap **600 detik / 10 menit**, termasuk saat browser ditutup. Penarikan berjalan di thread khusus agar GPS, tracking, dan ETA tetap berjalan. Satu penarikan berjalan pada satu waktu; job bertahan di database dan dapat dilanjutkan setelah restart. Batas default RPC 20 detik dan total penarikan 240 detik. Setelah gangguan, jadwal berikutnya mencoba kembali.

## Sumber dan filter

- Host `10.101.133.64`, port `6070`.
- Database `tembilahan_baru`, pengguna `pusat`.
- Preset `RTH TBH PUSAT`; kolom serta model dibaca dari metadata server.
- Status berlabel **Proses Pengiriman**.
- Rentang tanggal **kemarin 00.00 sampai sebelum besok 00.00 WIB**, mengikuti script sumber. Ini terpisah dari retensi GPS tiga tanggal kalender.
- Filter datetime server menggunakan UTC secara default, mengikuti script. `SIOD_DATETIME_STORAGE=jakarta` hanya dipakai bila penyimpanan server memang WIB. Tanggal teks hasil ekspor diperlakukan sebagai WIB, sama seperti impor manual yang sudah digunakan.

Pengguna harus tetap tersambung ke jaringan kantor/VPN. NET-RPC merupakan protokol legacy tanpa enkripsi transport; integrasi hanya menghubungi server SIOD yang dikonfigurasi. Operasi dibatasi ke `search`, `read`, `fields_get`, `context_get`, dan `export_data`; tidak ada perubahan data pada server SIOD. Respons pickle hanya boleh berisi data, bukan objek executable.

Ekspor SIOD nyata dapat memuat pecahan detik, misalnya `2026-11-23 10:12:17.064926`. Adapter memvalidasi tanggal lalu menormalisasinya menjadi `2026-11-23 10:12:17`, sesuai presisi detik model shipment. Jumlah nilai yang dinormalisasi dicatat pada metadata batch. Validasi file Excel manual tetap mempertahankan format tanggal yang sudah berlaku.

## Publikasi snapshot

Seluruh ekspor melewati validasi SIOD yang sama dengan Excel manual sebelum commit. File sementara dibuat dan dihapus dalam satu penarikan; file ekspor tidak terus ditumpuk. Worksheet SIOD tanpa metadata dimensi didukung dengan pemindaian sel yang dibatasi 20.000 baris dan 201 kolom.

Snapshot valid mengganti shipment aktif secara atomik. Batch lama, shipment arsip, event clock dan tracking tidak dihapus; kunci polisi + waktu shipment yang sama mempertahankan event. Setelah commit, tracking masuk antrean dan ETA mengikuti data terbaru. Penarikan gagal, hasil kosong, format berbeda, duplikat bisnis, atau data tidak valid tidak mengganti snapshot terakhir. Snapshot identik tidak membuat batch arsip baru setiap 10 menit. Retry setelah commit memakai idempotency key job yang sama.

## Operasi

Monitoring menggunakan tombol **Sinkronisasi SIOD** untuk penarikan tambahan tanpa menunggu jadwal. Status Sistem menampilkan jadwal, sumber, jumlah shipment, waktu sukses terakhir dan error. Riwayat job menunjukkan penyimpanan shipment terpisah dari proses tracking berikutnya. Impor Excel tetap tersedia di Status Sistem sebagai cadangan administratif.

Password SIOD diisi melalui **Status Sistem → Pengaturan API key & SIOD**. Untuk instalasi awal, password dari CMD pengguna dipindahkan sekali ke file rahasia di volume aplikasi, tanpa ditampilkan dan tanpa memasukkan CMD/password ke image. Password tidak menjadi bagian backup database. Nilai tidak dikirim kembali ke browser. Konfigurasi nonrahasia dan interval dapat diubah melalui `.env.docker` kemudian container direstart.

## Pengaturan akses dari aplikasi

Panel Pengaturan API dan Pengaturan SIOD terpisah. Pada Pengaturan SIOD, server (IP/hostname), port, username, dan password dapat disimpan langsung. Kolom password kosong mempertahankan nilai lama. Server tidak boleh memuat skema URL atau nomor port; port diisi pada kolom tersendiri (1?65535). Database dan preset tetap mengikuti konfigurasi yang sudah dipakai.

Pengaturan akses disimpan atomik pada volume rahasia aplikasi dan berlaku pada penarikan berikutnya tanpa restart Docker. Nilai form sedang diedit tidak ditimpa refresh otomatis. Password tidak dikirim kembali dalam respons API atau audit log. Penarikan yang sudah berjalan memakai snapshot pengaturan saat mulai; bila akses berubah sebelum publikasi, hasil lama ditolak agar tidak menimpa shipment dari koneksi baru. Gunakan Tarik SIOD sekarang setelah menyimpan untuk menjalankan penarikan dengan akses terbaru.
