"""News normalization, event clustering and asset-specific impact scoring.

The layer is provider-agnostic and deterministic so it can be replayed in
historical research. It prevents one real-world event being counted dozens of
times simply because many outlets published near-identical headlines.
"""
from __future__ import annotations
import hashlib, re
from datetime import datetime, timezone
from collections import Counter

EVENT_TERMS={
    "rates":{"fed","fomc","rate decision","interest rate","ecb","boj","rate cut","rate hike",
             "نرخ بهره","کاهش نرخ بهره","افزایش نرخ بهره","بانک مرکزی","فدرال رزرو"},
    "inflation":{"cpi","inflation","ppi","core cpi","consumer prices","تورم","شاخص قیمت"},
    "employment":{"nfp","nonfarm payroll","jobs report","unemployment","jobless","اشتغال","بیکاری"},
    "geopolitics":{"war","ceasefire","sanctions","conflict","missile","invasion","tension",
                   "جنگ","تحریم","درگیری","حمله","تنش","موشک","آتش‌بس"},
    "crypto_regulation":{"sec","regulation","approval","approved","ban","etf","stablecoin","crypto law",
                         "مقررات","تأیید","ممنوعیت","قانون رمزارز"},
    "energy":{"opec","oil","crude","production cut","نفت","اوپک","نفت خام"},
    "iran_fx":{"iran","rial","toman","usd/irr","dollar rate","currency",
               "ایران","ریال","تومان","دلار","نرخ ارز"},
    "precious_metals":{"gold","silver","bullion","safe haven","precious metal",
                       "طلا","نقره","شمش","فلز گران‌بها"},
}
POSITIVE={"cut","cuts","dovish","stimulus","approval","approved","inflow","surge","rally","soar","bullish","boom","breakthrough","cooling"}
NEGATIVE={"hike","hikes","hawkish","ban","sanction","outflow","crash","default","plunge","collapse","bearish","selloff","escalation"}

# Persian financial sentiment is handled at the *phrase* level (not bare words)
# to avoid the ambiguity of tokens like "کاهش" (decrease), which is bullish for
# rates/inflation but bearish for price. This is a first, targeted pass — a full
# Persian financial-NLP layer (negation scope, conditionals, entity linking) is
# NOT claimed here.
PERSIAN_POSITIVE={"کاهش نرخ بهره","رشد","صعود","جهش","افزایش قیمت","رالی","تقویت","بهبود","رشد کرد"}
PERSIAN_NEGATIVE={"افزایش نرخ بهره","سقوط","ریزش","افت","کاهش قیمت","تضعیف","بحران","نزول","ممنوعیت"}
# Simple negation markers that flip a nearby directional phrase.
PERSIAN_NEGATION={"نه","بدون","عدم","لغو","رد شد"}

# Conservative, interpretable priors. They are NOT probabilities and are intended
# as event-impact starting points until enough PIT historical observations exist.
ASSET_IMPACT = {
    "rates": {"BTC": -0.55, "ETH": -0.50, "GOLD": -0.65, "SILVER": -0.55},
    "inflation": {"BTC": -0.15, "ETH": -0.20, "GOLD": 0.45, "SILVER": 0.35},
    "employment": {"BTC": -0.10, "ETH": -0.10, "GOLD": 0.05, "SILVER": 0.05},
    "geopolitics": {"BTC": 0.10, "ETH": 0.05, "GOLD": 0.80, "SILVER": 0.55},
    "crypto_regulation": {"BTC": 0.35, "ETH": 0.25, "GOLD": 0.00, "SILVER": 0.00},
    "energy": {"BTC": -0.05, "ETH": -0.05, "GOLD": 0.10, "SILVER": 0.20},
    "iran_fx": {"BTC": 0.30, "ETH": 0.25, "GOLD": 0.65, "SILVER": 0.60},
    "precious_metals": {"BTC": 0.00, "ETH": 0.00, "GOLD": 0.40, "SILVER": 0.45},
}

# Persian/Arabic Unicode block \u0600-\u06FF plus Zero-Width Non-Joiner (\u200c).
def _tokens(text: str) -> set[str]:
    toks = set()
    for t in re.findall(r"[a-z0-9\u0600-\u06FF\u200c]+", str(text).lower()):
        # ASCII tokens keep the >=3 length filter; Persian tokens are meaningful
        # at length >= 2 (many financial words are short).
        if re.search(r"[\u0600-\u06FF]", t):
            if len(t) >= 2:
                toks.add(t)
        elif len(t) >= 3:
            toks.add(t)
    return toks


