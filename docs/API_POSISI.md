# API Posisi MT dan keamanannya

`GET /api/v1/monitoring/posisi` mengembalikan array JSON berisi `no_polisi`, `eta_depot`, dan `posisi_aktual`.

## Mode keamanan

Diatur di menu **PENGELOLAAN → Integration Setting**. Dua mode dapat dicentang, minimal satu harus aktif:

- **Trusted host** (default): menerima localhost, 127.0.0.1, LAN_HOST, system-agam.my.id, dan semua subdomainnya untuk API Posisi MT. Domain lain di ALLOWED_HOSTS tidak otomatis menjadi trusted host API ini.
- **API key**: request dari mana pun diterima bila membawa key valid pada header `X-API-Key` atau `Authorization: Bearer <key>`.

Bila keduanya aktif, salah satu yang terpenuhi sudah cukup. Perubahan berlaku langsung tanpa restart. Request ditolak dengan HTTP 401.

## API key

Tombol **Generate API** membuat key bernama (`mtm_...`). Key lengkap hanya tampil sekali; yang tersimpan hanya hash SHA-256 di file rahasia aplikasi (di luar database dan backup). Key dapat dihapus kapan saja dan langsung tidak berlaku. Maksimal 20 key.

API key hanya berlaku untuk API Posisi MT. Hostname domain tepercaya hanya membuka endpoint Posisi MT; halaman web dan endpoint pengelolaan tetap mengikuti aturan host dan login aplikasi.

Contoh dari komputer lain (lewat port web aplikasi):

```
curl -H "X-API-Key: <key>" http://<ip-server>:3001/api/v1/monitoring/posisi
```

Catatan: pemeriksaan trusted host membaca header `Host`, yang bisa dipalsukan klien. Untuk akses dari luar jaringan tepercaya, aktifkan hanya mode API key.
