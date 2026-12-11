# cpt — CP Tracker

CLI untuk melacak progres *competitive programming* dan merekomendasikan soal berikutnya berdasarkan
soal yang sudah kamu selesaikan. Semua data berupa file teks lokal; tanpa database dan tanpa akun.

- **Sync** dari satu atau beberapa akun Codeforces (AC di akun mana pun dihitung).
- **Level & statistik** per tag dari soal AC terbaru.
- **Rekomendasi harian** dengan link soal: pemanasan, target, tantangan — dengan fokus tag bebas (`--focus dp,greedy`)
  atau permintaan bebas lewat AI (`--ask "pengen sliding window campur graph"`).

Platform: **Codeforces** (lengkap) dan **LeetCode** (lihat bagian LeetCode). TLX belum didukung.

## Instalasi

Butuh Python 3.11+.

```bash
git clone <url-repo-ini> cpt && cd cpt
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e .
```

## Mulai cepat

Siapkan folder kerjamu (tempat solusi disimpan), lalu:

```bash
cpt init ~/cp            # membuat cpt.toml, AGENTS.md, CLAUDE.md, cf/, tlx/, templates/, .cptrack/
cd ~/cp
# isi akunmu di cpt.toml:  [accounts]  cf = ["handle_kamu"]
cpt sync                 # ambil submission dari Codeforces, pindai folder cf/
cpt stats                # level, tag terlemah, AC rate per tag
cpt daily                # 3 soal hari ini
```

`cpt` mencari `cpt.toml` ke atas dari folder tempatmu berada, atau memakai variabel lingkungan `CPT_HOME`.

## Perintah

| Perintah | Fungsi |
|---|---|
| `cpt init [folder]` | Membuat kerangka folder kerja. Tidak pernah menimpa file yang sudah ada. |
| `cpt sync` | Mengambil data Codeforces dan LeetCode, memindai `cf/` dan `leetcode/`, lalu memproses file di `today/`. Menulis `solved.jsonl` (+ cadangan `.bak`), `attempts.jsonl`, `stats.json`, `stats_lc.json` di `.cptrack/`. Bila satu akun Codeforces gagal, seluruh sync dibatalkan; bila LeetCode gagal, hanya diberi peringatan. |
| `cpt stats [--platform lc]` | Menampilkan hasil sync terakhir. |
| `cpt daily [--platform lc]` | Memilih 3 soal yang belum kamu kerjakan, mencetak link, dan membuat file kerja di `today/`. |
| `cpt daily --focus dp,greedy [--match all]` | Membatasi ke soal ber-tag tersebut (salah satu / semua). Tag salah ketik diberi saran. |
| `cpt daily --ask "kalimat bebas"` | AI memilih dari daftar kandidat; lihat bagian AI. Sync otomatis dijalankan dulu. |
| `cpt daily --more` | Soal baru ditambahkan (3 lagi) tanpa mengulang yang sudah tampil hari ini. Sync otomatis dulu. |
| `cpt daily --replace` | Seperti `--more`, tapi file hari ini yang belum disentuh (masih template) dihapus. |
| `cpt daily --platform all --ask "..."` | Kandidat Codeforces + LeetCode digabung, AI memilih; lihat bagian bawah. |
| `--yes` / `--no-sync` | Lanjut tanpa bertanya / lewati sync otomatis. |

## File kerja harian (`today/`)

`cpt daily` membuat satu file per soal rekomendasi di `today/` (mis. `today/cf/510A.cpp`), berisi blok
komentar dengan nama soal, link, dan status:

```cpp
// cpt:begin
// 510A  Fox And Snake (800) — implementation
// https://codeforces.com/problemset/problem/510/A
// status: belum
// cpt: {...}
// cpt:end
```

Saat `cpt sync`:
- Soal yang sudah AC (menurut API) atau yang statusnya kamu ubah jadi `status: done` **dipindah** ke folder platform
  (`cf/510A.cpp`, `leetcode/1.two_sum.cpp`). Tujuan yang sudah ada tidak ditimpa (dipakai akhiran `_2`).
- Soal hari sebelumnya yang belum selesai: bila file **sama persis dengan template** (tidak ada tambahan di atas, di dalam blok, atau di kodenya) dihapus; bila **sudah kamu ubah**
  dipindah ke `scratch/belum-selesai/<tanggal>/` (tidak pernah dihapus).
- Hanya file yang punya blok `cpt:` yang disentuh, dan hanya baris di dalam blok yang ditulis ulang.
  Kode dan akhir baris (LF/CRLF) kamu tidak berubah.
- `status: done` manual dicatat sebagai "tercatat", bukan "terverifikasi".

Matikan lewat `[daily] create_files = false`; bahasa lewat `[daily] language = "py"`.

## LeetCode

Isi `[accounts] leetcode = ["username"]` (opsional) lalu `cpt sync`. Pakai `cpt daily --platform lc`,
`cpt stats --platform lc`, atau atur `[daily] platform = "lc"`.

- Katalog soal diambil dari endpoint GraphQL publik LeetCode (tidak resmi, tanpa login, di-cache 7 hari).
  Cookie atau token **tidak pernah** dipakai.
- LeetCode hanya membuka sekitar 20 AC terakhir milik username publik. Tiap `sync` AC baru **ditambahkan** ke
  catatan dan yang lama tidak dihapus, jadi rajin `sync`.