def _count_persian_sentiment(text: str):
    """Count Persian positive/negative phrases with light negation handling.

    Returns (pos, neg). A negation marker immediately preceding a directional
    phrase flips its polarity.
    """
    pos = neg = 0
    for phrase in PERSIAN_POSITIVE:
        idx = text.find(phrase)
        while idx != -1:
            window = text[max(0, idx - 12):idx]
            if any(n in window for n in PERSIAN_NEGATION):
                neg += 1
            else:
                pos += 1
            idx = text.find(phrase, idx + len(phrase))
    for phrase in PERSIAN_NEGATIVE:
        idx = text.find(phrase)
        while idx != -1:
            window = text[max(0, idx - 12):idx]
            if any(n in window for n in PERSIAN_NEGATION):
                pos += 1
            else:
                neg += 1
            idx = text.find(phrase, idx + len(phrase))
    return pos, neg

def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / max(1, len(a | b))

def _parse_time(v):
    try:
        ts = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        if ts.tzinfo is None: ts = ts.replace(tzinfo=timezone.utc)
        return ts.astimezone(timezone.utc)
    except Exception:
        return None



def _rate_policy_direction(text: str) -> int:
    """Return +1 for easing/cuts, -1 for hikes/tightening, 0 when ambiguous.

    This is an event-direction parser, not sentiment. It exists so a generic
    ``rates`` event cannot accidentally apply the same sign to both cuts and
    hikes.
    """
    low=str(text).lower()
    easing_terms=(
        "rate cut", "rate cuts", "cut rates", "cuts rates", "dovish",
        "کاهش نرخ بهره", "کاهش نرخ", "کاهش داد", "کاهش می دهد", "کاهش می‌دهد",
    )
    tightening_terms=(
        "rate hike", "rate hikes", "hike rates", "hikes rates", "hawkish",
        "افزایش نرخ بهره", "افزایش نرخ", "افزایش داد", "افزایش می دهد", "افزایش می‌دهد",
    )
    easing=any(t in low for t in easing_terms)
    tightening=any(t in low for t in tightening_terms)
    if easing and not tightening:
        return 1
    if tightening and not easing:
        return -1
    return 0


def _event_direction(c):
    """Resolve explicit direction from all article text in a cluster."""
    text=" ".join(f"{a.get('title','')} {a.get('description','')}" for a in c.get('articles', []))
    return _rate_policy_direction(text) if "rates" in c.get("event_types", set()) else 0

def normalize_article(item, source="unknown"):
    title=str(item.get("title",item.get("headline","")) if isinstance(item,dict) else item).strip()
    description = str(item.get("description", "") if isinstance(item,dict) else "")
    published=item.get("published_at",item.get("published",None)) if isinstance(item,dict) else None
    dt=_parse_time(published)
    published_at=dt.isoformat() if dt else None
    low=f"{title} {description}".lower()
    events=[k for k,terms in EVENT_TERMS.items() if any(t in low for t in terms)]
    pos=sum(1 for t in POSITIVE if re.search(r"\b"+re.escape(t)+r"\b", low)); neg=sum(1 for t in NEGATIVE if re.search(r"\b"+re.escape(t)+r"\b", low))
    fa_pos, fa_neg = _count_persian_sentiment(low)
    pos += fa_pos; neg += fa_neg
    sentiment=0.0 if pos==neg else (pos-neg)/max(1,pos+neg)
    _asset_kw=("bitcoin","btc","ethereum","eth","gold","silver","iran","fed","ecb",
               "طلا","نقره","بیت","اتریوم","ایران","دلار","بانک مرکزی")
    relevance=min(1.0,0.25*len(events)+0.15*(1 if any(k in low for k in _asset_kw) else 0))
    text_tokens=_tokens(title)
    return {"id":hashlib.sha256((source+"|"+title+"|"+str(published_at)).encode()).hexdigest()[:24],"title":title,"description":description,"source":source,"published_at":published_at,"event_types":events,"sentiment":round(sentiment,3),"relevance":round(relevance,3),"novelty":1.0,"_tokens":text_tokens}

