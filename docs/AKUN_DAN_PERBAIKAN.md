# Akun, peran, dan Daftar MT Rusak

## Login dan peran
Semua halaman dan endpoint `/api/v1/*` memerlukan login, kecuali `/health`, `/ready`, `/auth/login`, dan
`GET /monitoring/posisi` (tetap memakai aturan trusted host / API key, lihat `API_POSISI.md`).

| Peran | Akses |
|---|---|
| Admin | Semua menu, termasuk **Kelola Akun**; boleh menambah MT rusak dan menekan SELESAI PERBAIKAN |
| Dispatcher, RTSO | Semua menu operasional; Daftar MT Rusak hanya dilihat |
| Mekanik | Sama seperti di atas, plus boleh menambah MT rusak dan menekan SELESAI PERBAIKAN |

### Akses halaman per peran
Admin mengatur halaman apa saja yang boleh dibuka tiap peran di **Kelola Akun > Akses Halaman per Peran**
(matriks centang; Admin selalu penuh, Kelola Akun hanya untuk Admin). Bawaan: semua halaman kecuali Kelola Akun.
Menu yang tidak diizinkan disembunyikan, dan endpoint khusus halaman Integration Setting, Backup & Restore
serta ubah radius (Status Sistem) ditolak 403 di server. Perubahan berlaku saat pengguna memuat ulang halaman.
API: `GET/PATCH /api/v1/role-access` (admin).

Akun awal dibuat otomatis saat migrasi (`alembic upgrade head`) bila belum ada akun: `admin` / `admin123`.
Password disimpan sebagai hash PBKDF2; sesi memakai cookie HttpOnly, berlaku 12 jam sejak aktivitas terakhir.
Lima kali salah password membuat username tersebut dikunci 5 menit. Mengubah peran, menonaktifkan, mengganti
password, atau menghapus akun langsung mengakhiri sesinya. Akun admin aktif terakhir dan akun sendiri tidak bisa
dihapus atau diturunkan.

## Daftar MT Rusak
- Form: No. Polisi (dipilih dari Master MT aktif), Deskripsi Kerusakan, Est. Kembali Operasi (WIB).
- Satu MT hanya boleh punya satu perbaikan aktif.
- Tombol **SELESAI PERBAIKAN** memindahkan data ke tab Riwayat Perbaikan (tercatat waktu dan siapa yang menyelesaikan).
- Jika Est. Kembali Operasi sudah lewat dan belum selesai, baris diberi tanda **Terlambat** (MT tetap Maintenance).

## Dampak ke Monitoring, API, dan Laporan
MT yang ada di Daftar MT Rusak:
- Monitoring: status `Maintenance` (shipment aktif tidak dihapus).
- `GET /api/v1/monitoring/posisi`: `posisi_aktual` = `Unavailable`.
- Laporan MT Readiness (xlsx): status `UNAVAILABLE`.
Setelah SELESAI PERBAIKAN, ketiganya kembali mengikuti data normal.
