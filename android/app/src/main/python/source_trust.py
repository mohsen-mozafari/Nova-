"""Online, shrinkage-aware trust statistics for external evidence sources."""
from __future__ import annotations
import math
from collections import defaultdict

class SourceTrust:
    def __init__(self, prior=0.5, prior_weight=10.0):
        self.prior=float(prior); self.prior_weight=float(prior_weight); self._s=defaultdict(lambda:[0,0])
    def update(self, source, correct: bool, *, instrument_id="GLOBAL", horizon="MEDIUM", regime="UNKNOWN"):
        k=(str(source),str(instrument_id),str(horizon),str(regime)); self._s[k][0]+=1; self._s[k][1]+=1 if correct else 0
    def score(self, source, *, instrument_id="GLOBAL", horizon="MEDIUM", regime="UNKNOWN"):
        n,c=self._s.get((str(source),str(instrument_id),str(horizon),str(regime)),[0,0]); return (self.prior*self.prior_weight+c)/(self.prior_weight+n)
    def snapshot(self):
        return {"%s|%s|%s|%s"%k:{"samples":v[0],"correct":v[1],"trust":self.score(k[0],instrument_id=k[1],horizon=k[2],regime=k[3])} for k,v in self._s.items()}
    @classmethod
    def from_snapshot(cls,d):
        x=cls();
        for key,v in (d or {}).items():
            parts=str(key).split("|",3)
            if len(parts)!=4: continue
            x._s[tuple(parts)]=[int(v.get("samples",0)),int(v.get("correct",0))]
        return x
