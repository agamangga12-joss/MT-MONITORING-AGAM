# Validasi perubahan Docker dan API key — 18 November 2026

Hasil yang diperiksa:

- Build React/TypeScript di Windows: lulus.
- Build frontend production dalam image Linux: lulus.
- Backend test suite: 25 lulus di Windows dan 25 lulus di Linux container terisolasi.
- Test API key: write-only response, penyimpanan, mempertahankan key yang tidak diedit, validasi input tanpa memantulkan rahasia, Origin ditolak, invalidasi cache error routing, dan pembacaan key baru tanpa restart.
- `docker compose config --quiet`: lulus.
- Migrasi otomatis ke PostgreSQL Docker: selesai.
- PostgreSQL container: database `mtmonitor`, PostGIS 3.5 terdeteksi.
- Web/API/worker/database: healthcheck lulus.
- HTTP `/`, `/api/v1/health`, `/api/v1/ready`, `/api/v1/system/status`, `/api/v1/monitoring`: 200.
- pgAdmin `/misc/ping`: 200 setelah inisialisasi; server database diimpor otomatis dari `docker/pgadmin-servers.json`.
- Backup database melalui backend container: berhasil dibuat.
- Database Windows sebelum perpindahan: vehicles, spbus, shipments, gps_observations, tracking_events seluruhnya nol; tidak ada file API key lokal yang perlu dipindahkan. Database Windows dipertahankan.

Runtime aktif: web 3001, pgAdmin 5051, database host 5435; API hanya di jaringan Docker. Database PostgreSQL Windows di port 5434 tetap terpisah.

Belum diuji menggunakan key vendor/Google nyata karena key belum disediakan. Status `Configured` hanya menyatakan key tersimpan. UAT operasional serta penerimaan penuh PRD tetap memerlukan data nyata. Lima temuan audit npm sebelumnya berada pada dependency build; frontend runtime sekarang hanya hasil bundle melalui Nginx. Warning deprecation TestClient/httpx masih ada, tanpa kegagalan test.
