import pandas as pd
from pathlib import Path
from real_historical_research import load_dataset, run_probability

def test_load_dataset_deduplicates_and_sorts(tmp_path):
    p=tmp_path/'x.csv'
    rows=[
        ['2026-01-02T00:00:00Z',2,3,1,2.5,100],
        ['2026-01-01T00:00:00Z',1,2,0.5,1.8,90],
        ['2026-01-02T00:00:00Z',2,3,1,2.5,100],
    ]
    pd.DataFrame(rows,columns=['date','open','high','low','close','volume']).to_csv(p,index=False)
    df=load_dataset(p)
    assert len(df)==2
    assert df.date.is_monotonic_increasing

def test_probability_research_returns_oos_metrics():
    n=500
    dt=pd.date_range('2024-01-01',periods=n,freq='h',tz='UTC')
    close=100 + pd.Series(range(n)).astype(float)*0.03 + pd.Series(range(n)).map(lambda x: (x%11)-5)*0.2
    df=pd.DataFrame({'date':dt,'open':close,'high':close+0.5,'low':close-0.5,'close':close,'volume':1000.0})
    out=run_probability(df,horizon=12,folds=3,min_train=150)
    assert out['walk_forward']['status']=='ok'
    assert out['locked_split']['test_samples']>0
