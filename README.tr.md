# EvidenceOS — Araştırma Zekâsı Platformu

[English](README.md) · **Türkçe**

EvidenceOS, kaynağa dayalı çalışan bir akademik araştırma asistanıdır: OpenAlex araması, Crossref DOI kontrolü, PDF'ten pasaj bulma ve literatür analizi, kalıcı araştırma projeleri ve isteğe bağlı, onaya tabi yapay zekâ destekli incelemeler sunar. Yapay zekâ destekli her çıktı, kaynak PDF'teki birebir alıntılara bağlıdır ve insan tarafından doğrulanmak üzere hazırlanır.

> [!NOTE]
> Bu belge İngilizce [README.md](README.md)'nin çevirisidir. İkisi arasında fark olursa İngilizce sürüm geçerlidir. Bağlantı verilen ayrıntılı belgeler İngilizcedir.

> [!WARNING]
> Bu proje **erken aşamada bir MVP'dir, onaylanmış bir üretim (production) servisi değildir**. Web uygulamasını ya da API'yi internete açmayın; hassas müşteri verilerini veya hastayı tanımlayabilecek verileri işlemeyin. Ayrıntılar için [Güvenlik ve işletim sınırları](#güvenlik-ve-işletim-sınırları) bölümüne bakın.

**İçindekiler:** [Özellikler](#özellikler) · [Hızlı başlangıç](#hızlı-başlangıç) · [Güvenlik modları](#güvenlik-modları) · [Mimari](#mimari) · [Geliştirme](#geliştirme) · [Güvenlik ve işletim sınırları](#güvenlik-ve-işletim-sınırları) · [Yol haritası](#yol-haritası) · [Dokümantasyon](#dokümantasyon)

## Özellikler

**YZ** ile işaretli özellikler, seçilen kaynak alıntılarını (PDF dosyalarının kendisini asla) Groq'a gönderir; bunu da yalnızca arayüzde açıkça onay verildikten sonra yapar. Diğer her şey yerelde, API ve veritabanı üzerinde çalışır.

### Akademik keşif

| Özellik | Ne yapar | Ayrıntılar |
| --- | --- | --- |
| Literatür araması | OpenAlex üzerinde arama; yazar, yıl, DOI ve kaynak bilgisiyle en fazla 25 sonuç | — |
| DOI kontrolü | Crossref meta verisini karşılaştırır ve sonucu doğrulandı, uyuşmuyor veya doğrulanamadı olarak bildirir; DOI ile başlık tam tutarlıysa [yapılandırılmış yazar bilgisi](docs/crossref-author-enrichment.md) eklenir | [aşağıda](#doi-doğrulaması-yalnızca-meta-veriyi-kapsar) |
| Meta veri matrisi | Arama sonuçlarının karşılaştırma tablosu (başlık, yazarlar, yıl, DOI, kaynak); formül enjeksiyonuna karşı güvenli CSV dışa aktarımı. Yalnızca meta veri içerir, çalışma bulguları veya yöntemleri içermez | [evidence-review](docs/evidence-review.md) |
| Kaynakça dışa aktarımı | Mevcut sonuçları tarayıcıda, tekrarları ayıklayarak RIS ve BibTeX olarak dışa aktarır; varsa dergi, yayın türü, cilt, sayı ve sayfa bilgilerini ekler. Kaynağın bildirdiği sıralı yazar kimlikleri ve ORCID değerleri arama API'sinde bulunur. DOI doğrulaması eşleştikten sonra ayrıca yalnızca dergi makaleleri için APA 7/Vancouver düz metin taslak önizlemesi ile tek kaynak ve yalnızca oturum boyunca tutulan koleksiyon için inceleme notlu TXT/HTML indirmeleri sunar. Kayıtlar eksik olabilir; doğrulanmış atıf değildir | [bibliography-export](docs/bibliography-export.md) |

### PDF ve literatür analizi

| Özellik | Ne yapar | YZ | Ayrıntılar |
| --- | --- | --- | --- |
| PDF'ten pasaj bulma | Metni seçilebilir bir PDF'i (en fazla 8 MiB, 30 sayfa) içe aktarır ve anahtar kelime örtüşmesine göre sayfası belli aday alıntılar bulur. OCR yoktur, PDF'ler saklanmaz | — | [pdf-document-intelligence](docs/pdf-document-intelligence.md) |
| Kanıt değerlendirmesi | 1–3 pasajı (yapıştırılan ya da PDF'ten seçilen) bir iddia için ön değerlendirme olarak *destekliyor*, *çelişiyor* veya *yetersiz* diye sınıflandırır. Verilen metinden birebir alıntı içermeyen bir değerlendirme *yetersiz*e düşürülür | YZ | [evidence-review](docs/evidence-review.md) |
| Literatür çıkarımı | Araştırmanın amacını, desenini, katılımcılarını, ölçme araçlarını, bulgularını ve sınırlılıklarını çıkarır; her alan seçilen bir sayfadan birebir alıntı gerektirir. En fazla beş belge karşılaştırılabilir, CSV olarak dışa aktarılabilir | YZ | [scientific-literature-intelligence](docs/scientific-literature-intelligence.md) |
| İnceleme matrisi | Çıkarım matrisinde arama ve filtreleme, alıntı durumu açıklamaları, ayrı inceleyici notları ve güvenli CSV dışa aktarımı. Doğrulanamayan model alıntıları hiçbir zaman kanıt olarak gösterilmez | — | [literature-review-quality](docs/literature-review-quality.md) |

### Araştırma projeleri (PostgreSQL)

| Özellik | Ne yapar | YZ | Ayrıntılar |
| --- | --- | --- | --- |
| Araştırma çalışma alanı | Sunucuda üretilen literatür analizlerini ve yalnızca eklenebilen (append-only) inceleyici revizyonlarını proje bazında saklar. PDF dosyaları kaydedilmez | — | [research-workspace](docs/research-workspace.md) |
| Araştırma kütüphanesi | Kaydedilen en yeni 100 analizde, etiketlerde ve okuma durumunda arama; 2–10 PDF'i kaynaktan alıntılanmış alanlara göre karşılaştırma. "Boşluklar" elle doğrulanacak adaylardır, kanıtın eksik olduğu iddiası değildir | — | [research-library-gap-analysis](docs/research-library-gap-analysis.md) |
| Anlamsal boşluk karşılaştırması *(önizleme)* | Kaydedilmiş 2–10 PDF arasında örneklemleri, desenleri, ölçekleri ve bulguları karşılaştırır; her kaynak referansı sunucuda kontrol edilir; bulgular geçicidir | YZ | [semantic-research-gap-intelligence](docs/semantic-research-gap-intelligence.md) |
| Yöntem incelemesi *(önizleme)* | Kaydedilmiş tek bir kayıt için yöntemin raporlanmasına dair yedi boyut; kaynakla desteklenmeyen yönler *değerlendirilemez* olarak işaretlenir. Kalite puanlaması değildir | YZ | [research-methodology-intelligence](docs/research-methodology-intelligence.md) |
| Kalite ve yanlılık kontrol listesi *(önizleme)* | Kaynak kapsamı ve olası sorunlar için yedi maddelik kontrol listesi; inceleyicinin kendi beyan ettiği değerlendirmeler yalnızca eklenebilen revizyonlar olarak saklanır. **Doğrulanmış bir yanlılık riski (risk-of-bias) aracı değildir** | — | [research-quality-bias-intelligence](docs/research-quality-bias-intelligence.md) |
| Proje üyeleri | Yalnızca proje sahibinin yapabildiği üyelik yönetimi (editör, inceleyici, görüntüleyici); değişiklikler denetim kaydına geçer. Sahipler buradan terfi ettirilemez veya rolleri düşürülemez | — | [owner-managed-project-memberships](docs/owner-managed-project-memberships.md) |

#### DOI doğrulaması yalnızca meta veriyi kapsar

`verified` (doğrulandı) DOI durumu, Crossref'te eşleşen bibliyografik meta veri bulunduğu anlamına gelir; makalenin iddialarının geçerli olduğu anlamına **gelmez**. `not_found_in_crossref` sonucu, DOI'nin başka bir kayıt kuruluşunda bulunma ihtimalini dışlamaz. Aynı şekilde EvidenceOS'un herhangi bir yerinde eşleşen bir alıntı, bilimsel bir iddianın kanıtı değildir.

## Hızlı başlangıç

Docker ve Compose gerekir. Reponun kök klasöründe:

**Windows (PowerShell)**

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

**macOS / Linux**

```bash
cp -n .env.example .env
```

Ardından `.env` dosyasında `EVIDENCEOS_OPENALEX_API_KEY` değerini girin (anahtarı https://openalex.org/settings/api adresinden alabilirsiniz) ve uygulamayı başlatın:

```bash
docker compose up --build -d
```

| Servis | Adres |
| --- | --- |
| Araştırma arayüzü | http://localhost:3001 |
| API belgeleri (Swagger) | http://localhost:8001/docs |
| API canlılık kontrolü | http://localhost:8001/api/v1/health/live |

- Veritabanı migration'ları başlangıçta otomatik çalışır. PostgreSQL ana makineye açılmaz; yayımlanan tüm portlar yalnızca `127.0.0.1` adresine bağlanır.
- Bir port doluysa `.env` içinde `EVIDENCEOS_WEB_HOST_PORT` veya `EVIDENCEOS_API_HOST_PORT` değerini değiştirin, sonra `docker compose up -d --force-recreate web api` komutunu çalıştırın. Docker içinde API her zaman 8000, web uygulaması 3000 portunu dinler.
- Yapay zekâ özellikleri `EVIDENCEOS_GROQ_API_KEY` gerektirir; anahtar yoksa bu özellikler 503 döner, geri kalan her şey çalışmaya devam eder.

> [!IMPORTANT]
> `.env` dosyasını asla commit'lemeyin ve çalışan anahtarlarınızı içeren mevcut bir `.env` dosyasının üzerine yazmayın. Veritabanı volume'unu silmek istemiyorsanız `docker compose down -v` komutunu çalıştırmayın.

## Güvenlik modları

`.env` içinde `EVIDENCEOS_SECURITY_MODE` değerini ayarlayın:

| Mod | Kimler kullanabilir | Kimlik doğrulama | Rehber |
| --- | --- | --- | --- |
| `local` (varsayılan) | localhost üzerinde tek bir kullanıcı | **Yok** | — |
| `service_token` | localhost üzerinde tek bir kullanıcı | Web arayüzünde HTTP Basic; web ile API arasında bir servis bearer token'ı. Kullanıcı girişi ya da kullanıcı bazında yalıtım değildir | [security-foundation](docs/security-foundation.md) |
| `oidc` | Birden fazla kullanıcı | OIDC Authorization Code + PKCE ile giriş, proje bazında rol tabanlı yetkilendirme (sahip, editör, inceleyici, görüntüleyici) ve erişim kararları için denetim kaydı | [oidc-browser-pkce](docs/oidc-browser-pkce.md), [oidc-resource-server](docs/oidc-resource-server.md), [project-rbac-audit-foundation](docs/project-rbac-audit-foundation.md) |

Yapılandırma hatada güvenli tarafta kalır: `production` ortamı `local` modunu reddeder ve dağıtık rate limiting ister; `service_token` modu en az 32 karakterlik bir token olmadan başlamaz. Sağlık kontrolleri her modda kimlik doğrulaması olmadan çalışır.

`oidc` modunda:
- API, RS256 JWT erişim token'larını (issuer, audience, süre) sabitlenmiş bir HTTPS JWKS adresine karşı doğrular ve proje yetkilendirmesinde doğrulanmış kullanıcı kimliğini kullanır. Yetkisi olmayan proje kimlikleri için 404 döner.
- Next.js sunucusu backend-for-frontend (BFF) olarak çalışır: tarayıcı çerezi yalnızca şifrelenmiş bir oturum kimliği taşır. Erişim ve yenileme (refresh) token'ları sunucu tarafında Redis'te şifreli tutulur ve orada yenilenir. Oturumlar 30 dakika hareketsizlikten ya da toplam 8 saatten sonra sona erer (ayarlanabilir). Çıkış yapmak, oturumu tüm replikalarda merkezi olarak iptal eder.
- Kimliği doğrulanmış API istekleri, Redis tabanlı kullanıcı başına kotaları paylaşır; maliyetli yapay zekâ ve PDF işlemleri için daha sıkı bir kota vardır ([rate limits](docs/api-distributed-rate-limits.md)).
- Sahibi olmayan mevcut projeler yeni kullanıcılar tarafından **sahiplenilmez**.

Gerçek girişlerle test için yalıtılmış bir Keycloak ortamı ([isolated-local-oidc-staging](docs/isolated-local-oidc-staging.md)) ve korumalı bir Playwright workflow'u ([oidc-real-provider-e2e](docs/oidc-real-provider-e2e.md)) bulunur. Normal PR CI'ı canlı bir kimlik sağlayıcısına karşı **çalışmaz**.

## Mimari

```
apps/
  api/   FastAPI · Python 3.12 · SQLAlchemy · Alembic · uv
  web/   Next.js 16 (App Router) · React 19 · TypeScript · Tailwind CSS 4
docs/    özellik, güvenlik ve işletim rehberleri
deploy/  yedekleme, sürüm ve ingress için örnek politikalar (dağıtılabilir değildir)
scripts/ yerel kontroller, staging yardımcıları ve sentetik işletim tatbikatları
```

- **API:** Clean Architecture, `domain ← application ← presentation`. Altyapı adaptörleri domain port'larını uygular, bileşenler API sınırında birleştirilir. Katman sınırları `tests/test_architecture.py` ile denetlenir. Bkz. [mimari](docs/architecture/README.md) ve [API rehberi](docs/api/README.md).
- **Web:** Tarayıcı yalnızca aynı origin'deki Next.js route handler'larını çağırır; bunlar istekleri FastAPI'ye iletir. Tarayıcı kodu API kimlik bilgilerini veya dahili API adresini hiçbir zaman görmez. Yerel Next.js geliştirmesi için `BACKEND_API_URL` değerini **yalnızca sunucu tarafında** ayarlayın (Docker `http://api:8000` kullanır). Bkz. [`apps/web/README.md`](apps/web/README.md).

### Seçili API uç noktaları

| Metot | Yol | İşlev |
| --- | --- | --- |
| GET | `/api/v1/health/live` | Süreç canlılık kontrolü (kimlik doğrulamasız) |
| GET | `/api/v1/health/ready` | Veritabanı hazır olma kontrolü (kimlik doğrulamasız) |
| POST | `/api/v1/projects` | Proje oluşturma |
| GET | `/api/v1/projects/{id}` | Proje okuma |
| GET | `/api/v1/academic/works?query=...&limit=10` | OpenAlex meta veri araması |
| POST | `/api/v1/academic/citations/verify` | Crossref DOI meta veri karşılaştırması |

Tam ve güncel liste Swagger'da `/docs` adresindedir (`EVIDENCEOS_APP_ENV=production` olduğunda kapalıdır).

## Geliştirme

CI ile aynı kontrolleri çalıştırmak için:

```bash
sh scripts/check.sh         # API: uv sync --locked, ruff, ruff format, strict mypy, pytest (≥%80 kapsam)
```

```bash
cd apps/web && npm ci && npm run check   # web: TypeScript ve birim testleri
```

Windows'ta API kontrolleri için `scripts/check.ps1` kullanın.

- **Tekrarlanabilir kurulumlar:** Python bağımlılıkları `apps/api/uv.lock` dosyasında kilitlidir ve `uv sync --locked` ile kurulur; web bağımlılıkları `apps/web/package-lock.json` dosyasında kilitlidir ve `npm ci` ile kurulur.
- **CI** (GitHub Actions): backend lint, sıkı tip kontrolü ve test kapsamı, PostgreSQL ve Redis entegrasyonu, web için TypeScript, testler ve build, `npm audit`, container build'leri ve sentetik işletim kontrolleri. Bkz. [doğrulama kaydı](VERIFICATION.md) ve [tedarik zinciri kontrolleri](docs/supply-chain-hardening.md).
- **Migration'lar** `apps/api/migrations` altında, yalnızca ekleme yapan Alembic revizyonlarıdır; Docker Compose bunları API başlamadan önce uygular.

## Güvenlik ve işletim sınırları

Uygulananlar: OIDC ile giriş, denetim kayıtlı proje düzeyinde rol tabanlı yetkilendirme, merkezi oturum iptali, koruyucu tarayıcı başlıkları (nonce tabanlı CSP, HSTS), istek gövdesi boyut sınırları ve kimliği doğrulanmış kullanıcılar için Redis tabanlı API kotaları.

**Henüz hazır olmayanlar** (bu yüzden herkese açık dağıtım yapmayın):
- herkese açık HTTPS ingress (yalnızca bir [loopback referansı](docs/https-ingress-reference.md) var)
- anonim istekler, giriş denemeleri ve bağlantı düzeyinde kötüye kullanım kontrolleri
- production kimlik sağlayıcısı işletimi ve secret yönetimi
- merkezi izleme
- temsilî, yönetilen bir ortamda yedekleme ve geri yükleme doğrulaması (yalnızca [sentetik tatbikatlar](docs/backup-recovery-runbook.md) var)
- bağımsız güvenlik incelemesi ve dağıtım onayı

Bilinen sınır: çıkış yapmak tarayıcı oturumunu ve saklanan yenileme token'ını iptal eder, ancak bağımsız olarak çalınmış bir JWT erişim token'ı süresi dolana kadar API'de geçerli kalır.

OpenAlex, Crossref ve Groq, kendi kullanım koşulları olan harici servislerdir. Açık devreye alma (go/no-go) kriterleri [production readiness](docs/production-readiness.md) belgesindedir.

## Yol haritası

| Aşama | Kapsam | Durum |
| --- | --- | --- |
| 1 | Temel altyapı ve akademik arama | Büyük ölçüde tamamlandı; hesap yaşam döngüsündeki eksikler sürüyor |
| 2 | Akademik araştırma zekâsı | Kullanılabilir MVP; kaynakça dışa aktarımı ve bilimsel doğrulama sürüyor |
| 3 | Hukuk araştırması | Planlandı |
| 4 | İleri yapay zekâ özellikleri | Ön aşamada araştırma boşluğu analizi; ajanlar ve bilgi grafiği planlandı |
| 5 | Kurumsal production sağlamlaştırması | Yerel güvenlik ve işletim temelleri hazır; production kriterleri açık |

Teslimatlar ve kabul kriterleri: [ana yol haritası](docs/roadmap.md).

## Dokümantasyon

Tüm rehberlerin konulara göre dizini [`docs/README.md`](docs/README.md) dosyasındadır (belgeler İngilizcedir).

- **Özellikler:** [PDF zekâsı](docs/pdf-document-intelligence.md) · [kanıt değerlendirmesi](docs/evidence-review.md) · [literatür zekâsı](docs/scientific-literature-intelligence.md) · [inceleme kalitesi](docs/literature-review-quality.md) · [çalışma alanı](docs/research-workspace.md) · [kütüphane ve boşluklar](docs/research-library-gap-analysis.md) · [anlamsal boşluklar](docs/semantic-research-gap-intelligence.md) · [yöntem](docs/research-methodology-intelligence.md) · [kalite ve yanlılık](docs/research-quality-bias-intelligence.md) · [kaynakça dışa aktarımı](docs/bibliography-export.md)
- **Kimlik ve erişim:** [güvenlik modları](docs/security-foundation.md) · [OIDC tarayıcı girişi](docs/oidc-browser-pkce.md) · [OIDC kaynak sunucusu](docs/oidc-resource-server.md) · [yetkilendirme ve denetim](docs/project-rbac-audit-foundation.md) · [proje üyeleri](docs/owner-managed-project-memberships.md) · [yerel OIDC staging](docs/isolated-local-oidc-staging.md) · [gerçek sağlayıcıyla E2E](docs/oidc-real-provider-e2e.md) · [kota kabul testi](docs/oidc-rate-limit-acceptance.md)
- **API sağlamlaştırması:** [rate limit'ler](docs/api-distributed-rate-limits.md) · [istek gövdesi koruması](docs/api-request-body-guard.md) · [gözlemlenebilirlik](docs/api-observability-foundation.md) · [tarayıcı güvenlik başlıkları](docs/browser-security-headers.md) · [HTTPS ingress referansı](docs/https-ingress-reference.md)
- **Registry güvenliği:** Ana dal koruması etkin. [Dördüncü manuel GHCR denemesi](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/actions/runs/49881988799) her iki linux/amd64 aday imajı için imzalı config digest eşleşmesini, Cosign imzalarını ve SLSA v1 provenance doğrulamasını başarıyla tamamladı. Production yayını veya onayı yok; registry digest'e bağlı SBOM attestation ve bağımsız doğrulama açık.
- **İşletim (yalnızca tasarım ve sentetik kontroller):** [production hazırlığı](docs/production-readiness.md) · [tedarik zinciri](docs/supply-chain-hardening.md) · [sürüm adayı bütünlüğü](docs/release-candidate-integrity.md) · [yedekleme mimarisi](docs/backup-architecture-proposal.md) · [kurtarma el kitabı](docs/backup-recovery-runbook.md) · [kurtarma tatbikatı](docs/disposable-postgres-recovery-drill.md) · [sağlayıcı kararı](docs/production-provider-decision.md)
- **Tasarım kayıtları:** [mimari](docs/architecture/README.md) · [ADR 0001: modüler monolit](docs/adr/0001-modular-monolith.md) · [doğrulama kaydı](VERIFICATION.md)

### Atıf kütüphanesi ve akademik sağlayıcılar

- **Kalıcı atıf kütüphanesi:** proje bazlı REST API ile [sunucuda doğrulanmış proje atıf kayıtları](docs/persistent-citation-library.md); tarayıcıda kayıtlı kimlikler, başlık/DOI/yazara göre filtreleme ve onaylı silme paneli.
- **Atıf meta verisi (migration 0007):** kaynakla eşleşen yeni Crossref kayıtları, sağlanmışsa yayın türünü, dergiyi, cildi, sayıyı, sayfaları ve makale numarasını saklar. Mevcut kayıtlar değişmez; kalıcı biçimli dışa aktarım beklemededir.
- **Kalıcı atıf dışa aktarımı:** kaydedilmiş en fazla 25 proje kaydı açıkça seçilerek APA 7/Vancouver TXT veya HTML taslakları, BibTeX ya da RIS olarak indirilebilir. Mevcut biçimlendirme stratejileri ve boyutu sınırlı indirmeler yeniden kullanılır. Eksik kayıtlar biçimli dışa aktarımda sessizce atlanmak yerine reddedilir; genel makine formatları kullanılabilir kalır. Gerçek tarayıcı indirmeleri ve kaynakça yöneticisine aktarım kabul testleri beklemededir.
- **Word taslak dışa aktarımı:** kalıcı seçim ve geçici kaynak koleksiyonu için APA 7 ve Vancouver `.docx`. Atıf parçaları ve sıralama yeniden kullanılır; gerçek italik metin, 0,5 inçlik asılı girinti, çift satır aralığı ve Word'ün kendi Vancouver numaralandırması eklenir. Bağımlılık gerektirmeyen, boyutu sınırlı STORE ZIP yalnızca beş sabit OOXML parçası ve kaçışlanmış metin içerir; harici ilişki, makro veya kişisel belge özelliği yoktur. 1–25 kaynak ve 4 MiB paket sınırı vardır; eksik meta veri reddedilir. Otomatik ZIP/OOXML yapı testleri, gerçek Word ve tarayıcı kabulünün ya da atıf stillerine tam uyumun yerini tutmaz.
- **Atıf kütüphanesi kabul kriteri:** sentetik bir loopback HTTP backend'ine karşı gerçek Chromium indirmeleri, bağımsız Python ZIP/XML kontrolleri ve CI'da gerçek PostgreSQL ile eşzamanlı kota regresyon testi. Bunlar gerçek Word'ü, uçtan uca Crossref/OIDC akışını veya herkese açık dağıtıma hazır olmayı belgelemez.
- **Atıf meta verisi revizyon API'si:** korumalı yenileme ve geçmiş uç noktaları, açık revizyon/zaman damgası ön koşulları, atomik arşivleme, yetkinin yeniden kontrolü ve erişim kararı denetimi. Gerçek sağlayıcıyla kabul testi ayrıca gerekir.
- **Revizyon paneli:** kalıcı atıf kütüphanesinde, kimliği doğrulanmış aynı origin'deki gateway üzerinden web meta veri revizyon paneli, açık yenileme ve arşivlenmiş alan karşılaştırmaları bulunur. Revizyon çakışmalarında sayfanın yeniden yüklenmesi gerekir; dışa aktarımlar her zaman güncel kayıtlardan yapılır. Canlı sağlayıcı ve Word/içe aktarıcı kabulü ayrı kriterlerdir.
- **Canlı atıf kabul testi:** korumalı, geçici OIDC staging workflow'unda isteğe bağlı olarak çalıştırılabilir (ayrı bir herkese açık DOI/başlık yapılandırması ve açık onay gerekir). Bkz. [OIDC staging kabulü](docs/oidc-real-provider-e2e.md); normal CI canlı sağlayıcı sonucu değildir.
- **Akademik sağlayıcı yanıtları:** ayarlanabilir ağ süre sınırıyla, boyutu sınırlı akış tabanlı JSON aktarımı kullanılır: Crossref 2 MiB, OpenAlex 4 MiB. Bkz. [OpenAlex yanıt sağlamlaştırması](docs/openalex-response-hardening.md) ve [Crossref yanıt sağlamlaştırması](docs/crossref-response-hardening.md). Canlı sağlayıcı uyumluluğu ayrı bir kabul kriteridir.
- **Gateway yanıt sınırı:** Next.js backend gateway'i JSON tüketimini sınırlar (16 MiB ve 65.536 parça). Kapsam ve dağıtım sınırları için bkz. [gateway yanıt sağlamlaştırması](docs/gateway-response-hardening.md).
- **API tanılama kayıtları:** varsayılan API container'ı, sabit bileşen/önem alanları kullanan ve ham mesaj ya da traceback içermeyen, gizliliği en aza indirilmiş çalışma zamanı tanılaması üretir. Bkz. [API gözlemlenebilirliği](docs/api-observability-foundation.md).
- **API yanıt sınırı:** FastAPI'deki sonlu yanıt çıkış koruması, yanıt başlıklarını iletmeden önce 16 MiB bayt sınırı uygular. Bellek, akış ve değişiklik sınırları için bkz. [API yanıt sağlamlaştırması](docs/api-response-hardening.md).
- **Devre kesiciler:** OpenAlex ve Crossref birbirinden bağımsız, süreç içi devre kesiciler kullanır (art arda 3 hata, 30 saniye bekleme, tek bir yarı açık deneme). Bkz. [akademik sağlayıcı dayanıklılığı](docs/academic-provider-circuit-breakers.md).
- **Bulkhead'ler:** OpenAlex ve Crossref ayrıca birbirinden bağımsız, hızlı başarısız olan bulkhead'ler kullanır (API süreci başına, sağlayıcı başına eşzamanlı dört çağrı). Bkz. [akademik sağlayıcı bulkhead'leri](docs/academic-provider-bulkheads.md).
- **Yük ölçümleri:** sınırlı ve sentetik bir akademik yük ölçümü, gerçek sağlayıcı trafiği olmadan ASGI arama gecikmesi yüzdeliklerini, başarılı ve toplam işlem hacmini, CPU süresini ve bulkhead aşırı yük davranışını raporlar. Bkz. [akademik yük ölçümü](docs/academic-load-baseline.md).
- **Dayanıklılık döngüleri:** tekrarlanan sentetik dayanıklılık döngüleri aşırı yükü, sağlayıcı kesintisini ve toparlanmayı, izlenen Python bellek ayırma noktalarıyla birlikte dener. Varsayılan CI ve isteğe bağlı genişletilmiş senaryolar için bkz. [dayanıklılık döngüleri](docs/academic-resilience-cycles.md).
- **Gerçek HTTP yük testi:** yalıtılmış HTTP/1.1 yük testi; Uvicorn'u, servis token'ı kimlik doğrulamasını ve akademik kapasite korumasını container loopback'i üzerinden sentetik sağlayıcılarla dener. Bkz. [loopback HTTP yük testi](docs/academic-loopback-http-load.md).
- **Uçtan uca depolama yük testi:** geçici [tam yığın depolama yük testi](docs/full-stack-storage-load.md), build edilmiş Next.js ve API imajlarını, gerçek PostgreSQL okuma ve yazmalarını ve BFF üzerinden Redis kota uygulamasını harici sağlayıcı trafiği olmadan dener.
