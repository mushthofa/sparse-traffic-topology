# Paket konteks Gemini — konsultasi pasca DR-02

Salin dokumen ini untuk setiap konsultasi. Isinya mandiri karena Gemini tidak memiliki akses ke repo. Bagian “status awal” dapat langsung digunakan saat meminta review algoritmis pilot.

## Konteks ilmiah tetap

PI memimpin riset Bandung tentang sensitivitas persistent H1 pada graf interaksi ruas. RQ1 menilai kapan skor memberi peringkat berbeda dari redundansi siklus dan perkolasi. RQ3 menilai manfaat tambahannya untuk memprediksi dampak penutupan fisik pada banyak OD. RQ2 mendeskripsikan variasi antarperiode pada intensitas sebanding. Literatur pendahuluan DR-01/02 selesai. Fokus konsultasi selanjutnya ditentukan oleh keputusan spesifik.

Ruas berarah (u,v,key) menjadi simpul graf interaksi. Aktivasi awal adalah log rasio waktu terhadap baseline OSM. Pisahkan biaya OD tambahan dan kehilangan akses. Bidang utama adalah graf fisik Bandung; graf sensor METR-LA dipakai untuk persoalan observasi. Contoh analitis menggunakan graf sederhana tak berarah bebas segitiga, line graph, stress tetap, dan interval bersama [a,b]. Dalam kasus ini ΔTP1 = max(0,min(b,s_e,r_e)−a), dengan r_e skor widest path alternatif, serta W1 = ΔTP1/2 untuk batang terpotong dan biaya L∞.

## Status awal dan pertanyaan pilot

E00 mencatat 1.661/2.100 observasi lolos QC moderat, 21 keadaan mingguan, 53 dari 100 ruas tanpa variasi temporal pada audit. E01 selesai. Usulan berikutnya adalah audit dukungan observasi untuk H1. Contoh pertanyaan terarah: pada persegi dengan stress 0,9/0,8/0,7/0,4 dan jendela [0,1], verifikasi identitas di atas, lalu berikan satu contoh kecil dengan segitiga atau gerakan belok terbatas yang menunjukkan persis bagian pembuktian yang perlu diubah. Jelaskan apakah contoh mengubah peringkat atau hanya nilai numerik.

## Isi setiap kali ada pembaruan

- Tanggal, SHA acuan, milestone, pembuat paket, dan keputusan PI terbaru.
- Perubahan sejak konsultasi terakhir dan alasan meminta konsultasi sekarang.
- Pertanyaan tunggal beserta definisi, satuan, konvensi arah, batas filtrasi, penanganan ties dan asumsi yang relevan.
- Bukti yang dilampirkan secara langsung, misalnya cuplikan tabel, graf kecil dengan bobot, pseudocode, atau kutipan pendek beserta DOI. Tulis makna setiap kolom.
- Keluaran yang diminta, misalnya derivasi dengan counterexample, pemeriksaan kompleksitas, atau perbandingan dua definisi dari sumber primer.
- Keterbatasan bukti dan keputusan yang akan berubah berdasarkan jawaban.

Minta Gemini mengembalikan temuan utama, langkah yang dapat diperiksa, sumber primer dengan nomor definisi/halaman bila tersedia, asumsi, dan bagian yang masih terbuka. Setelah jawaban diterima, catat temuan terverifikasi, koreksi atau penolakan beserta alasannya, reviewer dan keputusan PI di GitHub.
