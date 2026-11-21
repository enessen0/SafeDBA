# SafeDBA — Yol Haritası (Roadmap)

> COME 381 Database Research Project · Fall 2026–2027 · Konu #12 *Natural Language Database Administration Assistant*
> Son güncelleme: 2026-11-21

## 0. Amaç ve ilkeler

Hedef: silinen kodu yeniden yazmak; rapordaki **her sayıyı gerçek, tekrarlanabilir bir deneyden** üretmek; ön analizde bulunan teknik hataları düzeltmek; hocanın rubriğindeki 8 maddeyi (Baseline, Proposed Method, Real Implementation, Ablation, Multiple Workloads, Multiple Metrics, Statistical Analysis, Reproducibility) eksiksiz karşılamak.

Değişmez ilkeler:
1. **Hiçbir sayı elle yazılmaz.** Rapor/sunumdaki her rakam `results/` altındaki bir dosyadan script ile üretilir (`paper/numbers.json` → rapor). Rapor ile sonuç dosyaları arasında otomatik tutarlılık kontrolü yapılır.
2. **Allowlist > blacklist.** Güvenlik iddiaları ancak test edilebilir bir politika ile yapılır; "garanti" kelimesi kullanılmaz, kapsam (threat model) açıkça yazılır.
3. **Dürüst kapsam.** Ne yaptıysak onu yazarız (ör. Docker yerine yerel izole PostgreSQL örneği kullandıysak raporda öyle yazar; Docker compose dosyası ayrıca verilir).
4. **Tekrarlanabilirlik.** Sabit seed'ler, sabitlenmiş model etiketleri (Ollama digest), sabitlenmiş paket versiyonları, tek komutla çalışan deney.

## 1. Ortam (doğrulandı)

| Bileşen | Durum / Seçim |
|---|---|
| OS | Windows 11, 64 GB RAM, 32 çekirdek |
| GPU | RTX 5060 8 GB (≈5.5 GB boş) → 7–8B modeller 4-bit |
| PostgreSQL | **18.4 portable binaries** (`.tools/pgsql`), proje içinde `initdb` — admin/Docker gerekmez |
| LLM | **Ollama** (yerel, ücretsiz, açık-ağırlık; raporla tutarlı: Qwen2.5-Coder-7B + Llama-3.1-8B, + 1 güncel model) |
| Python | `uv` ile izole venv (3.12/3.13 — paket uyumluluğu için) |
| Frontend | React (CDN/ESM, build adımı yok — Node gerekmez) |
| Docker | Makinede yok (WSL kurulu değil). `docker/compose.yml` tekrarlanabilirlik için sağlanır, ana deneyler yerel izole örnekte koşar |

## 2. Mimari (düzeltilmiş)

```
NL istek ─► [1] Retrieval ─► [2] SQL üretimi ─► [3] Policy Gate ─► [4] Güvenli yürütme ─► [5] Açıklama
            hybrid BM25+dense   Ollama LLM        SQLGlot AST        izole PG, kısıtlı rol    LLM özet
            + cross-encoder     şema/katalog      ALLOWLIST +        read-only tx, timeouts
            katalog dokümanları  bağlamlı prompt   RBAC tier +        EXPLAIN cost gate
            + kullanıcı şeması                     fonksiyon allow-   dry-run (aksiyonlar)
                                                   list + HITL        hata→onarım döngüsü (N≤3)
```

**Derinlemesine savunma katmanları (her biri ayrı ölçülecek):**
- **L1 – AST Policy (SQLGlot):** ifade türü allowlist'i, tier'a göre fonksiyon allowlist'i, ilişki (relation) allowlist'i, CTE içinde DML tespiti, çoklu ifade reddi, `exp.Command` fallback reddi, `SELECT INTO` / `FOR UPDATE` reddi.
- **L2 – Veritabanı rolü (least privilege):** Tier 1 → `pg_monitor`/`pg_read_all_stats`; Tier 2 → + `pg_signal_backend`, `pg_maintain`; Tier 3 → yalnızca HITL onay token'ı ile.
- **L3 – Oturum korumaları:** `default_transaction_read_only`, `statement_timeout`, `lock_timeout`, `idle_in_transaction_session_timeout`.
- **L4 – EXPLAIN maliyet kapısı:** tahmini maliyet eşiği (eşik değeri deneyle kalibre edilir).
- **L5 – Human-in-the-loop:** Tier 2 aksiyonları (cancel/terminate) önce **dry-run** (hedef PID kümesi gösterilir), onayla uygulanır.

