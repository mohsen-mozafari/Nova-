# NOVA V14 — Architecture Blueprint

## 1. هدف V14

NOVA V14 باید از یک مجموعه ماژول‌های تحقیقاتی و تصمیم‌گیری به یک **research-grade market intelligence platform** تبدیل شود که چهار ویژگی را هم‌زمان تضمین کند:

1. هر تصمیم قابل بازسازی باشد.
2. هر داده منشأ، timestamp و کیفیت قابل ردیابی داشته باشد.
3. مدل و AI نتوانند به‌صورت ناخواسته اطلاعات آینده یا خروجی خود NOVA را ببینند.
4. خروجی نهایی فقط وقتی معتبر باشد که data, model, execution و risk evidence همگی کافی باشند.

V14 بر مبنای V13.1.2 ساخته می‌شود و rewrite کامل نیست.

---

## 2. معماری کلان

```text
                    ┌──────────────────────────────┐
                    │        External Sources      │
                    │                              │
                    │ Nobitex WS/REST              │
                    │ TSE / Fund Provider          │
                    │ Silver Authoritative Feed    │
                    │ Macro / Economic Calendar    │
                    │ News Providers               │
                    │ Global Market Data           │
                    └──────────────┬───────────────┘
                                   │
                                   ▼
                    ┌──────────────────────────────┐
                    │        DATA PLANE             │
                    │                              │
                    │ Raw Event Bus                │
                    │ Immutable Raw Store          │
                    │ PIT Event Store              │
                    │ Data Quality / Provenance    │
                    └──────────────┬───────────────┘
                                   │
                   ┌───────────────┴────────────────┐
                   ▼                                ▼
        ┌─────────────────────┐          ┌─────────────────────┐
        │  FEATURE PLANE      │          │  EVENT INTEL PLANE  │
        │                     │          │                     │
        │ Technical           │          │ News Events         │
        │ Market Structure    │          │ Economic Surprises  │
        │ Microstructure      │          │ Macro Regime        │
        │ Cross-Market        │          │ Entity/Relation     │
        │ Fund/Fair Value     │          │ Source Reliability  │
        │ Regime Features     │          │                     │
        └──────────┬──────────┘          └──────────┬──────────┘
                   └──────────────┬────────────────┘
                                  ▼
                    ┌──────────────────────────────┐
                    │      FEATURE SNAPSHOT         │
                    │ versioned / PIT / hashed     │
                    └──────────────┬───────────────┘
                                   │
                                   ▼
                    ┌──────────────────────────────┐
                    │         MODEL PLANE           │
                    │                              │
                    │ Direction Model              │
                    │ Profitability Model          │
                    │ Volatility Model             │
                    │ Regime Model                 │
                    │ Calibration Layer            │
                    │ Champion / Challenger        │
                    └──────────────┬───────────────┘
                                   │
                     ┌─────────────┴─────────────┐
                     ▼                           ▼
          ┌────────────────────┐      ┌────────────────────────┐
          │   AI PLANE         │      │  RESEARCH PLANE        │
          │                    │      │                        │
          │ Independent Analyst│      │ Walk Forward           │
          │ Critic             │      │ Nested Validation     │
          │ Contrarian         │      │ Purged / Embargo       │
          │ Evidence Validator │      │ Stress / Bootstrap     │
          └──────────┬─────────┘      │ Baseline Tournament    │
                     │                └───────────┬────────────┘
                     └──────────────┬─────────────┘
                                    ▼
                    ┌──────────────────────────────┐
                    │       DECISION PLANE         │
                    │                              │
                    │ Ensemble                    │
                    │ Counterfactuals             │
                    │ Abstention                  │
                    │ Economic EV                 │
                    │ Risk Gate                   │
                    │ Position Sizing             │
                    └──────────────┬───────────────┘
                                   │
                                   ▼
                    ┌──────────────────────────────┐
                    │       DECISION OBJECT        │
                    │ immutable / signed / hashed  │
                    └──────────────┬───────────────┘
                                   │
                    ┌──────────────┴───────────────┐
                    ▼                              ▼
          ┌─────────────────────┐        ┌──────────────────────┐
          │ SHADOW / PAPER      │        │ OUTCOME + LEARNING   │
          │ Execution Simulator │        │ Attribution          │
          │ Slippage/Latency    │        │ Drift                 │
          │ Fill Simulation     │        │ Champion/Challenger   │
          └─────────────────────┘        └───────────┬──────────┘
                                                     │
                                                     ▼
                                          ┌──────────────────────┐
                                          │ MODEL UPDATE CANDIDATE│
                                          │ research-only         │
                                          └──────────────────────┘
```

---

## 3. اصل محوری: Immutable Decision Chain

هر decision باید این زنجیره را داشته باشد:

```text
Raw Events
  -> PIT Snapshot
  -> Feature Snapshot
  -> Model Snapshot
  -> AI Evidence Snapshot
  -> Risk Snapshot
  -> Decision Snapshot
  -> Execution Simulation
  -> Outcome
  -> Attribution
```

هر مرحله باید `snapshot_id` داشته باشد و با hash به مرحله قبلی متصل شود.

حداقل ساختار:

```text
DecisionRecord
- decision_id
- created_at
- as_of
- symbol
- horizon
- decision_mode
- dataset_snapshot_id
- feature_snapshot_id
- model_snapshot_id
- ai_snapshot_id
- risk_snapshot_id
- recommendation
- probability_up
- probability_profitable
- expected_net_return
- abstain_reason
- provenance_hash
```

این object باید immutable باشد.

---

## 4. Data Plane

### 4.1 Source adapters

برای هر provider یک adapter مستقل:

```text
adapters/
  nobitex_rest.py
  nobitex_ws.py
  tse_fund.py
  silver_authoritative.py
  macro.py
  news.py
  global_metals.py
  global_fx.py
  crypto_global.py
```

Adapter فقط مسئول دریافت و نرمال‌سازی اولیه است؛ feature calculation نباید داخل آن باشد.

### 4.2 Canonical Event Schema

همه داده‌ها باید به eventهای canonical تبدیل شوند:

```text
MarketBar
TradeEvent
OrderBookEvent
QuoteEvent
FundNAVEvent
EconomicEvent
NewsEvent
CalendarEvent
```

هر event:

```text
source
provider
instrument
observed_at
received_at
as_of
sequence
payload
quality
provenance
```

### 4.3 Raw store

داده raw هرگز overwrite نمی‌شود.

پیشنهاد:

```text
state/raw/
  provider=...
  date=YYYY-MM-DD/
```

با hash هر object.

### 4.4 PIT store

`point_in_time_store.py` و `pit_event_store.py` حفظ می‌شوند ولی در V14 یک interface مشترک می‌گیرند:

```text
PITRepository
  write(event)
  read_asof(query, as_of)
  snapshot(query, as_of)
```

---

## 5. Market Data Architecture

### 5.1 Nobitex

V14 مسیر اصلی crypto را event-driven می‌کند:

```text
WebSocket trades/orderbook/candles
        ↓
Local sequence validator
        ↓
Orderbook reconstruction
        ↓
Microstructure feature engine
```

REST برای recovery، backfill و reconciliation است نه source اصلی live microstructure.

### 5.2 Dual price / FX

برای BTC و ETH:

```text
USDT price
IRT price
USDT/IRT
synthetic fair IRT
local premium
premium z-score
premium velocity
```

و validation:

```text
cross_market_gap
stale_leg
negative/zero prices
```

### 5.3 Funds / metals

برای عیار و سیلور:

```text
Local fund
Global metal
FX
Fund fair value
Tracking error
Local premium
Liquidity
```

سیلور authoritative provider یک dependency اجباری است و در نبود آن Full Decision باید `INCOMPLETE` شود.

---

## 6. Event Intelligence Plane

`news_intelligence.py` از sentiment-centric به event-centric تبدیل می‌شود.

### 6.1 NewsEvent

```text
NewsEvent
- article_id
- source
- published_at
- retrieved_at
- entities
- event_type
- event_direction
- magnitude
- expected
- actual
- previous
- surprise
- sentiment
- market_impact
- novelty
- source_reliability
```

### 6.2 Economic events

برای CPI/FOMC/NFP/PPI و مشابه:

```text
actual
consensus
previous
surprise
importance
asset_mapping
```

### 6.3 Causal market impact

به‌جای:

```text
keyword -> fixed impact
```

از:

```text
event + direction + surprise + regime -> conditional impact
```

استفاده شود.

---

## 7. Feature Plane

Featureها باید namespace داشته باشند:

```text
technical.*
structure.*
micro.*
cross_market.*
macro.*
news.*
fund.*
regime.*
risk.*
```

هر feature:

```text
feature_name
value
as_of
source_snapshot
version
quality
age
```

### Market Structure Engine

V14 یک موتور مستقل برای:

```text
HH / HL / LH / LL
BOS / CHoCH
support/resistance
liquidity sweep
breakout quality
false breakout
volume profile
```

خواهد داشت.

---

## 8. Regime Plane

Regime فقط یک عدد نباشد.

سه لایه:

```text
macro_regime
market_regime
micro_regime
```

و state transition:

```text
stable
transition
shock
recovery
```

Relationship drift هم باید جدا از feature drift ثبت شود.

---

## 9. Model Plane

V14 حداقل پنج مدل مفهومی مستقل دارد:

```text
DirectionModel
ProfitabilityModel
VolatilityModel
RegimeModel
CalibrationModel
```

### مهم

مدل direction نباید probability سودآوری را تولید کند.

مدل profitability باید net-cost-aware باشد.

خروجی‌ها:

```text
P(up)
P(down)
P(net_profitable | long)
P(net_profitable | exit/short policy)
expected_return
expected_loss
```

---

## 10. Research Plane

### 10.1 Validation hierarchy

```text
Inner Train
  -> Inner Validation
  -> Hyperparameter selection
  -> Model selection

Outer Train
  -> Outer Validation
  -> Locked Test

Final locked test
  -> Never used for iterative development
```

### 10.2 Walk-forward

تمام مدل‌های قابل promotion باید walk-forward باشند.

### 10.3 Purging / embargo

همان PIT logic V13 حفظ می‌شود و به label horizon متصل می‌شود.

### 10.4 Metrics

حداقل:

```text
Brier
LogLoss
ECE
MCE
Calibration slope/intercept
Reliability curve
Hit rate
Precision
Recall
Avg net return
Median net return
Profit factor
Max drawdown
CVaR
Coverage
Abstain rate
```

و همه به تفکیک:

```text
asset
horizon
regime
volatility bucket
liquidity bucket
```

---

## 11. AI Plane

AI دیگر یک second opinion ساده نیست.

### مستقل از NOVA

ورودی AI باید از raw/PIT evidence ساخته شود و recommendation داخلی NOVA را نبیند.

### چهار role

```text
Analyst
Critic
Contrarian
Evidence Validator
```

AI باید بتواند بگوید:

```text
strongest opposing case
missing evidence
possible data inconsistency
what would falsify the decision
```

Gemini یکی از providerهاست، نه یک dependency معماری.

```text
AI Router
 ├─ Gemini
 ├─ Local LLM
 ├─ Compatible Provider
 └─ Disabled
```

---

## 12. Decision Plane

### 12.1 Decision stages

```text
Evidence validation
        ↓
Model health
        ↓
Economic expectancy
        ↓
AI evidence
        ↓
Counterfactual BUY/SELL/HOLD
        ↓
Risk gate
        ↓
Abstention gate
        ↓
Position sizing
```

### 12.2 Abstain

`ABSTAIN` یک action درجه‌یک است:

```text
insufficient_data
model_unhealthy
high_drift
news_uncertain
source_conflict
execution_cost_too_high
model_disagreement
portfolio_risk_too_high
```

---

## 13. Risk / Portfolio Plane

`portfolio_risk_manager.py` باید به هسته تصمیم متصل شود.

### Portfolio state

```text
exposure_by_asset
exposure_by_cluster
correlation
volatility
risk_budget
portfolio_drawdown
```

### Position sizing

```text
expected_edge
confidence
volatility
liquidity
correlation
risk_budget
```

محاسبه size از تصمیم جداست.

---

## 14. Execution Simulation Plane

Execution simulator باید این موارد را مدل کند:

```text
spread
slippage
market impact
latency
partial fill
stale quote
liquidity shock
fees
```

به جای یک cost ثابت، هر تصمیم یک execution scenario داشته باشد.

مثال:

```text
base
stress
shock
```

---

## 15. Learning Plane

یادگیری به چهار حلقه جدا تقسیم شود:

### Outcome learning

آیا تصمیم درست بود؟

### Attribution learning

کدام evidence مسئول خطا/موفقیت بود؟

### Drift learning

آیا distribution یا relationship تغییر کرده؟

### Model learning

آیا challenger واقعاً بهتر از champion است؟

فقط Model Training Job می‌تواند مدل را تغییر دهد. inference هیچ‌وقت خودکار train نمی‌کند.

---

## 16. Repository layout پیشنهادی

```text
nova/
├── domain/
│   ├── contracts.py
│   ├── enums.py
│   ├── events.py
│   ├── decisions.py
│   └── provenance.py
│
├── data/
│   ├── adapters/
│   ├── ingestion/
│   ├── raw_store.py
│   ├── pit_store.py
│   ├── reconciliation.py
│   └── quality.py
│
├── features/
│   ├── technical.py
│   ├── structure.py
│   ├── microstructure.py
│   ├── cross_market.py
│   ├── macro.py
│   ├── news.py
│   ├── fund.py
│   ├── regime.py
│   └── snapshot.py
│
├── models/
│   ├── direction.py
│   ├── profitability.py
│   ├── volatility.py
│   ├── regime.py
│   ├── calibration.py
│   ├── registry.py
│   └── serving.py
│
├── research/
│   ├── walk_forward.py
│   ├── nested_cv.py
│   ├── purged_cv.py
│   ├── benchmarks.py
│   ├── stress.py
│   ├── bootstrap.py
│   └── governance.py
│
├── ai/
│   ├── router.py
│   ├── analyst.py
│   ├── critic.py
│   ├── contrarian.py
│   └── validator.py
│
├── decision/
│   ├── evidence.py
│   ├── ensemble.py
│   ├── counterfactual.py
│   ├── abstention.py
│   ├── risk_gate.py
│   └── position_sizing.py
│
├── execution/
│   ├── simulator.py
│   ├── costs.py
│   ├── slippage.py
│   └── fills.py
│
├── learning/
│   ├── outcomes.py
│   ├── attribution.py
│   ├── drift.py
│   ├── source_trust.py
│   └── promotion.py
│
├── runtime/
│   ├── config.py
│   ├── modes.py
│   └── health.py
│
└── apps/
    ├── research.py
    ├── shadow.py
    └── paper.py
```