def cluster_events(articles, *, max_hours: float = 18.0, similarity: float = 0.42):
    rows=[normalize_article(a, a.get("source","unknown") if isinstance(a,dict) else "unknown") for a in articles]
    clusters=[]
    for row in sorted(rows, key=lambda r: (_parse_time(r.get("published_at")) or datetime.min.replace(tzinfo=timezone.utc))):
        best=None; best_score=0.0
        t=_parse_time(row.get("published_at"))
        for idx,c in enumerate(clusters):
            ct=c["latest_time"]
            hours=999 if not t or not ct else abs((t-ct).total_seconds())/3600.0
            type_overlap=bool(set(row["event_types"]) & set(c["event_types"]))
            sim=_jaccard(row["_tokens"], c["tokens"])
            score=max(sim, 0.50 if type_overlap else 0.0)
            if hours <= max_hours and score >= similarity and score > best_score:
                best, best_score=idx, score
        if best is None:
            clusters.append({"event_id":hashlib.sha256((row["id"]+"|event").encode()).hexdigest()[:20],"articles":[row],"event_types":set(row["event_types"]),"tokens":set(row["_tokens"]),"latest_time":t})
        else:
            c=clusters[best]; c["articles"].append(row); c["event_types"].update(row["event_types"]); c["tokens"].update(row["_tokens"]); c["latest_time"] = max(c["latest_time"] or t, t or c["latest_time"])
    out=[]
    for c in clusters:
        ars=c["articles"]; sources=sorted({a["source"] for a in ars if a.get("source")}); weights=[max(0.05,a["relevance"]) for a in ars]
        sent=sum(a["sentiment"]*w for a,w in zip(ars,weights))/max(1e-9,sum(weights))
        unique_source_factor=min(1.0, 0.5+0.1*len(sources))
        novelty=1.0/(1.0+0.18*max(0,len(ars)-1))
        rate_direction=_event_direction(c)
        impact={}
        for asset in ("BTC", "ETH", "GOLD", "SILVER"):
            base=sum(ASSET_IMPACT.get(e, {}).get(asset, 0.0) for e in c["event_types"])
            # A rates event without an explicit hike/cut is intentionally
            # ambiguous rather than being assigned the hike prior by default.
            if "rates" in c["event_types"]:
                base=sum(ASSET_IMPACT.get(e, {}).get(asset, 0.0) for e in c["event_types"] if e != "rates")
                rate_prior=abs(ASSET_IMPACT["rates"].get(asset, 0.0)) * rate_direction
                base += rate_prior
            impact[asset]=round(max(-1,min(1, base * (0.75 + 0.25 * unique_source_factor))),3)
            # Sentiment remains only a bounded secondary modifier; it must not
            # manufacture a rate direction when the event itself is ambiguous.
            if not ("rates" in c["event_types"] and rate_direction == 0):
                impact[asset]=round(max(-1,min(1, impact[asset]*(1.0+0.35*sent))),3)
        importance=round(min(1.0, 0.35+0.08*len(c["event_types"])+0.05*len(sources)),4)
        first_seen=min((_parse_time(a.get("published_at")) for a in ars if _parse_time(a.get("published_at"))), default=None)
        last_seen=max((_parse_time(a.get("published_at")) for a in ars if _parse_time(a.get("published_at"))), default=None)
        # Impact is deliberately separate from sentiment. Novelty/source breadth
        # affect confidence; sentiment only nudges the event prior instead of
        # pretending that positive/negative language equals asset direction.
        impact_confidence=round(min(1.0, 0.35 + 0.08*len(sources) + 0.04*len(ars)),4)
        out.append({"event_id":c["event_id"],"event_types":sorted(c["event_types"]),"article_count":len(ars),"unique_sources":len(sources),"sources":sources,"sentiment":round(sent,4),"novelty":round(novelty,4),"importance":importance,"impact_confidence":impact_confidence,"first_seen":first_seen.isoformat() if first_seen else None,"last_seen":last_seen.isoformat() if last_seen else None,"asset_impact":impact,"rate_policy_direction":rate_direction,"articles":[{k:v for k,v in a.items() if k != "_tokens"} for a in ars]})
    return out

def aggregate(articles):
    rows=[normalize_article(a, a.get("source","unknown") if isinstance(a,dict) else "unknown") for a in articles]
    if not rows: return {"count":0,"sentiment":0.0,"relevance":0.0,"events":[],"clusters":[],"asset_impact":{"BTC":0.0,"ETH":0.0,"GOLD":0.0,"SILVER":0.0}}
    rel=sum(r["relevance"] for r in rows); sent=sum(r["sentiment"]*max(r["relevance"],0.05) for r in rows)/max(1e-9,sum(max(r["relevance"],0.05) for r in rows))
    events=sorted({e for r in rows for e in r["event_types"]}); clusters=cluster_events(articles)
    impact={a:0.0 for a in ("BTC","ETH","GOLD","SILVER")}; total_w=0.0
    for c in clusters:
        w=c["importance"]*c["novelty"]
        total_w += w
        for a,v in c["asset_impact"].items(): impact[a] += v*w
    if total_w: impact={a:round(max(-1,min(1,v/total_w)),4) for a,v in impact.items()}
    return {"count":len(rows),"sentiment":round(sent,4),"relevance":round(rel/max(1,len(rows)),4),"events":events,"clusters":clusters,"cluster_count":len(clusters),"asset_impact":impact,"articles":[{k:v for k,v in r.items() if k != "_tokens"} for r in rows]}
