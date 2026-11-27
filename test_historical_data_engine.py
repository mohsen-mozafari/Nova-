import pandas as pd
from historical_data_engine import _normalize_ohlcv, combine_asof

def test_normalize_removes_duplicates_and_invalid_rows():
    df=pd.DataFrame({
        'date':['2026-01-01','2026-01-01','2026-01-02','2026-01-03'],
        'open':[10,11,10,-1], 'high':[11,12,11,1], 'low':[9,10,9,0], 'close':[10,11,10,1], 'volume':[1,2,3,4]
    })
    out,gaps,dupes,invalid,notes=_normalize_ohlcv(df)
    assert len(out)==2
    assert dupes==1
    assert invalid==1

def test_combine_is_backward_only():
    left=pd.DataFrame({'date':pd.to_datetime(['2026-01-01','2026-01-02'],utc=True),'open':[1,1],'high':[1,1],'low':[1,1],'close':[1,1],'volume':[1,1]})
    right=pd.DataFrame({'date':pd.to_datetime(['2026-01-01 12:00','2026-01-03 00:00'],utc=True),'open':[2,3],'high':[2,3],'low':[2,3],'close':[2,3],'volume':[1,1]})
    out=combine_asof({'a':left,'b':right})
    assert pd.isna(out.loc[0,'b_close'])
    assert out.loc[1,'b_close'] == 2