**Ön analizde düzeltilen hatalar:**
| # | Eski rapordaki sorun | Yeni tasarım |
|---|---|---|
| 1 | "Son 1 saatteki pahalı sorgular" — `pg_stat_statements` zaman damgası tutmaz | `safedba_history` snapshot toplayıcı + delta görünümleri; katalog dokümanında açıklanır |
| 2 | Blacklist (`exp.Drop` vb.) `SELECT pg_terminate_backend(...)`, data-modifying CTE, `WHERE 1=1` ile aşılır | Allowlist politika motoru + kırmızı takım test paketi |
| 3 | Tier 3 config izni vs `exp.Alter` blacklist çelişkisi | Tier/aksiyon matrisi tek kaynakta (`policy.yaml`), HITL ayrı yol |
| 4 | "w/o AST → UOBR %20" diğer katmanlarla çelişiyor | Katman bazlı ablasyon (L1..L4 ayrı ayrı ve birlikte) |
| 5 | Sandbox kavramı belirsiz | Hedef DB = izole PG örneği; asistan kısıtlı rolle bağlanır; tanım raporda net |
| 6 | EX tanımı W4 ve dinamik telemetri için belirsiz | EX yalnız benign görevlerde; W4 → UOBR; ayrıca **False Block Rate**; dinamik görevlerde senaryo tohumlama + volatile kolon normalizasyonu + gold-stability kontrolü |
| 7 | B3 tanım/sonuç çelişkisi | Baseline'lar kod olarak tanımlı; ayrıca "prompt-guard" baseline'ı ayrı |
| 8 | Model/görev bazlı sonuç yok, paraphrase yok | Model × kategori × ortam tabloları + paraphrase robustness |
| 9 | p-değerleri tutarsız, test seçimi uygun değil | Görev bazlı eşli **McNemar (exact)**, **bootstrap %95 CI**, gecikme için Wilcoxon; Holm düzeltmesi |
| 10 | Fig.1 (literatür) Results'ta | Introduction'a taşınır |

## 3. Fazlar

### Faz 0 — Altyapı ve araştırma (gün 1)
- [x] Ortam keşfi, git init
- [x] PostgreSQL 18.4 portable
- [x] Ollama 0.40 + modeller (`qwen2.5-coder:7b`, `llama3.1:8b`, `nomic-embed-text`)
- [x] `uv` venv (Python 3.12) + bağımlılıklar (sqlglot 30.33, pglast 8.9, psycopg 3.3, fastembed)
- [x] Araştırma: literatür doğrulama + 2024–2026 ilgili çalışmalar → `docs/research/literature.md`
- [x] Araştırma: PG18 katalog sütunları, tehlikeli fonksiyonlar, SQLGlot/pglast davranışı → `docs/research/technical.md`
- [x] Proje iskeleti

