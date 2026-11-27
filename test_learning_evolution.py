import os, json, tempfile
from datetime import datetime, timedelta, timezone
import numpy as np


def test_learning_does_not_train_on_already_transformed_factor_scores(tmp_path):
    import trade_journal as tj
    from multi_factor import AnalysisReport, FactorResult
    old_j, old_w = tj.JOURNAL_PATH, tj.WEIGHTS_PATH
    tj.JOURNAL_PATH=str(tmp_path/'j.json'); tj.WEIGHTS_PATH=str(tmp_path/'w.json')
    try:
        report=AnalysisReport(symbol='BTC')
        report.add(FactorResult('f1',0.8,1.0,'x'))
        report.add(FactorResult('f2',-0.4,1.0,'y'))
        report.metadata['horizon_days']=1
        report.regime='bull'
        report.finalize()
        # Persisted journal must retain the raw evidence even if learning later
        # reverses a direction in the report object.
        eid=tj.record_analysis(report,100.0,horizon_days=1)
        row=tj._load_journal()[0]
        assert row['factors']['f1']['score']==0.8
        assert row['factors']['f2']['score']==-0.4
        assert row['learning_context']['horizon_days']==1
    finally:
        tj.JOURNAL_PATH, tj.WEIGHTS_PATH = old_j, old_w


def test_context_specific_weight_loading(tmp_path):
    import trade_journal as tj
    old=tj.WEIGHTS_PATH; tj.WEIGHTS_PATH=str(tmp_path/'w.json')
    try:
        payload={
            'schema_version':5,
            'contexts':{
                'BTC|h1|bull':{'weights':{'f':{'weight':2,'direction':1}},'trained_on_samples':100},
                'ETH|h1|bear':{'weights':{'f':{'weight':3,'direction':-1}},'trained_on_samples':200},
            },
            'weights':{'f':{'weight':1,'direction':1}},
        }
        with open(tj.WEIGHTS_PATH,'w',encoding='utf-8') as f: json.dump(payload,f)
        assert tj.load_learned_weights('BTC',1,'bull')['f']['weight']==2
        assert tj.load_learned_weights('ETH',1,'bear')['f']['direction']==-1
    finally:
        tj.WEIGHTS_PATH=old


def test_five_year_learning_is_walk_forward_and_not_worse_than_static_baseline():
    from evolutionary_learner import evolve_context
    rng=np.random.default_rng(20260818); names=[f'f{i}' for i in range(6)]
    regimes=('bull','bear','sideways')
    coefs={'bull':np.array([1,-.2,.1,0,0,0]),'bear':np.array([0,.9,-.5,0,0,0]),'sideways':np.array([0,0,.2,.9,-.4,.1])}
    rows=[]; start=datetime(2021,1,1,tzinfo=timezone.utc)
    for i in range(1260):
        reg=regimes[(i//210)%3]; x=rng.normal(size=6)
        ret=float(coefs[reg]@x*.45+rng.normal(scale=.55))
        rows.append({'id':str(i),'date':(start+timedelta(days=i)).isoformat(),'symbol':'SYN','horizon_days':1,'regime':reg,
                     'factors':{n:{'score':float(x[j])} for j,n in enumerate(names)},'outcome_return_pct':ret, 'future_market_return_pct':ret})
    champs={}; metrics=[]
    for test_year in range(3,6):
        train=rows[:(test_year-1)*252]; test=rows[(test_year-1)*252:test_year*252]
        learned=[]; base=[]
        for reg in sorted(set(r['regime'] for r in test)):
            tr=[r for r in train if r['regime']==reg]; te=[r for r in test if r['regime']==reg]
            if len(tr)<120: continue
            key=f'SYN|h1|{reg}'
            res=evolve_context(tr,champs.get(key),min_samples=120,seed=100+test_year)
            assert res['status'] in {'updated','rejected_challenger'}
            champs[key]=res
            w=np.array([res['weights'][n]['weight']*(1 if res['weights'][n]['direction']>0 else -1) for n in names])
            X=np.array([[r['factors'][n]['score'] for n in names] for r in te]); ret=np.array([r['outcome_return_pct'] for r in te])
            pred=(X@w>=0); basepred=(X.sum(axis=1)>=0)
            learned.extend(np.where(pred,ret,-ret)); base.extend(np.where(basepred,ret,-ret))
        metrics.append({'year':test_year,'learned_net':float(np.mean(learned)),'baseline_net':float(np.mean(base))})
    assert all(m['learned_net']>=m['baseline_net']-0.20 for m in metrics)
    assert np.mean([m['learned_net']-m['baseline_net'] for m in metrics])>0
