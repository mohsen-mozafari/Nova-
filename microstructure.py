"""Research-grade order-flow and microstructure features."""
from __future__ import annotations
import math
import logging

logger = logging.getLogger(__name__)

def _levels(book, side):
    raw=(book or {}).get(side,[]) if isinstance(book,dict) else []
    out=[]
    for row in raw:
        try:
            p=float(row.get("price",row[0])); q=float(row.get("volume",row.get("qty",row[1] if len(row)>1 else 0)))
            if p>0 and q>=0: out.append((p,q))
        except Exception as exc:
            logger.debug("skipping malformed %s book row %r: %s", side, row, exc)
    return sorted(out, key=lambda x:x[0], reverse=(side=="bids"))

def snapshot_features(book, levels=(1,5,10)):
    bids=_levels(book,"bids"); asks=_levels(book,"asks")
    out={"book_valid":bool(bids and asks)}
    if not bids or not asks: return out
    best_bid=bids[0][0]; best_ask=asks[0][0]; mid=(best_bid+best_ask)/2
    out.update(best_bid=best_bid,best_ask=best_ask,mid_price=mid,spread_bps=(best_ask-best_bid)/mid*10000)
    for n in levels:
        b=sum(q for _,q in bids[:n]); a=sum(q for _,q in asks[:n]); total=b+a
        out[f"book_imbalance_{n}"]=(b-a)/total if total else 0.0
    bid_px=sum(p*q for p,q in bids[:10]); bid_q=sum(q for _,q in bids[:10])
    ask_px=sum(p*q for p,q in asks[:10]); ask_q=sum(q for _,q in asks[:10])
    micro=(bid_px+ask_px)/(bid_q+ask_q) if (bid_q+ask_q) else mid
    out["microprice"]=micro; out["microprice_edge_bps"]=(micro-mid)/mid*10000
    return out

def trade_flow_features(trades):
    rows=[]
    for t in trades or []:
        try:
            side=str(t.get("side","")).lower(); q=float(t.get("volume",t.get("qty",0))); p=float(t.get("price",0))
            if q>0 and p>0: rows.append((side,q,p))
        except Exception as exc:
            logger.debug("skipping malformed trade %r: %s", t, exc)
    if not rows: return {"trade_count":0,"aggressive_buy_ratio":0.5,"order_flow_imbalance":0.0}
    buy=sum(q for s,q,_ in rows if s in {"buy","bid","b"}); sell=sum(q for s,q,_ in rows if s in {"sell","ask","s"}); total=buy+sell
    return {"trade_count":len(rows),"aggressive_buy_ratio":buy/total if total else .5,"order_flow_imbalance":(buy-sell)/total if total else 0.0,"notional":sum(q*p for _,q,p in rows)}
