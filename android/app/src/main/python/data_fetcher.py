"""
data_fetcher.py
دریافت داده OHLCV از بازارهای مختلف:
- سهام / فارکس: از طریق yfinance
- کریپتو: Binance public REST API (بدون وابستگی CCXT در Android)
- نوبیتکس: مستقیم از endpoint های عمومی (public) خودش

توجه: این کتابخانه‌ها روی سیستم فعلی نصب نیستند و نیاز به اینترنت دارند.
قبل از اجرا روی سیستم خودت این دستور را بزن:
    pip install yfinance ccxt pandas numpy --break-system-packages

اگر فقط می‌خواهی موتور استراتژی/بک‌تست را تست کنی بدون اینترنت،
از generate_synthetic_data() در همین فایل استفاده کن.

درباره‌ی نوبیتکس: چون این پروژه هیچ مسیر معامله‌ی زنده با پول واقعی ندارد
(نگاه کن به bot.py)، هیچ‌جای این فایل به کلید API خصوصی/محرمانه‌ی نوبیتکس
نیاز ندارد. همه‌ی توابع fetch_nobitex* فقط از endpoint های عمومی (public)
نوبیتکس استفاده می‌کنند که بدون هیچ احراز هویتی در دسترس‌اند:
    - fetch_nobitex            -> کندل‌های OHLCV تاریخی (/market/udf/history/)
    - fetch_nobitex_orderbook  -> عمق بازار لحظه‌ای (/v3/orderbook/{symbol})
    - fetch_nobitex_stats      -> آمار ۲۴ ساعته قیمت/حجم (/market/stats)
    - fetch_nobitex_trades     -> آخرین معاملات انجام‌شده (/v2/trades/{symbol})
"""

import pandas as pd
import numpy as np
import requests
import time as _time
from io import StringIO

from http_utils import get_with_retry
from data_integrity import annotate_candles, tolerance_for_timeframe, max_data_age_seconds, RawMarketDataRecorder
from provider_runtime import ProviderRuntime
_NOBITEX_RUNTIME = ProviderRuntime(min_interval=0.05, max_requests=280, window_seconds=60, failure_threshold=5, cooldown_seconds=20)


def fetch_stock_or_forex(symbol: str, period: str = "1y", interval: str = "1d") -> pd.DataFrame:
    """
    دریافت داده سهام یا فارکس با yfinance.
    symbol مثال‌ها: 'AAPL', 'EURUSD=X', 'BTC-USD'
    interval مثال‌ها: '1m','5m','15m','1h','1d'
    """
    try:
        import yfinance as yf
    except ImportError:
        raise ImportError("yfinance نصب نیست. اجرا کن: pip install yfinance --break-system-packages")

    try:
        raw = yf.download(
            symbol, period=period, interval=interval, progress=False,
            auto_adjust=False, multi_level_index=False,
        )
    except TypeError:
        raw = yf.download(symbol, period=period, interval=interval, progress=False)
    if raw is None or raw.empty:
        raise ValueError(f"داده‌ای برای {symbol} پیدا نشد")

    df = raw.copy()
    if isinstance(df.columns, pd.MultiIndex):
        price_fields = {"open", "high", "low", "close", "volume"}
        flattened = []
        for column in df.columns:
            parts = [
                str(part).strip().lower().replace(" ", "_")
                for part in (column if isinstance(column, tuple) else (column,))
                if str(part).strip()
            ]
            flattened.append(next((part for part in parts if part in price_fields), parts[0] if parts else ""))
        df.columns = flattened

    df = df.reset_index()
    df.columns = [str(column).strip().lower().replace(" ", "_") for column in df.columns]
    aliases = {"datetime": "date", "timestamp": "date", "index": "date"}
    df = df.rename(columns={key: value for key, value in aliases.items() if key in df.columns and value not in df.columns})
    if "date" not in df.columns:
        raise ValueError(f"ستون تاریخ در پاسخ Yahoo Finance برای {symbol} موجود نیست: {list(df.columns)}")
    required = ["date", "open", "high", "low", "close", "volume"]
    missing = [column for column in required if column not in df.columns]
    if missing:
        raise ValueError(f"ستون‌های OHLCV در پاسخ Yahoo Finance برای {symbol} ناقص‌اند: {missing}")
    return df[required].dropna(subset=["date", "open", "high", "low", "close"]).reset_index(drop=True)


def fetch_crypto(symbol: str = "BTC/USDT", exchange_id: str = "binance",
                  timeframe: str = "1h", limit: int = 1000) -> pd.DataFrame:
    """
    دریافت کندل‌های عمومی اسپات از Binance بدون CCXT.
    این پیاده‌سازی برای Android از REST و requests استفاده می‌کند تا
    به وابستگی‌های async مانند aiodns/pycares نیاز نداشته باشد.
    symbol مثال: 'BTC/USDT' یا 'ETHUSDT'
    """
    exchange_key = (exchange_id or "binance").strip().lower()
    hosts = {
        "binance": "https://api.binance.com",
        "binanceus": "https://api.binance.us",
    }
    if exchange_key not in hosts:
        raise ValueError(
            f"Android crypto adapter does not support exchange '{exchange_id}'. "
            "Use Binance or the dedicated Nobitex data path."
        )

    pair = (symbol or "").strip().upper()
    if ":" in pair:
        raise ValueError("Only spot symbols are supported by the Android Binance adapter.")
    pair = pair.replace("/", "").replace("-", "")
    if not pair or not pair.isalnum():
        raise ValueError(f"Invalid crypto symbol: {symbol!r}")

    allowed_timeframes = {
        "1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h",
        "8h", "12h", "1d", "3d", "1w", "1M",
    }
    if timeframe not in allowed_timeframes:
        raise ValueError(f"Unsupported Binance timeframe: {timeframe!r}")

    try:
        row_limit = max(1, min(1000, int(limit)))
    except (TypeError, ValueError):
        raise ValueError(f"Invalid candle limit: {limit!r}") from None

    response = requests.get(
        f"{hosts[exchange_key]}/api/v3/klines",
        params={"symbol": pair, "interval": timeframe, "limit": row_limit},
        timeout=20,
    )
    response.raise_for_status()
    payload = response.json()
    if isinstance(payload, dict):
        message = payload.get("msg") or payload.get("message") or "Unknown provider error"
        raise ValueError(f"Binance returned an error: {message}")
    if not isinstance(payload, list) or not payload:
        raise ValueError(f"No crypto candles returned for {pair}")

    rows = []
    for candle in payload:
        if not isinstance(candle, (list, tuple)) or len(candle) < 6:
            raise ValueError("Binance returned a malformed kline row")
        rows.append((
            int(candle[0]), float(candle[1]), float(candle[2]),
            float(candle[3]), float(candle[4]), float(candle[5]),
        ))

    df = pd.DataFrame(
        rows, columns=["timestamp", "open", "high", "low", "close", "volume"]
    )
    df["date"] = pd.to_datetime(df.pop("timestamp"), unit="ms", utc=True)
    return df[["date", "open", "high", "low", "close", "volume"]]


