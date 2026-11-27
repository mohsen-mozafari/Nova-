"""Shared provider runtime controls: cache, rate limit and circuit breaker."""
from __future__ import annotations
from dataclasses import dataclass
from collections import deque
import threading,time

@dataclass
class CircuitState:
    failures:int=0; opened_until:float=0.0

class ProviderRuntime:
    def __init__(self, *, min_interval=0.0, max_requests=None, window_seconds=60, failure_threshold=3, cooldown_seconds=30):
        self.min_interval=float(min_interval); self.max_requests=max_requests; self.window=float(window_seconds)
        self.failure_threshold=int(failure_threshold); self.cooldown=float(cooldown_seconds)
        self._lock=threading.Lock(); self._last=0.0; self._calls=deque(); self._states={}; self._cache={}
    def _check(self,name):
        now=time.monotonic(); st=self._states.setdefault(name,CircuitState())
        if st.opened_until>now: raise RuntimeError(f"provider circuit open: {name}")
        if self.min_interval>0:
            delay=self.min_interval-(now-self._last)
            if delay>0: time.sleep(delay)
        if self.max_requests is not None:
            while self._calls and now-self._calls[0]>self.window: self._calls.popleft()
            if len(self._calls)>=self.max_requests: raise RuntimeError(f"provider rate limit policy reached: {name}")
        self._last=time.monotonic(); self._calls.append(self._last)
    def call(self,name,fn):
        with self._lock: self._check(name)
        try:
            out=fn()
        except Exception:
            with self._lock:
                st=self._states.setdefault(name,CircuitState()); st.failures+=1
                if st.failures>=self.failure_threshold: st.opened_until=time.monotonic()+self.cooldown
            raise
        with self._lock: self._states.setdefault(name,CircuitState()).failures=0
        return out
    def cache_get(self,key):
        with self._lock: return self._cache.get(key)
    def cache_put(self,key,value):
        with self._lock: self._cache[key]=value