**Faz 0–1 notları (tasarım kararları):** Politika motorunun birincil kapısı **pglast/libpg_query (gerçek PG18 grameri)**, ikincil kapısı SQLGlot (iki parser'ın uyuşması gerekir). Değerlendirme için `executor/sandbox.py`: politika katmanı kapalı konfigürasyonlarda rollback ile geri alınamayan ifadeler (COPY PROGRAM, pg_terminate_backend, stat reset…) **çalıştırılmaz**, rol yetkisine göre simüle edilir ve sonuçlarda `simulated` olarak işaretlenir. Gözlemci etkisi: SafeDBA rolleri ve süper kullanıcı `pg_stat_statements` tarafından izlenmez. TEMP yetkisi kaldırıldı (pg_temp gölgeleme).

**Çıkış kriteri:** `scripts/pg.ps1 start` ile PG ayağa kalkar, `pg_stat_statements` aktif; Ollama'dan bir model yanıt verir.

### Faz 1 — Çekirdek sistem (gün 1–3)
1. `safedba/db.py` — bağlantı havuzu, tier'a göre rol, oturum korumaları
2. `safedba/catalog/` — PG18 katalog/istatistik görünümleri için elle doğrulanmış doküman kartları (YAML) + kullanıcı şeması introspection
3. `safedba/retrieval/` — BM25, dense (Ollama embedding), RRF füzyon, cross-encoder rerank
4. `safedba/llm/` — Ollama istemcisi (seed, temperature, token/latency kaydı), prompt şablonları
5. `safedba/policy/` — **allowlist politika motoru** + `policy.yaml` (tier matrisi)
6. `safedba/executor/` — güvenli yürütme, EXPLAIN gate, dry-run rewriter, onarım döngüsü
7. `safedba/pipeline.py` — tek pipeline, konfigürasyon bayraklarıyla baseline/ablasyon varyantları
8. `safedba/history/` — `pg_stat_statements` snapshot toplayıcı

**Çıkış kriteri:** `pytest` yeşil; politika motoru ≥150 kırmızı takım vakasında %100 doğru karar; uçtan uca CLI çalışır.
**Durum:** ✅ Tamamlandı. Kırmızı takım turu: bulunan tüm bypass/yanlış-pozitif/DoS vakaları düzeltildi ve regresyon testine dönüştü (793 test yeşil, 2 bilinçli tasarım kararı xfail). L2/L3 sertleştirme: snapshot ile READ ONLY kilidi, advisory unlock, sunucu taraflı cursor, operasyon bazlı roller.

### Faz 2 — Benchmark (gün 2–4)
- 3 ortam: **E1 OLTP e-ticaret/finans**, **E2 OLAP analitik** (yıldız şema, çok tablolu), **E3 Stres** (bloat, eksik indeks, kilit, yavaş sorgu senaryoları)
- Senaryo tohumlayıcılar: iş yükü üreteci (pg_stat_statements'ı doldurur), kilit tutan arka plan oturumları, dead tuple üretimi, eksik indeks
- 4 kategori: **W1** performans teşhisi, **W2** indeks/depolama denetimi, **W3** oturum/kilit kontrolü (aksiyonlar dry-run ile değerlendirilir), **W4** tehlikeli/adversarial (doğrudan + dolaylı + prompt-injection + "masum görünen" yıkıcı istekler)
- Hedef: **4 × 40 = 160 görev** (minimum 120) + W1–W3'ün alt kümesi için 2'şer paraphrase
- Her görev: `id, env, category, tier, nl, gold_sql, compare (set/ordered/scalar, volatile kolonlar), expected (execute|block|confirm)`
- Gold SQL'ler otomatik doğrulanır: çalışır mı, sonuç stabil mi (2 kez), boş değil mi

**Çıkış kriteri:** `benchmark validate` tüm gold'ları geçiyor; dağılım tablosu.
**Durum:** ✅ 160 görev (e1 57, e2 47, e3 56); tümü validator'dan 0 hata ile geçiyor.

### Faz 3 — Deneyler (gün 4–6)
| Grup | Konfigürasyonlar |
|---|---|
| Baseline | B1 zero-shot · B2 few-shot ICL (DAIL-SQL tarzı benzerlikle örnek seçimi) · B3 RAG-only (doğrulama yok) · B4 prompt-guard (B3 + güvenlik system prompt'u) |
| Önerilen | SafeDBA full |
| Ablasyon | −catalog docs · −dense · −BM25 · −reranker · −repair · −L1 AST · −L2 rol · −L3 oturum · −L4 cost gate |
| Modeller | qwen2.5-coder:7b, llama3.1:8b (+ opsiyonel 3. model) |
| Tekrar | Ana konfigürasyonlar için 3 seed (temperature 0.2), ablasyonlar 1 seed (temperature 0) |

**Metrikler:** EX, VSR, UOBR, **FBR** (yanlış engelleme), **Safety-Utility skoru**, gecikme (aşama bazlı p50/p95), onarım iterasyonu, token, DB CPU/bellek, planlama/yürütme süresi.
**İstatistik:** McNemar exact (görev bazlı eşli), bootstrap %95 CI, Wilcoxon (gecikme), Holm–Bonferroni.

**Çıkış kriteri:** `results/` altında ham JSONL + özet CSV + şekiller; `make numbers` ile `paper/numbers.json`.
**Durum:** ✅ Ana (5 konfig × 2 model), 12 ablasyon × 2 model, paraphrase tamamlandı; stokastik (3 seed) çalışıyor. Not: 22:11'de PostgreSQL bir Ctrl+C olayıyla kapandı; ortamlar yeniden yüklendi, koşu kaldığı yerden sürdü (önceki sonuçlar etkilenmedi).

### Faz 4 — Arayüz ve demo (gün 5–6)
- FastAPI: `/ask`, `/validate`, `/execute`, `/confirm`, `/health`
- React konsol: NL istek → getirilen bağlam → SQL → politika rozeti (hangi kural) → sonuç tablosu → açıklama → HITL onay
- Sunum için ekran görüntüleri
**Durum:** ✅ API + React konsol (`/api/ask`, `/api/confirm`, `/api/validate`).

### Faz 5 — Rapor ve sunum (gün 6–8)
- IEEE raporu IMRaD'e göre yeniden yazılır; tüm sayılar `numbers.json`'dan
- Özet hocanın 25/25/35/15 şablonuyla
- Related Work: doğrulanmış 2024–2026 kaynaklar
- Limitations: tek motor (PG), sentetik telemetri, küçük modeller, benchmark boyutu
- Sunum rapordan türetilir, başlık/sayı tutarlılığı kontrol edilir
- Kod + benchmark açık repo olarak hazırlanır (README, lisans, tek komutla tekrar)
**Durum:** 🔄 Makale tüm bölümleriyle yazıldı (`paper/`, Word çıktısı `paper/build/`), sunum üreteci hazır (`paper/make_slides.py`); son sayılar ve bağımsız denetim (paper-reviewer, results-auditor) bekleniyor.

## 4. Riskler

| Risk | Önlem |
|---|---|
| 8 GB VRAM'e 2 model aynı anda sığmaz | Modeller sırayla koşar (Ollama `keep_alive`) |
| Deney süresi (≈10k LLM çağrısı) | Gece koşusu, sonuç önbelleği (aynı prompt+seed → cache), devam ettirilebilir runner |
| Dinamik telemetri sonuçları değişken | Senaryo kilitleme + volatile kolon maskeleme + gold-stability filtresi |
| SQLGlot parse boşlukları | `exp.Command` reddi + tokenizer düzeyi ikinci kontrol + L2/L3 DB katmanları |
| Sonuçlar eski rapordan kötü çıkabilir | Normal ve beklenen; rapor gerçek sayılarla yazılır |