def _nobitex_chunk_days(resolution: str, requested_days: int) -> int:
    """Choose the largest conservative request window under Nobitex's 500-bar cap.

    The history adapter enforces a hard 499-bar ceiling itself. This outer
    chunk size prevents needless 7-day requests: hourly history can use 20-day
    windows (480 bars), while daily data can often be fetched in one request.
    """
    requested = int(requested_days)
    if requested <= 0:
        raise ValueError("requested_days must be positive")
    from historical_data_engine import _resolution_seconds
    interval_seconds = _resolution_seconds(str(resolution))
    safe_days = max(1, int((480 * interval_seconds) // 86400))
    return min(requested, safe_days)


def fetch_nobitex(symbol: str = "BTCUSDT", resolution: str = "60", days_back: int = 180,
                   to_toman: bool = True) -> pd.DataFrame:
    """
    دریافت داده OHLC از صرافی نوبیتکس (endpoint سازگار با TradingView UDF).

    symbol: نماد نوبیتکس. دو نوع اصلی وجود دارد:
        - نمادهای *IRT مثل 'BTCIRT', 'ETHIRT'  -> قیمت بر حسب ریال/تومان
        - نمادهای *USDT مثل 'BTCUSDT', 'ETHUSDT' -> قیمت بر حسب تتر (دلار)
      این دو نوع را با هم مقایسه مستقیم نکن چون واحدشون فرق داره؛ برای بک‌تست از
      درصد تغییرات استفاده می‌کنیم که واحد اهمیتی نداره.

    resolution: بازه کندل به دقیقه، مثل '1','5','15','60','240','D'

    to_toman: نوبیتکس داخلی قیمت‌های IRT را به ریال برمی‌گرداند. طبق مستندات،
        قیمت نمایشی سایت (تومان) = ریال / 10. اگر symbol به IRT ختم شود و
        to_toman=True باشد، مقادیر قیمتی بر 10 تقسیم می‌شوند تا هم‌ارز تومان شوند.
        برای نمادهای USDT این پارامتر بی‌اثر است.
    """
    if int(days_back) <= 0:
        raise ValueError("days_back must be positive")
    symbol = symbol.replace("/", "").upper()

    # Route all long-history requests through the bounded historical acquisition
    # engine. This prevents the common failure where a nominal 180-day request
    # returns only the provider's first page and the caller mistakes it for full history.
    from historical_data_engine import fetch_nobitex_range
    end_ts = pd.Timestamp.now(tz="UTC")
    start_ts = end_ts - pd.Timedelta(days=int(days_back))
    df = fetch_nobitex_range(
        symbol, start_ts, end_ts, resolution=str(resolution),
        to_toman=to_toman, chunk_days=_nobitex_chunk_days(str(resolution), int(days_back)),
        request_timeout=15, max_retries=3, resume=False, sleep_seconds=0.0,
    )
    if df is None or df.empty:
        raise ValueError(f"نوبیتکس داده‌ای برنگرداند برای {symbol}")

    try:
        from historical_data_engine import _resolution_seconds
        expected_rows = max(1, int((end_ts - start_ts).total_seconds() // _resolution_seconds(str(resolution))))
        coverage = min(1.0, float(len(df)) / float(expected_rows))
    except Exception:
        expected_rows, coverage = None, None
    if coverage is not None and coverage < 0.90:
        raise ValueError(
            f"Nobitex history coverage too low for {symbol}: received={len(df)}, "
            f"expected≈{expected_rows}, coverage={coverage:.1%}"
        )
    from data_contract import instrument_id
    normalized_symbol = symbol.replace("/", "").upper()
    quote = "IRT" if normalized_symbol.endswith("IRT") else "USDT" if normalized_symbol.endswith("USDT") else None
    df.attrs["instrument_id"] = instrument_id(normalized_symbol[:-3] if quote else normalized_symbol, "NOBITEX", quote)
    df.attrs["price_unit"] = "IRT_TOMAN" if quote == "IRT" and to_toman else quote
    df.attrs.update({
        "requested_days_back": int(days_back),
        "expected_rows": expected_rows,
        "coverage_ratio": coverage,
        "source": "nobitex_udf_bounded",
    })

    # Explicit candle state prevents partially formed candles from entering
    # research/live inference accidentally. Keep the raw payload opt-in and
    # immutable for later replay/audit.
    df = annotate_candles(df, timeframe=resolution)
    try:
        from runtime_config import RAW_MARKET_DATA_DIR, RAW_MARKET_DATA_ENABLED
        if RAW_MARKET_DATA_ENABLED:
            RawMarketDataRecorder(RAW_MARKET_DATA_DIR).append(
                source="nobitex_udf_bounded", symbol=symbol,
                payload={
                    "requested_days_back": int(days_back),
                    "resolution": str(resolution),
                    "coverage_ratio": coverage,
                    "rows": df.to_dict("records"),
                },
                received_at=pd.Timestamp.now(tz="UTC"),
            )
    except Exception:
        # Recording must never turn a valid public-data fetch into a fabricated
        # or silently substituted market value. It is best-effort only.
        pass
    return df


def fetch_market_data(market: str, symbol: str, **kwargs) -> pd.DataFrame:
    """Unified market-data router used by paper trading.

    ``nobitex`` explicitly uses Nobitex public candles; it never silently
    falls back to Binance.
    """
    market = (market or "").lower()
    if market == "nobitex":
        return fetch_nobitex(
            symbol.replace("/", "").upper(),
            resolution=kwargs.get("resolution", "60"),
            days_back=kwargs.get("days_back", 180),
            to_toman=kwargs.get("to_toman", True),
        )
    if market == "crypto":
        return fetch_crypto(
            symbol, exchange_id=kwargs.get("exchange_id", "binance"),
            timeframe=kwargs.get("timeframe", "1h"), limit=kwargs.get("limit", 1000),
        )
    return fetch_stock_or_forex(
        symbol, period=kwargs.get("period", "6mo"), interval=kwargs.get("interval", "1d")
    )


def _distance_weighted_imbalance(bids, asks, mid_price, max_bps=None):
    """
    عدم‌تعادل خرید/فروش با وزن‌دهی بر اساس فاصله تا mid_price (بر حسب bps).
    سفارش‌های نزدیک به قیمت لحظه‌ای وزن نزدیک به ۱ می‌گیرند، سفارش‌های دور
    (که احتمال اجرا شدنشان در آینده نزدیک کمتر است) وزن نمایی کمتری می‌گیرند.
    اگه max_bps بدی، فقط سطوحی که فاصله‌شون از mid_price کمتر از این مقدار
    (بر حسب basis points) است در نظر گرفته می‌شوند (OBI_Nbps).
    """
    if mid_price <= 0:
        return 0.0, 0.0, 0.0

    def weighted_sum(levels):
        total = 0.0
        for price, amount in levels:
            distance_bps = abs(price - mid_price) / mid_price * 10000
            if max_bps is not None and distance_bps > max_bps:
                continue
            # وزن نمایی: در فاصله صفر وزن=1، هر ۵۰bps فاصله وزن رو نصف می‌کنه
            weight = 0.5 ** (distance_bps / 50.0)
            total += amount * weight
        return total

    weighted_bid = weighted_sum(bids)
    weighted_ask = weighted_sum(asks)
    total = weighted_bid + weighted_ask
    imbalance = (weighted_bid - weighted_ask) / total if total > 0 else 0.0
    return imbalance, weighted_bid, weighted_ask


def fetch_nobitex_orderbook(symbol: str = "BTCUSDT") -> dict:
    """
    دریافت عمق بازار (order book) لحظه‌ای از نوبیتکس - endpoint عمومی، بدون نیاز
    به کلید API یا هیچ نوع احراز هویت.

    خروجی خام نوبیتکس (لیست [price, amount] برای هر سطح) را به یک دیکشنری
    خلاصه و قابل‌استفاده تبدیل می‌کند: بهترین قیمت خرید/فروش، اسپرد، و چند نسخه
    از عدم‌تعادل حجمی خرید/فروش (order book imbalance).

    ⚠️ اصلاح (بررسی خارجی #7): قبلاً `imbalance` فقط sum ساده و هم‌وزن کل عمق
    بازار بود - یعنی یک سفارش خیلی دور از قیمت به‌اندازه یک سفارش نزدیک قیمت
    اثر می‌گذاشت، در حالی که سفارش دور احتمال اجرا شدنش در آینده نزدیک خیلی
    کمتره. الان علاوه بر `imbalance` خام (سازگاری با کد قدیمی)، این‌ها هم
    محاسبه می‌شن:
        - imbalance_5bps / imbalance_10bps / imbalance_25bps: فقط سطوح داخل
          همون فاصله (bps) از mid_price
        - imbalance_distance_weighted: تمام سطوح، ولی با وزن نمایی بر اساس
          فاصله از mid_price (نه فقط قطع‌شده در یک آستانه)

    symbol: نماد نوبیتکس مثل 'BTCUSDT', 'BTCIRT', 'ETHUSDT'
    """
    url = f"https://apiv2.nobitex.ir/v3/orderbook/{symbol}"
    resp = _NOBITEX_RUNTIME.call(
        "nobitex_orderbook", lambda: get_with_retry(url, timeout=15)
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("status") != "ok":
        raise ValueError(
            f"نوبیتکس عمق بازار را برنگرداند برای {symbol}: {data.get('status')}"
        )
    bids=[(float(p),float(a)) for p,a in data.get("bids",[])]
    asks=[(float(p),float(a)) for p,a in data.get("asks",[])]

    best_bid = max((p for p, _ in bids), default=None)
    best_ask = min((p for p, _ in asks), default=None)
    spread_pct = None
    if best_bid and best_ask and best_bid > 0:
        spread_pct = (best_ask - best_bid) / best_bid * 100

    bid_volume = sum(a for _, a in bids)
    ask_volume = sum(a for _, a in asks)
    total_volume = bid_volume + ask_volume
    # +1 یعنی فشار خرید کاملاً غالب، -1 یعنی فشار فروش کاملاً غالب (خام، هم‌وزن - نگه‌داشته‌شده برای سازگاری)
    imbalance = (bid_volume - ask_volume) / total_volume if total_volume > 0 else 0.0

    mid_price = (best_bid + best_ask) / 2 if (best_bid and best_ask) else (best_bid or best_ask or 0.0)
    imbalance_5bps, _, _ = _distance_weighted_imbalance(bids, asks, mid_price, max_bps=5)
    imbalance_10bps, _, _ = _distance_weighted_imbalance(bids, asks, mid_price, max_bps=10)
    imbalance_25bps, _, _ = _distance_weighted_imbalance(bids, asks, mid_price, max_bps=25)
    imbalance_distance_weighted, _, _ = _distance_weighted_imbalance(bids, asks, mid_price, max_bps=None)

    return {
        "symbol": symbol,
        "best_bid": best_bid, "best_ask": best_ask, "spread_pct": spread_pct,
        "bid_volume": bid_volume, "ask_volume": ask_volume, "imbalance": imbalance,
        "imbalance_5bps": imbalance_5bps, "imbalance_10bps": imbalance_10bps,
        "imbalance_25bps": imbalance_25bps, "imbalance_distance_weighted": imbalance_distance_weighted,
        "mid_price": mid_price,
        "bids": bids, "asks": asks,
    }


def fetch_nobitex_orderbook_rolling(symbol: str = "BTCUSDT", snapshots: int = 3,
                                     delay_seconds: float = 2.0, sleep_fn=None) -> dict:
    """
    ⚠️ اصلاح (بررسی خارجی #8): یک snapshot منفرد عمق بازار می‌تواند noise لحظه‌ای
    باشد (مثلاً یک سفارش بزرگ که همین الان ثبت/لغو شده). این تابع چند snapshot
    پشت سر هم می‌گیرد (با فاصله delay_seconds ثانیه) و میانگین/میانه‌ی
    imbalance را برمی‌گرداند - سیگنال پایدارتری نسبت به یک snapshot تنها.

    خروجی شامل تک‌تک snapshotها هم هست (کلید 'snapshots') تا در صورت نیاز
    بتوان پراکندگی/نوسان بین آن‌ها را هم بررسی کرد.
    """
    import time as _time
    sleep_fn = sleep_fn or _time.sleep

    snaps = []
    for i in range(max(1, snapshots)):
        snaps.append(fetch_nobitex_orderbook(symbol))
        if i < snapshots - 1:
            sleep_fn(delay_seconds)

    def _avg(key):
        vals = [s[key] for s in snaps if s.get(key) is not None]
        return float(np.mean(vals)) if vals else None

    def _median(key):
        vals = [s[key] for s in snaps if s.get(key) is not None]
        return float(np.median(vals)) if vals else None

    return {
        "symbol": symbol,
        "snapshot_count": len(snaps),
        "imbalance_mean": _avg("imbalance"),
        "imbalance_median": _median("imbalance"),
        "imbalance_distance_weighted_mean": _avg("imbalance_distance_weighted"),
        "spread_pct_mean": _avg("spread_pct"),
        "latest": snaps[-1] if snaps else None,
        "snapshots": snaps,
    }


def estimate_available_depth(orderbook: dict, side: str, max_slippage_bps: float = 50.0) -> float:
    """
    ⚠️ اصلاح (بررسی خارجی #13): حجم واقعاً قابل‌اجرا در بازار تا سقف مشخصی از
    اسلیپیج قیمتی (max_slippage_bps نسبت به mid_price) را برمی‌گرداند - برای
    اینکه position sizing بتواند بپرسد «آیا این حجم واقعاً در بازار قابل‌اجراست؟»
    نه فقط «آیا سرمایه/ریسک کافی برای این حجم هست؟».

    side='long' یعنی می‌خواهیم بخریم -> از سمت asks عمق را می‌سنجیم.
    side='short' یعنی می‌خواهیم بفروشیم -> از سمت bids عمق را می‌سنجیم.
    """
    mid_price = orderbook.get("mid_price") or 0.0
    if mid_price <= 0:
        return 0.0

    levels = orderbook.get("asks", []) if side == "long" else orderbook.get("bids", [])
    available = 0.0
    for price, amount in levels:
        # فرض نمی‌کنیم levels لزوماً به‌ترتیب فاصله مرتب‌اند (حتی اگه معمولاً
        # نوبیتکس این‌طور برمی‌گردونه) - پس با continue فیلتر می‌کنیم، نه break،
        # تا اگه ترتیب تضمین‌شده نبود هم نتیجه درست بمونه.
        distance_bps = abs(price - mid_price) / mid_price * 10000
        if distance_bps > max_slippage_bps:
            continue
        available += amount
    return available


def fetch_crypto_ticker(symbol: str = "BTC/USDT", exchange_id: str = "binance") -> dict:
    """Fetch the latest public trade and use that trade's event timestamp."""
    exchange_key = (exchange_id or "binance").strip().lower()
    hosts = {
        "binance": "https://data-api.binance.vision",
        "binanceus": "https://api.binance.us",
    }
    if exchange_key not in hosts:
        raise ValueError(f"Unsupported spot ticker exchange: {exchange_id}")
    pair = (symbol or "").strip().upper().replace("/", "").replace("-", "")
    if not pair or not pair.isalnum():
        raise ValueError(f"Invalid spot ticker symbol: {symbol!r}")

    response = requests.get(
        f"{hosts[exchange_key]}/api/v3/trades",
        params={"symbol": pair, "limit": 1},
        timeout=12,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, list) or not payload:
        raise ValueError(f"{exchange_key} returned no recent trades for {pair}")

    valid_trades = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        try:
            price = float(item.get("price") or 0.0)
            trade_time_ms = int(item.get("time") or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        if price > 0 and trade_time_ms > 0:
            valid_trades.append((trade_time_ms, price))
    if not valid_trades:
        raise ValueError(f"{exchange_key} returned no valid timestamped trade for {pair}")

    # Binance documents recent trades in chronological order; max() also
    # protects us if a compatible provider returns the list unsorted.
    trade_time_ms, price = max(valid_trades, key=lambda row: row[0])
    last_trade_at = pd.to_datetime(trade_time_ms, unit="ms", utc=True).isoformat()
    return {
        "symbol": pair,
        "price": price,
        "provider": exchange_key.title() + " public recent trades",
        "updated_at": last_trade_at,
        "last_trade_at": last_trade_at,
        "timestamp_source": "GET /api/v3/trades.time",
        "unit": "USDT" if pair.endswith("USDT") else "quote",
    }


def fetch_nobitex_stats(src_currency: str = "btc", dst_currency: str = "usdt") -> dict:
    """
    آمار لحظه‌ای بازار از نوبیتکس (endpoint عمومی /market/stats): آخرین قیمت،
    بیشترین/کمترین قیمت ۲۴ ساعت، درصد تغییر ۲۴ ساعت، حجم معاملات ۲۴ ساعت
    (هم بر حسب ارز مبدأ و هم مقصد). بدون نیاز به کلید API.

    src_currency/dst_currency با حروف کوچک، مثل 'btc'/'usdt' یا 'btc'/'rls'
    """
    # Official current API documentation uses apiv2.nobitex.ir for the
    # public /market/stats endpoint. This endpoint is keyless and GET-only.
    url = "https://apiv2.nobitex.ir/market/stats"
    payload = {"srcCurrency": src_currency, "dstCurrency": dst_currency}
    headers = {
        "Accept": "application/json",
        "User-Agent": "TraderBot/NOVA-15.10.0",
    }
    resp = get_with_retry(url, params=payload, headers=headers, timeout=15)
    resp.raise_for_status()
    data = resp.json()

    if data.get("status") != "ok":
        raise ValueError(f"نوبیتکس آمار بازار را برنگرداند برای {src_currency}-{dst_currency} (status: {data.get('status')})")

    key = f"{src_currency}-{dst_currency}"
    stats = data.get("stats", {}).get(key)
    if stats is None:
        raise ValueError(f"جفت‌ارز {key} در پاسخ نوبیتکس پیدا نشد")

    return {
        "pair": key,
        "latest_price": float(stats.get("latest", 0)),
        "day_low": float(stats.get("dayLow", 0)),
        "day_high": float(stats.get("dayHigh", 0)),
        "day_change_pct": float(stats.get("dayChange", 0)),
        "volume_src": float(stats.get("volumeSrc", 0)),
        "volume_dst": float(stats.get("volumeDst", 0)),
    }


def fetch_nobitex_trades(symbol: str = "BTCUSDT") -> dict:
    """
    Recent public Nobitex trades. Provider payloads have used both amount and
    volume/quantity field names; missing size must never prevent timestamp
    extraction because trade freshness is independent of volume aggregation.
    """
    url = f"https://apiv2.nobitex.ir/v2/trades/{symbol}"
    resp = get_with_retry(url, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    if data.get("status") != "ok":
        raise ValueError(f"نوبیتکس معاملات اخیر را برنگرداند برای {symbol} (status: {data.get('status')})")

    trades = data.get("trades", [])
    buy_volume = 0.0
    sell_volume = 0.0
    trade_timestamps_ms = []
    trade_prices = []
    for trade in trades:
        if not isinstance(trade, dict):
            continue
        raw_amount = next(
            (trade.get(key) for key in ("amount", "volume", "quantity", "qty", "vol")
             if trade.get(key) not in (None, "")),
            0.0,
        )
        try:
            amount = max(0.0, float(raw_amount or 0.0))
        except (TypeError, ValueError, OverflowError):
            amount = 0.0
        side = str(trade.get("type") or trade.get("side") or "").strip().lower()
        if side in {"buy", "bid", "b"}:
            buy_volume += amount
        elif side in {"sell", "ask", "s"}:
            sell_volume += amount

        raw_time = next(
            (trade.get(key) for key in ("time", "timestamp", "createdAt", "created_at")
             if trade.get(key) not in (None, "")),
            None,
        )
        if raw_time is None:
            continue
        stamp = pd.NaT
        try:
            numeric_time = float(raw_time)
            if numeric_time > 0:
                unit = "us" if numeric_time >= 100_000_000_000_000 else (
                    "ms" if numeric_time >= 100_000_000_000 else "s"
                )
                stamp = pd.to_datetime(numeric_time, unit=unit, utc=True, errors="coerce")
        except (TypeError, ValueError, OverflowError):
            stamp = pd.to_datetime(raw_time, utc=True, errors="coerce")
        if pd.notna(stamp):
            stamp_ms = int(stamp.value // 1_000_000)
            trade_timestamps_ms.append(stamp_ms)
            raw_price = next(
                (trade.get(key) for key in ("price", "rate", "p")
                 if trade.get(key) not in (None, "")),
                None,
            )
            try:
                trade_price = float(raw_price)
            except (TypeError, ValueError, OverflowError):
                trade_price = 0.0
            if trade_price > 0:
                trade_prices.append((stamp_ms, trade_price))

    total_volume = buy_volume + sell_volume
    buy_ratio = buy_volume / total_volume if total_volume > 0 else 0.5
    latest_trade_time_ms = max(trade_timestamps_ms) if trade_timestamps_ms else None
    latest_trade_price = (
        max(trade_prices, key=lambda row: row[0])[1]
        if trade_prices else None
    )
    last_trade_at = (
        pd.to_datetime(latest_trade_time_ms, unit="ms", utc=True).isoformat()
        if latest_trade_time_ms is not None else None
    )
    return {
        "symbol": symbol,
        "trade_count": len(trades),
        "buy_volume": buy_volume,
        "sell_volume": sell_volume,
        "buy_ratio": buy_ratio,
        "last_trade_at": last_trade_at,
        "latest_trade_time_ms": latest_trade_time_ms,
        "latest_trade_price": latest_trade_price,
        "trades": trades,
    }


def fetch_nobitex_dual_quote(asset: str = "BTC", resolution: str = "60", days_back: int = 180) -> dict:
    asset=asset.upper().replace("/","")
    if asset not in {"BTC","ETH"}: raise ValueError("dual quote فقط برای BTC و ETH پشتیبانی می‌شود")
    return {f"{asset}USDT": fetch_nobitex(f"{asset}USDT",resolution=resolution,days_back=days_back,to_toman=False), f"{asset}IRT": fetch_nobitex(f"{asset}IRT",resolution=resolution,days_back=days_back,to_toman=True)}

_DUAL_CACHE = {}

def fetch_nobitex_dual_watchlist(resolution: str = "60", days_back: int = 180, *, cache_seconds: float = 20.0) -> dict:
    """Fetch BTC/ETH dual quotes + USDTIRT with a short live cache.

    The paper loop can poll every 30-60 seconds; without a cache one decision
    could issue five historical HTTP requests per symbol every cycle.  The cache
    is intentionally short and disabled by passing cache_seconds<=0.
    """
    key=(str(resolution),int(days_back))
    now=_time.monotonic()
    cached=_DUAL_CACHE.get(key)
    if cache_seconds>0 and cached and now-cached[0] < float(cache_seconds):
        return {k:v.copy() for k,v in cached[1].items()}
    payload={**fetch_nobitex_dual_quote("BTC",resolution,days_back), **fetch_nobitex_dual_quote("ETH",resolution,days_back), "USDTIRT": fetch_nobitex("USDTIRT",resolution=resolution,days_back=days_back,to_toman=True)}
    _DUAL_CACHE[key]=(now,payload)
    return {k:v.copy() for k,v in payload.items()}

def build_cross_market_features(market_data: dict, *, timeframe: str | int | None = "60") -> pd.DataFrame:
    """Build point-in-time dual-quote features with row-level coherence.

    Each output row retains the timestamp actually used for BTC/ETH local quote,
    USDT quote and USDT/IRT FX. Future matches are impossible because alignment is
    strictly backward. The allowable age is derived from the requested timeframe
    instead of a blanket two-day tolerance.
    """
    required={"BTCUSDT","BTCIRT","ETHUSDT","ETHIRT","USDTIRT"}; missing=sorted(required-set(market_data))
    if missing: raise ValueError(f"برای cross-market features داده‌های زیر کم است: {missing}")
    try:
        from runtime_config import CROSS_MARKET_MAX_AGE_MULTIPLIER
    except Exception:
        CROSS_MARKET_MAX_AGE_MULTIPLIER = 1.5
    tol = tolerance_for_timeframe(timeframe, multiplier=CROSS_MARKET_MAX_AGE_MULTIPLIER)
    aligned=align_time_series({k:market_data[k][["date","close"]].copy() for k in required}, tolerance=tol, timeframe=timeframe)
    base_key="USDTIRT"
    base=aligned[base_key][["date","close"]].rename(columns={"close":"usdt_irt"}).copy().reset_index(drop=True)
    from pit_utils import atomic_time_bundle
    for asset in ("BTC","ETH"):
        local_frame=aligned[f"{asset}IRT"].reset_index(drop=True)
        usdt_frame=aligned[f"{asset}USDT"].reset_index(drop=True)
        fx_frame=aligned["USDTIRT"].reset_index(drop=True)
        local=pd.to_numeric(local_frame["close"],errors="coerce"); usdt=pd.to_numeric(usdt_frame["close"],errors="coerce"); fx=pd.to_numeric(fx_frame["close"],errors="coerce")
        implied=usdt*fx; prefix=asset.lower()
        premium=(local/implied.replace(0,np.nan)-1)*100
        base[f"{prefix}_irt_return"]=local.pct_change()
        base[f"{prefix}_usdt_return"]=usdt.pct_change()
        base[f"{prefix}_local_premium_pct"]=premium
        base[f"{prefix}_local_premium_change"]=premium.diff()
        rolling_mean=premium.rolling(60,min_periods=20).mean()
        rolling_std=premium.rolling(60,min_periods=20).std().replace(0,np.nan)
        base[f"{prefix}_local_premium_zscore"]=((premium-rolling_mean)/rolling_std).replace([np.inf,-np.inf],np.nan).fillna(0.0)
        base[f"{prefix}_local_premium_velocity"]=premium.diff(3)
        skew_rows=[]; coherent_rows=[]
        for dt_local, dt_usdt, dt_fx in zip(local_frame["date"], usdt_frame["date"], fx_frame["date"]):
            bundle=atomic_time_bundle([dt_local,dt_usdt,dt_fx], max_skew_seconds=max_data_age_seconds(timeframe, multiplier=CROSS_MARKET_MAX_AGE_MULTIPLIER))
            skew_rows.append(float(bundle.get("skew_seconds") or 0.0)); coherent_rows.append(bool(bundle.get("ok")))
        base[f"{prefix}_quote_skew_seconds"]=skew_rows
        base[f"{prefix}_quote_coherent"]=coherent_rows
        anchor_times=pd.to_datetime(base["date"],utc=True)
        base[f"{prefix}_quote_age_local_seconds"]=(anchor_times-pd.to_datetime(local_frame["date"],utc=True)).dt.total_seconds().abs().fillna(np.inf)
        base[f"{prefix}_quote_age_usdt_seconds"]=(anchor_times-pd.to_datetime(usdt_frame["date"],utc=True)).dt.total_seconds().abs().fillna(np.inf)
        base[f"{prefix}_quote_age_fx_seconds"]=(anchor_times-pd.to_datetime(fx_frame["date"],utc=True)).dt.total_seconds().abs().fillna(np.inf)
    coherent_cols=[f"{a}_quote_coherent" for a in ("btc","eth")]
    base["cross_market_coherent"] = base[coherent_cols].all(axis=1)
    return base.replace([np.inf,-np.inf],np.nan)


def enrich_fund_nav(df: pd.DataFrame) -> pd.DataFrame:
    out=df.copy(); aliases={"nav","net_asset_value","nav_price","unit_nav","ارزش خالص دارایی"}
    for c in list(out.columns):
        if str(c).lower().strip() in aliases and "nav" not in out.columns: out=out.rename(columns={c:"nav"})
    from etf_fund_metrics import liquidity_score
    if "nav" in out.columns:
        out["nav"]=pd.to_numeric(out["nav"],errors="coerce")
        out["nav_premium_pct"]=(pd.to_numeric(out["close"],errors="coerce")/out["nav"]-1)*100
        out["nav_premium_zscore"]=(out["nav_premium_pct"]-out["nav_premium_pct"].rolling(60).mean())/out["nav_premium_pct"].rolling(60).std()
    if "volume" in out.columns:
        out["liquidity_score"]=out["volume"].apply(lambda x: liquidity_score(x))
    if "value" in out.columns and "turnover" not in out.columns:
        out["turnover"]=pd.to_numeric(out["value"],errors="coerce")
    return out

def fetch_tse(symbol: str) -> pd.DataFrame:
    """
    دریافت تاریخچه بورس تهران از آداپتور HTTPS مخصوص اندروید.
    symbol: نام نماد فارسی یا انگلیسی، مثل 'فولاد', 'وبملت', 'خودرو'

    این نسخه اندروید، داده روزانه را مستقیم از API عمومی HTTPS تی‌اس‌ئی می‌خواند.
    """
    try:
        import nova_tse_adapter as tse
    except ImportError as exc:
        raise ImportError("آداپتور اندروید TSETMC در بسته موجود نیست") from exc

    # Make the price policy explicit.  Research/replay keeps raw traded prices;
    # callers that need corporate-action-adjusted series must request that as a
    # separate derived dataset rather than silently changing the meaning of close.
    ticker = tse.Ticker(symbol, adjust=False)
    hist = ticker.history  # DataFrame با ستون‌های date, open, high, low, close, volume, ...
    if hist is None or hist.empty:
        raise ValueError(f"داده‌ای برای نماد {symbol} پیدا نشد")

    hist = hist.rename(columns={c: str(c).lower() for c in hist.columns})
    required=["date","open","high","low","close","volume"]; missing=[c for c in required if c not in hist.columns]
    if missing: raise ValueError(f"داده TSE برای {symbol} ستون‌های لازم را ندارد: {missing}")
    extras=[c for c in hist.columns if c in {
        "nav","net_asset_value","nav_price","unit_nav","ارزش خالص دارایی",
        "last_trade_at","last_trade_time",
    }]
    return hist[required+extras].reset_index(drop=True)


def _fetch_stooq_daily(symbol: str, provider_label: str) -> pd.DataFrame:
    """Public Stooq daily history fallback. The returned source is always labelled."""
    url = f"https://stooq.com/q/d/l/?s={symbol.lower()}&i=d"
    response = requests.get(url, timeout=20, headers={"User-Agent": "NOVA-market-research/1.0"})
    response.raise_for_status()
    frame = pd.read_csv(StringIO(response.text))
    frame.columns = [str(column).strip().lower() for column in frame.columns]
    required = ["date", "open", "high", "low", "close"]
    missing = [name for name in required if name not in frame.columns]
    if missing:
        raise ValueError(f"Stooq OHLC data incomplete for {symbol}: {missing}")
    if "volume" not in frame.columns:
        frame["volume"] = 0.0
    frame["date"] = pd.to_datetime(frame["date"], utc=True, errors="coerce")
    for name in ["open", "high", "low", "close", "volume"]:
        frame[name] = pd.to_numeric(frame[name], errors="coerce")
    frame = frame.dropna(subset=["date", "open", "high", "low", "close"]).sort_values("date")
    frame = frame.loc[frame["close"] > 0].reset_index(drop=True)
    if frame.empty:
        raise ValueError(f"Stooq returned no valid candles for {symbol}")
    frame.attrs.update({"provider": provider_label, "source": "stooq_public_daily", "fallback_used": True})
    return frame[["date", "open", "high", "low", "close", "volume"]]


def _fetch_fred_broad_dollar_index() -> pd.DataFrame:
    """Use FRED's broad trade-weighted USD index when ICE DXY feeds are unavailable."""
    url = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTWEXBGS"
    response = requests.get(url, timeout=20, headers={"User-Agent": "NOVA-market-research/1.0"})
    response.raise_for_status()
    frame = pd.read_csv(StringIO(response.text))
    if frame.empty or len(frame.columns) < 2:
        raise ValueError("FRED broad dollar index returned an empty response")
    date_col, value_col = frame.columns[0], frame.columns[1]
    close = pd.to_numeric(frame[value_col], errors="coerce")
    dates = pd.to_datetime(frame[date_col], utc=True, errors="coerce")
    out = pd.DataFrame({
        "date": dates, "open": close, "high": close, "low": close,
        "close": close, "volume": 0.0,
    })
    out = out.dropna(subset=["date", "close"])
    out = out.loc[out["close"] > 0].sort_values("date").reset_index(drop=True)
    if out.empty:
        raise ValueError("FRED broad dollar index contained no valid observations")
    out.attrs.update({
        "provider": "FRED · شاخص گسترده دلار آمریکا (جایگزین DXY)",
        "source": "fred_dtwexbgs",
        "fallback_used": True,
        "benchmark_label": "Broad USD index; not ICE DXY",
    })
    return out


def fetch_global_metal(symbol: str = "GC=F", period: str = "6mo", interval: str = "1d") -> pd.DataFrame:
    """Fetch global gold/silver references with transparent Yahoo -> Stooq fallbacks."""
    normalized = str(symbol or "GC=F").upper()
    if normalized in {"GC=F", "XAUUSD=X", "GOLD"}:
        candidates, stooq, label = ["GC=F", "XAUUSD=X"], "gc.f", "طلای جهانی"
    elif normalized in {"SI=F", "XAGUSD=X", "SILVER"}:
        candidates, stooq, label = ["SI=F", "XAGUSD=X"], "si.f", "نقرهٔ جهانی"
    else:
        candidates, stooq, label = [normalized], "", normalized
    failures = []
    for ticker in candidates:
        try:
            frame = fetch_stock_or_forex(ticker, period=period, interval=interval)
            frame.attrs.update({
                "provider": f"Yahoo Finance · {ticker}",
                "source": f"yahoo:{ticker}",
                "fallback_used": ticker != candidates[0],
            })
            return frame
        except Exception as exc:
            failures.append(f"{ticker}: {type(exc).__name__}: {exc}")
    if stooq:
        try:
            frame = _fetch_stooq_daily(stooq, f"Stooq · {label}")
            frame.attrs["fallback_reason"] = "Yahoo Finance symbols unavailable"
            return frame
        except Exception as exc:
            failures.append(f"Stooq {stooq}: {type(exc).__name__}: {exc}")
    raise RuntimeError(f"No reliable global {label} price source responded: " + " | ".join(failures)[:700])


def fetch_usd_index(period: str = "6mo", interval: str = "1d") -> pd.DataFrame:
    """Prefer ICE DXY; transparently fall back to a broad USD index then Stooq DX futures."""
    failures = []
    for ticker in ("DX-Y.NYB", "DX=F"):
        try:
            frame = fetch_stock_or_forex(ticker, period=period, interval=interval)
            frame.attrs.update({
                "provider": f"Yahoo Finance · {ticker} (DXY)",
                "source": f"yahoo:{ticker}",
                "benchmark_label": "ICE US Dollar Index",
            })
            return frame
        except Exception as exc:
            failures.append(f"Yahoo {ticker}: {type(exc).__name__}: {exc}")
    try:
        frame = _fetch_fred_broad_dollar_index()
        frame.attrs["fallback_reason"] = "Yahoo Finance DXY symbols unavailable"
        return frame
    except Exception as exc:
        failures.append(f"FRED DTWEXBGS: {type(exc).__name__}: {exc}")
    try:
        frame = _fetch_stooq_daily("dx.f", "Stooq · قرارداد آتی شاخص دلار")
        frame.attrs.update({
            "benchmark_label": "US Dollar Index futures",
            "fallback_reason": "Yahoo and FRED unavailable",
        })
        return frame
    except Exception as exc:
        failures.append(f"Stooq DX.F: {type(exc).__name__}: {exc}")
    raise RuntimeError("No reliable USD benchmark source responded: " + " | ".join(failures)[:700])


def fetch_tse_latest_quote(symbol: str) -> dict:
    """Fetch the current last-traded quote for an Iranian listed instrument."""
    try:
        import nova_tse_adapter as tse
    except ImportError as exc:
        raise ImportError("آداپتور اندروید TSETMC در بسته موجود نیست") from exc
    return dict(tse.Ticker(symbol, adjust=False).latest_quote)


def fetch_tse_fund(symbol: str) -> pd.DataFrame:
    return enrich_fund_nav(fetch_tse(symbol))

def fetch_usdt_irr_proxy(days_back: int = 180) -> pd.DataFrame:
    """Daily USDT/IRT reference history from NerkhAra, checked against Bitpin.

    NerkhAra provides keyless, multi-source daily history. Its latest quote is
    cross-checked against Bitpin's public exchange ticker when both are fresh.
    Nobitex is retained only as a final fallback if both independent sources fail.
    """
    try:
        from iran_fx_provider import fetch_usdt_irr_history
        return fetch_usdt_irr_history(days_back=days_back)
    except Exception as primary_error:
        try:
            frame = fetch_nobitex("USDTIRT", resolution="D", days_back=days_back, to_toman=True)
            frame.attrs.update({
                "provider": "Nobitex fallback",
                "quote_unit": "toman",
                "fallback_reason": f"{type(primary_error).__name__}: {primary_error}"[:300],
                "source_resolution": "daily_exchange_candles",
            })
            return frame
        except Exception as fallback_error:
            raise RuntimeError(
                "USDT/IRT providers unavailable: "
                f"NerkhAra/Bitpin={type(primary_error).__name__}: {primary_error}; "
                f"Nobitex={type(fallback_error).__name__}: {fallback_error}"
            ) from fallback_error


def fetch_usd_irr_market_history(days_back: int = 180) -> pd.DataFrame:
    """Iranian free-market USD/IRT (toman) history; not the global DXY index."""
    from iran_fx_provider import fetch_usd_irr_history
    return fetch_usd_irr_history(days_back=days_back)



def fetch_usdt_irt_intraday(days_back: int = 180) -> pd.DataFrame:
    """Hourly USDT/IRT history for point-in-time BTC/ETH local-vs-USDT alignment.

    Bitpin public candles are preferred. Nobitex 60-minute candles are only the
    last fallback; the function rejects stale hourly data rather than silently
    substituting a daily reference series.
    """
    errors = []
    try:
        from iran_fx_provider import fetch_usdt_irt_intraday as fetch_bitpin_hourly
        frame = fetch_bitpin_hourly(days_back=days_back)
        frame.attrs.setdefault("provider", "Bitpin public USDT/IRT hourly candles")
        return frame
    except Exception as exc:
        errors.append(f"Bitpin: {type(exc).__name__}: {exc}")
    try:
        frame = fetch_nobitex("USDTIRT", resolution="60", days_back=days_back, to_toman=True)
        if frame is None or frame.empty:
            raise ValueError("Nobitex hourly USDT/IRT history is empty")
        latest = pd.to_datetime(frame["date"].iloc[-1], utc=True, errors="coerce")
        if pd.isna(latest):
            raise ValueError("Nobitex hourly USDT/IRT latest timestamp is invalid")
        age = max(0.0, (pd.Timestamp.now(tz="UTC") - latest).total_seconds())
        if age > 3 * 60 * 60:
            raise RuntimeError(f"Nobitex hourly USDT/IRT candles are stale: age_seconds={int(age)}")
        frame.attrs.update({
            "provider": "Nobitex fallback · USDT/IRT hourly candles",
            "quote_unit": "toman",
            "source_resolution": "1h",
            "latest_quote": {
                "price": float(frame["close"].iloc[-1]),
                "updated_at": latest.isoformat(),
                "age_seconds": age,
                "stale": False,
                "provider": "Nobitex",
            },
        })
        return frame
    except Exception as exc:
        errors.append(f"Nobitex: {type(exc).__name__}: {exc}")
    raise RuntimeError("No fresh hourly USDT/IRT series: " + " | ".join(errors))


def generate_synthetic_data(n=500, start_price=100.0, seed=42, drift=0.0004, vol=0.015) -> pd.DataFrame:
    """
    داده مصنوعی برای تست منطق بک‌تستر بدون نیاز به اینترنت.
    یک random walk با روند (drift) و نوسان (vol) قابل‌تنظیم.
    این داده برای تصمیم معاملاتی واقعی استفاده نشود - فقط برای تست کد و
    آزمون robustness روی سناریوهای مصنوعی است.

    ⚠️ اصلاح: قبلاً high/low مستقل از close محاسبه می‌شدند (high = close * (...)،
    low = close * (...)) که می‌توانست به OHLC غیرممکن منجر شود (مثلاً
    open=105, high=103 که از نظر تعریف کندل نامعتبر است). این برای تست حد
    ضرر/حد سود و robustness مهم است، چون بک‌تستر فرض می‌کند
    high >= max(open, close) و low <= min(open, close). الان high/low
    همیشه با احتساب هر دوی open و close ساخته می‌شوند تا این نامساوی همیشه
    برقرار باشد.
    """
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2023-01-01", periods=n, freq="D")
    returns = rng.normal(loc=drift, scale=vol, size=n)
    close = start_price * np.exp(np.cumsum(returns))
    open_ = np.concatenate([[start_price], close[:-1]])

    body_high = np.maximum(open_, close)
    body_low = np.minimum(open_, close)
    high = body_high * (1 + np.abs(rng.normal(0, 0.006, n)))
    low = body_low * (1 - np.abs(rng.normal(0, 0.006, n)))
    volume = rng.integers(1000, 10000, n)

    return pd.DataFrame({
        "date": dates, "open": open_, "high": high, "low": low,
        "close": close, "volume": volume,
    })


# سناریوهای مصنوعی مختلف برای تست robustness (نه فقط یک دنباله تصادفی ثابت)
MARKET_REGIMES = {
    "bull_calm":      {"drift": 0.0010, "vol": 0.010},   # روند صعودی، نوسان کم
    "bull_volatile":  {"drift": 0.0010, "vol": 0.030},   # روند صعودی، نوسان بالا
    "bear_calm":      {"drift": -0.0010, "vol": 0.010},  # روند نزولی، نوسان کم
    "bear_volatile":  {"drift": -0.0010, "vol": 0.030},  # روند نزولی، نوسان بالا
    "sideways_calm":  {"drift": 0.0000, "vol": 0.008},   # بی‌روند، نوسان کم
    "sideways_choppy":{"drift": 0.0000, "vol": 0.025},   # بی‌روند، نوسان شدید (بدترین حالت برای اکثر استراتژی‌ها)
}


def align_time_series(dfs: dict, tolerance: str | None = None, date_col: str = "date", *, timeframe: str | int | None = "1d", tolerance_multiplier: float | None = None) -> dict:
    """
    ⚠️ اصلاح (بررسی خارجی #9): بازارهای مختلف تقویم معاملاتی متفاوت دارند
    (بورس تهران فقط روزهای کاری ایران، yfinance روزهای کاری آمریکا/جهانی،
    کریپتو هر روز هفته). قبلاً factorهایی مثل momentum_factor و
    relative_strength_factor صرفاً «N ردیف آخر» هر دیتافریم را با هم مقایسه
    می‌کردند - که از نظر زمانی непременно «N روز مشترک اخیر» نیست (مثلاً
    ردیف آخر دیتافریم بورس تهران می‌تواند چند روز عقب‌تر از ردیف آخر دیتافریم
    yfinance باشد به‌خاطر تعطیلات).

    این تابع چند دیتافریم OHLCV را روی یک محور زمانی مشترک (merge_asof) هم‌تراز
    می‌کند. خروجی: دیکشنری با همون کلیدهای ورودی، ولی هر دیتافریم فقط شامل
    ردیف‌هایی می‌شود که در بازه tolerance یک مقدار متناظر در همه‌ی دیتافریم‌های
    دیگر هم دارند (inner join روی زمان).

    ⚠️⚠️ اصلاح دوم (بررسی خارجی دور سوم #8 - «align_time_series یک lookahead
    جدید ایجاد کرده»): قبلاً `direction="nearest"` بود - یعنی برای یک تاریخ
    مرجع مشخص (مثلاً 2026-08-10)، اگر نزدیک‌ترین داده‌ی موجود در دیتافریم
    دیگر روز 2026-08-12 بود (نه روز قبل)، همان روز آینده انتخاب می‌شد. این
    یعنی محاسبه‌ای که قرار بود فقط از داده‌ی *تا* تاریخ مرجع استفاده کند،
    می‌توانست بدون توجه، از داده‌ی *بعد* از آن تاریخ (که در لحظه‌ی واقعی
    محاسبه هنوز اتفاق نیفتاده) استفاده کند - یک lookahead bias واقعی، دقیقاً
    از نوع چیزی که کل پروژه (سیگنال/اجرا، ATR کندل سیگنال، ...) در بقیه‌ی
    جاها به‌شدت از آن پرهیز می‌کند. الان `direction="backward"` است: برای هر
    تاریخ مرجع، فقط نزدیک‌ترین داده‌ی *در همان تاریخ یا قبل از آن* (در بازه‌ی
    tolerance) انتخاب می‌شود - یعنی این تابع دیگر هیچ‌وقت داده‌ای از آینده‌ی
    تاریخ مرجع را وارد alignment نمی‌کند. (تاخیر تا ۲ روز به عقب هنوز مجاز
    است - این طبیعی و لازم است، چون تعطیلات بازار مقصد ممکن است چند روز
    قدیمی‌ترین داده‌ی موجود را عقب‌تر از تاریخ مرجع نگه دارد؛ آنچه دیگر مجاز
    نیست، رفتن به *جلو* است.)

    اگه هر کدوم از دیتافریم‌ها ستون date نداشته باشند یا خالی باشند، بدون
    تغییر (raw) برگردانده می‌شوند - چون این تابع فقط برای وقتی طراحی شده که
    همه‌ی ورودی‌ها ستون تاریخ معتبر دارند.
    """
    if tolerance is None:
        try:
            from data_integrity import tolerance_for_timeframe
            from runtime_config import CROSS_MARKET_MAX_AGE_MULTIPLIER
            tolerance = tolerance_for_timeframe(timeframe, multiplier=(CROSS_MARKET_MAX_AGE_MULTIPLIER if tolerance_multiplier is None else tolerance_multiplier))
        except Exception:
            tolerance = "5400s"
    keys = list(dfs.keys())
    prepared = {}
    for k in keys:
        df = dfs[k]
        if df is None or df.empty or date_col not in df.columns:
            return dfs  # داده کافی برای alignment نیست - بدون تغییر برگردون
        d = df.copy()
        # Normalize timezone-aware values before merge_asof. Pandas 3.x can
        # infer microsecond/second resolution independently for each provider;
        # merge_asof rejects otherwise-compatible timestamps with different units.
        d[date_col] = pd.to_datetime(d[date_col], utc=True, errors="coerce").astype("datetime64[ns, UTC]")
        d = d.dropna(subset=[date_col]).sort_values(date_col).reset_index(drop=True)
        prepared[k] = d

    # پایه: طولانی‌ترین دیتافریم (بیشترین تعداد ردیف) رو به‌عنوان محور زمانی مرجع می‌گیریم
    base_key = max(prepared, key=lambda k: len(prepared[k]))
    base_dates = prepared[base_key][[date_col]].rename(columns={date_col: "_anchor"})

    aligned = {base_key: prepared[base_key]}
    valid_mask = pd.Series(True, index=base_dates.index)

    for k in keys:
        if k == base_key:
            continue
        merged = pd.merge_asof(
            base_dates.sort_values("_anchor"), prepared[k].sort_values(date_col),
            left_on="_anchor", right_on=date_col, direction="backward",
            tolerance=pd.Timedelta(tolerance),
        )
        valid_mask &= merged[date_col].notna().values
        aligned[k] = merged

    # فقط ردیف‌هایی که در *همه‌ی* دیتافریم‌ها معادل زمانی معتبر دارند نگه دار (inner alignment)
    for k in keys:
        aligned[k] = aligned[k][valid_mask.values].reset_index(drop=True)
        if k != base_key and date_col in aligned[k].columns:
            cols = [c for c in prepared[k].columns]
            aligned[k] = aligned[k][cols]

    return aligned


def generate_regime_data(regime: str, seed: int, n: int = 500) -> pd.DataFrame:
    """تولید داده مصنوعی برای یک سناریوی بازار مشخص"""
    if regime not in MARKET_REGIMES:
        raise ValueError(f"سناریوی نامعتبر: {regime}. گزینه‌ها: {list(MARKET_REGIMES.keys())}")
    params = MARKET_REGIMES[regime]
    return generate_synthetic_data(n=n, seed=seed, drift=params["drift"], vol=params["vol"])


def fetch_usd_irr_proxy(days_back: int = 180) -> pd.DataFrame:
    """Backward-compatible alias for the USDT/IRR proxy; never label it as USD/IRR."""
    return fetch_usdt_irr_proxy(days_back=days_back)

