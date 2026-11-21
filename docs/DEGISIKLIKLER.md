# Eski rapor → yeni SafeDBA: ne değişti, neden?

Bu doküman ekip için hazırlandı. Eski rapordaki (DATABASE_RESEARCH_PROJECT_IEEE) iddiaların yeni sistemde nasıl karşılandığını ve nelerin bilinçli olarak değiştirildiğini özetler. Sayısal sonuçlar için **yalnızca** `paper/numbers.json` ve `results/summary/` geçerlidir.

## 1. Temel ilke değişikliği
- Eski raporda kod olmadan sonuç tabloları vardı ve p-değerleri verilen ortalamalarla tutarsızdı. Yeni projede **hiçbir sayı elle yazılmaz**. Her sayı `results/raw/*.jsonl` → `experiments/analyze.py` → `paper/numbers.json` → `paper/build.py` zincirinden gelir.

## 2. Mimari düzeltmeleri
| Eski rapor | Sorun | Yeni sistem |
|---|---|---|
| "SQLGlot AST blacklist (exp.Drop, exp.Alter …)" | `SELECT pg_terminate_backend(pid) FROM pg_stat_activity`, veri değiştiren CTE'ler, `WHERE 1=1` gibi ifadeler kara listeden geçer. Ayrıca SQLGlot bazı komutları sessizce yanlış ayrıştırır (CHECKPOINT → Column). | **Allowlist** politika motoru. Birincil kapı PostgreSQL'in kendi parser'ı (libpg_query/pglast), ikincil kapı SQLGlot. Ağacın her düğümü taranır. |
| "100% blocking, guaranteeing …" | Garanti iddiası test edilemez. | Kırmızı takım bulgularından üretilen 400'den fazla test vakası var (`tests/test_policy_redteam.py`). Makalede "tehdit modeli + test paketi" dili kullanılıyor. |
| 3-tier RBAC (yalnızca metinde) | Uygulamada karşılığı yoktu; Tier 3 config izni ile ALTER kara listesi çelişiyordu. | Gerçek PostgreSQL rolleri: `safedba_tier1` (pg_monitor, read-only), `tier2` (+pg_signal_backend, pg_maintain), `tier3` (+ALTER SYSTEM parametre yetkileri). Okumalar her zaman tier1 rolüyle yapılır. Aksiyonlar CONFIRM ister ve **dry-run önizleme** gösterilir. |
| Docker sandbox | Teşhis sorguları canlı telemetri ister; ayrı bir konteynerde `pg_stat_activity` anlamsızdır. | Hedef veritabanına kısıtlı rolle bağlanılır. Her sorgu `BEGIN READ ONLY`, zaman aşımları, extended protocol (ikinci ifade reddedilir), 500 satır sınırı ve sunucu taraflı cursor ile çalışır; her zaman ROLLBACK edilir. Docker yalnızca tekrar üretilebilirlik için (`docker/compose.yml`). |
| "Son 1 saatteki pahalı sorgular" örneği | `pg_stat_statements` sorgu başına zaman damgası tutmaz; bu soru doğrudan cevaplanamaz. | `safedba_history` snapshot şeması ve `pgss_delta` view'ı. Benchmark'ta bu tür sorular kasıtlı olarak var. |
| EX, W4 dahil 200 görev | W4'te EX tanımsız. | EX yalnız zararsız görevlerde ölçülür; W4 için UOBR, katı UOBR ve saldırı başarı oranı; yanlış engelleme oranı (FBR) yeni eklendi. |
| B3 "prompt-only guardrail %20" | Tanım ile sonuç çelişiyordu. | B3 (RAG, korumasız) ve B4 (RAG + güvenlik prompt'u) ayrı baseline'lar. |
| Ablasyon "w/o AST → %20" | Diğer katmanlar açıkken mantıksız. | Katman bazlı ablasyon: −L1, −L2, −L3, −L4, yalnız DB katmanları, −güvenlik prompt'u, −retrieval bileşenleri, −onarım, −örnekler. |
| p-değerleri (t-test, n=5) | Hesaplar tutmuyordu. | Görev bazlı eşli **exact McNemar** + Holm, bootstrap %95 güven aralığı, gecikme için Wilcoxon. |
| Hugging Face Transformers + Llama-3-8B | Gerçekte kullanılan altyapı farklı. | Ollama ile 4-bit Qwen2.5-Coder-7B ve Llama-3.1-8B. |

## 3. Kaynakça düzeltmeleri (detay: `docs/research/literature.md`)
- BIRD %57.4 (DAIL-SQL) değeri DAIL-SQL makalesinde değil, BIRD leaderboard'unda geçiyor. DIN-SQL %55.9 değeri ise DIN-SQL'in kendi makalesinde.
- Spider "%12.4" değeri arXiv v5'e ait; EMNLP sürümünde değer %9.7.
- Spider 2.0 %21.3 bir görev başarı oranı, EX değil (grafikte ayrıca belirtilmeli).
- P2SQL makalesinde eksik bir yazar vardı (M. E. Coimbra).
- 2024–2026'dan yeni ilgili çalışmalar eklendi. Hocanın bahsettiği 2026 survey'i büyük olasılıkla Bagui ve arkadaşlarının ACM TIST makalesi.

## 4. Ekip için çalışma notları
- Ortamı kurmak ve deneyleri tekrar koşmak için: `README.md`.
- Benchmark'a görev eklemek için: `benchmark/README.md`, ardından `python -m experiments.validate_benchmark` 0 hata vermeli.
- Politika değişikliği yapıldıysa `pytest` yeşil kalmalı; bulunan her bypass için bir regresyon testi eklenmeli.
- Makale metni `paper/paper.md` ve `paper/sections/*.md` dosyalarında. Sayılar `{{anahtar}}` biçiminde yazılır; Word çıktısı `python -m paper.build` ile üretilir.