- Solusi di `leetcode/<nomor>[.slug].cpp` dihitung selesai (`verified: false`, tanpa bukti AC).
- Tidak ada rating angka: level = median Easy/Medium/Hard dari soal selesai terbaru. Peran: pemanasan = satu tingkat di
  bawah, target = level, tantangan = satu tingkat di atas. Soal berbayar dibuang.
- "Tag lemah" = tag populer yang paling jarang kamu selesaikan (LeetCode tidak memberi data percobaan).
- Bila LeetCode gagal diakses, `sync` tetap menyelesaikan Codeforces dan memberi peringatan.
- Bukti AC hanya dari ~20 AC terakhir. Kalau kamu menyelesaikan lebih dari itu di antara dua `sync`, soal di `today/` yang terlewat tidak dikenali; ketik `status: done` di filenya.

## Sync otomatis, `--more`, dan `--platform all`

- `daily --ask`, `--more`, dan `--replace` menjalankan `sync` dulu supaya soal yang baru kamu selesaikan tidak ditawarkan lagi.
  Sebelumnya dicek tanpa mengubah apa pun: kalau ada file `today/` dari hari lalu yang sudah kamu ubah tapi belum selesai
  (akan diarsipkan ke `scratch/belum-selesai/`), namanya ditampilkan dan kamu ditanya dulu. Mode non-interaktif membatalkan
  kecuali `--yes`; `--no-sync` melewati sync. Kalau sync gagal (offline), perintah lanjut dengan data terakhir plus peringatan.
- `--more` tidak pernah mengulang soal yang sudah ada di `today/` hari ini, dan bisa dikombinasikan dengan `--ask/--focus/--platform`.
- `--platform all` (wajib `--ask`): kandidat dari tiap platform yang datanya ada digabung, AI memilih 3 soal, dan tiap soal
  mendapat link serta file kerja di folder platformnya sendiri. Kesulitan dinormalkan secara **kasar**:
  CF <1000 ≈ Easy, 1000–1499 ≈ Medium, ≥1500 ≈ Hard; peran pemanasan/target/tantangan diurutkan menurut tingkat itu.
  Tag setara antar platform (mis. `dp` ↔ `Dynamic Programming`) dijelaskan ke AI dan dipakai di `--focus`.
  TLX belum termasuk (tanpa kesulitan/tag). Kalau AI gagal, perintah berhenti dengan pesan, tidak diam-diam memilih sendiri.

## Aturan penamaan file

Solusi Codeforces: `cf/<contestId><index>.<ext>`, mis. `cf/1950A.cpp`, `cf/1951B1.py`.
Solusi LeetCode: `leetcode/<nomor>[.<slug>].<ext>`, mis. `leetcode/1.two_sum.cpp`, `leetcode/21.cpp`.
Salinan seperti `cf/1950A_2.cpp` dianggap solusi soal yang sama. File yang namanya tidak cocok
dilaporkan oleh `sync`, tidak ditebak.

## Cara soal dihitung

- **Selesai = AC menurut API Codeforces** (verdict `OK`) di salah satu akunmu. File saja tidak cukup.
- Soal yang punya file di `cf/` tetapi belum AC **tidak** masuk level/statistik, tetapi **tidak direkomendasikan lagi**.
- **Level** = median rating dari 30 soal AC ber-rating terbaru (`recent_window`).
- Tag dengan percobaan kurang dari `min_attempts` ditampilkan "data belum cukup".
- Jumlah percobaan dihitung dari submission akun yang akhirnya AC.

## Konfigurasi (`cpt.toml`)

```toml
[accounts]
cf = ["handle_utama", "handle_lain"]
leetcode = ["username"]

[analysis]
recent_window = 30
min_attempts  = 5
cache_days    = 7

[ai]
agent   = "claude"   # claude | agy
model   = ""
timeout = 180

[daily]
warmup_delta   = -100
target_delta   = 0
stretch_delta  = 200
candidate_pool = 15
platform       = "cf"
create_files   = true
language       = "cpp"
```

## Fitur AI (`--ask`)

`cpt` menjalankan CLI AI yang sudah kamu pasang dan login-i (memakai langgananmu, tanpa API key):

- `claude`: `claude -p --tools "" --strict-mcp-config`, prompt lewat stdin, dijalankan di folder sementara.
- `agy`: `agy -p <prompt>`. `agy` tidak punya padanan "matikan tool"; jalankan hanya bila kamu mempercayainya.

Yang dikirim ke AI: permintaanmu, levelmu, tag terlemah, dan daftar soal Codeforces publik (id, nama, rating, tag).
**Tidak** dikirim: handle/akun, path, isi solusimu.

Jawaban AI divalidasi: setiap soal harus ada di daftar kandidat, peran dan ID tidak boleh ganda, peran disusun
ulang menurut rating, dan karakter kontrol dibuang. Jika AI gagal, timeout, atau mengarang soal, `cpt` memakai
pilihan otomatis dan memberi tahu kamu. Peran yang tidak diisi AI dilengkapi otomatis.

Catatan: nama soal dari katalog publik ikut masuk ke prompt. Hook dan `CLAUDE.md` global milikmu tetap bisa
dimuat oleh `claude`.

## Pengembangan

```bash
pip install -e ".[dev]"
pytest -q          # semua test offline (HTTP dan AI di-mock)
```

Arsitektur: `adapters/codeforces.py` (API, cache 7 hari, jeda antar panggilan), `scanner.py`, `sync.py`,
`analyzer.py`, `recommender.py`, `ai.py`, `cli.py`. Penyimpanan JSON/JSONL, penulisan atomik.

Data pengguna (`cpt.toml`, `.cptrack/`) tidak pernah dimasukkan ke repo ini.
