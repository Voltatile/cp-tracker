# cpt — CP Tracker

CLI untuk melacak progres *competitive programming* dan merekomendasikan soal berikutnya berdasarkan
soal yang sudah kamu selesaikan. Semua data berupa file teks lokal; tanpa database dan tanpa akun.

- **Sync** dari satu atau beberapa akun Codeforces (AC di akun mana pun dihitung).
- **Level & statistik** per tag dari soal AC terbaru.
- **Rekomendasi harian**: pemanasan, target, tantangan — dengan fokus tag bebas (`--focus dp,greedy`)
  atau permintaan bebas lewat AI (`--ask "pengen sliding window campur graph"`).

Saat ini hanya Codeforces yang didukung.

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
| `cpt sync` | Mengambil data Codeforces dan memindai `cf/`. Menulis `solved.jsonl`, `attempts.jsonl`, `stats.json` di `.cptrack/`. Bila satu akun gagal, seluruh sync dibatalkan. |
| `cpt stats` | Menampilkan hasil sync terakhir. |
| `cpt daily` | Memilih 3 soal yang belum kamu kerjakan. |
| `cpt daily --focus dp,greedy [--match all]` | Membatasi ke soal ber-tag tersebut (salah satu / semua). Tag salah ketik diberi saran. |
| `cpt daily --ask "kalimat bebas"` | AI memilih dari daftar kandidat; lihat bagian AI. |

## Aturan penamaan file

Solusi Codeforces: `cf/<contestId><index>.<ext>`, mis. `cf/1950A.cpp`, `cf/1951B1.py`.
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
