# ETA Depot dan sisa jarak rute

ETA Depot adalah perkiraan waktu MT kembali ke depot. Rumus perjalanan, kecepatan, waktu bongkar, dan perhitungan baseline RTH tetap mengikuti aturan sebelumnya.

Setiap hasil kalkulasi yang berhasil menyimpan satu pasangan ETA Depot dan sisa jarak rute, beserta waktu perhitungan, tahap perjalanan, dan input yang dipakai. Sisa jarak menjumlahkan ruas jalan yang masih diperlukan: GPS ke SPBU pantau lalu ke depot untuk OTW SPBU; SPBU ke depot untuk bongkar; GPS ke depot untuk OTW DEPOT. Jarak SIOD ditampilkan di kolom terpisah.

Jika GPS bergerak, tahap perjalanan berubah, atau konfigurasi ruas larangan berubah, hasil terakhir dalam shipment yang sama tetap tampil dengan penanda **Sedang diperbarui (hasil terakhir)**. Waktu perhitungan lama tetap terlihat. Koordinat yang tidak berubah memakai jarak tersimpan; pergantian timestamp GPS saja tidak memicu permintaan Google Routes. ETA dapat diperbarui secara lokal dari jarak per ruas yang tersimpan dan waktu sekarang.

Jika kalkulasi terbaru gagal atau GPS tidak fresh, ETA dan jarak terakhir tetap dipertahankan; alasan percobaan terbaru ditampilkan lewat penanda **Pembaruan belum berhasil (hasil terakhir)**. Keduanya diganti bersama setelah seluruh ruas yang diperlukan berhasil dihitung. Jika belum pernah ada hasil sukses, nilai tetap kosong dengan alasan dan status menunggu.

Hasil tidak diwariskan ke shipment lain. IDLE dan FILLING SHED tidak menampilkan ETA perjalanan. Saat MT sudah sampai depot, ETA memakai waktu kalkulasi sekarang dan sisa jarak nol, mengikuti aturan yang sudah berlaku.

Label antarmuka adalah **ETA Depot**. API menyediakan `depot_eta`, `remaining_distance_km`, `eta_state`, `eta_calculated_at`, dan `eta_last_attempt_at`. Alias `position_eta` dipertahankan untuk kompatibilitas pemakai API lama. Format template ekspor MT Readiness tetap dipertahankan; nilai ETA laporan mengikuti ETA Depot yang sedang ditampilkan, termasuk hasil terakhir.

## Kalkulasi paralel

Worker memproses hingga empat MT bersamaan secara default (`ETA_CONCURRENCY`, 1?16). Setiap tugas memakai koneksi/transaksi sendiri; jarak dan ETA satu MT disimpan atomik segera saat selesai. Kalkulasi ETA berjalan di latar belakang sehingga job GPS, tracking, dan retensi tetap dapat diproses. Hasil sukses disimpan per shipment di tabel `depot_etas`; migrasi mempertahankan hasil terakhir yang sebelumnya berada di snapshot KV.

Permintaan rute dengan pasangan titik dan revision larangan yang sama disatukan, termasuk ruas SPBU ke depot yang dipakai beberapa MT. Cache sukses dipakai kembali selama input rute tetap sama; TTL tidak memaksa panggilan ulang untuk koordinat yang tetap. Perubahan tahap perjalanan/tujuan/larangan dapat mengubah ruas yang diperlukan meskipun GPS tetap.

Sebelum menyimpan hasil, worker memeriksa ulang shipment, posisi, tahap perjalanan, dan revision larangan. Hasil permintaan yang sudah tertinggal oleh input baru tidak menimpa hasil terakhir. Permintaan yang masuk saat job masih berjalan diambil oleh koordinator tanpa menunggu semua MT selesai. Pekerjaan yang masih mengantre untuk MT yang sama diganti dengan input terbaru. Batas konkurensi tetap berlaku; permintaan identik tidak ditumpuk.