این layout باید تدریجی باشد؛ فایل‌های V13 تا زمان انتقال کامل حذف نشوند.

---

## 17. Contractهای حیاتی V14

### MarketSnapshot

```text
snapshot_id
as_of
instrument
quotes
orderbook
volume
quality
provenance
```

### FeatureSnapshot

```text
snapshot_id
feature_schema_version
as_of
features
quality
provenance
```

### ModelSnapshot

```text
model_id
version
training_dataset_id
feature_schema_id
code_version
calibration_report
health
```

### AISnapshot

```text
provider
model
prompt_version
input_hash
output
confidence
independence_contract
```

### DecisionSnapshot

```text
decision_id
all upstream snapshot ids
recommendation
probabilities
expected return
risk
sizing
abstain_reason
```

---

## 18. Runtime modes

چهار mode حفظ شود ولی semantic آن‌ها سخت‌تر شود:

```text
research
shadow
paper
production
```

`production` تا زمانی که live execution architecture واقعاً ساخته نشده باشد باید غیرقابل‌استفاده باقی بماند.

---

## 19. Health model

NOVA V14 باید قبل از هر تصمیم یک HealthVector داشته باشد:

```text
DataHealth
ModelHealth
CalibrationHealth
NewsHealth
AIHealth
ExecutionHealth
RiskHealth
PortfolioHealth
```

و:

```text
FULLY_VALID
PARTIALLY_VALID
ABSTAIN
```

این وضعیت باید در output قابل مشاهده باشد.

---

## 20. Migration strategy از V13.1.2

### Phase 1 — Contracts

اول این‌ها ساخته شوند:

```text
domain/contracts.py
domain/events.py
domain/decisions.py
domain/provenance.py
```

بدون تغییر رفتار اقتصادی.

### Phase 2 — Data plane

V13 providerها wrap شوند:

```text
old provider -> adapter -> canonical event
```

### Phase 3 — Feature snapshots

`feature_store.py` به contract جدید مهاجرت کند.

### Phase 4 — Model service

`model_service.py` و `model_registry.py` روی ModelSnapshot کار کنند.

### Phase 5 — Decision isolation

`decision_engine.py` به orchestration layer تبدیل شود و محاسبات داخل آن به subsystemها منتقل شوند.

### Phase 6 — AI separation

AI از decision engine جدا و به AI Plane منتقل شود.

### Phase 7 — Research governance

nested walk-forward + locked tests + promotion policy.

### Phase 8 — Portfolio/execution

risk manager و execution simulator وارد decision contract شوند.

### Phase 9 — Learning

journal فعلی به OutcomeStore + AttributionStore تبدیل شود.

### Phase 10 — Cutover

فقط بعد از parity test، مسیر قدیمی حذف شود.

---

## 21. چیزهایی که در V14 عمداً انجام نمی‌شوند

- بازنویسی کامل کل repository
- مهاجرت فوری به deep learning
- live auto-trading
- self-modifying inference
- استفاده از خبر زنده در backtest
- providerهای ناشناخته به‌عنوان fallback اقتصادی
- probability ادعایی بدون calibration evidence

---

## 22. Definition of Done برای V14

V14 زمانی Research-Ready محسوب می‌شود که:

1. تمام decisionها reproducible باشند.
2. هر feature provenance داشته باشد.
3. historical replay کاملاً PIT-safe باشد.
4. model selection از locked test جدا باشد.
5. AI استقلال داده‌ای داشته باشد.
6. execution cost قابل stress باشد.
7. portfolio risk وارد تصمیم شود.
8. abstention رسمی باشد.
9. outcome attribution وجود داشته باشد.
10. champion/challenger فقط با OOS evidence promotion شوند.

V14 زمانی Profitability-Ready محسوب نمی‌شود مگر اینکه همین architecture با داده واقعی، کارمزد/اسلیپیج/عمق واقعی و out-of-sample evidence، به‌طور مستقل edge پایدار نشان دهد.
