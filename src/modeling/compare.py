"""Temporal comparison and deployment; Spark ETL, local classifiers on daily features."""
import json
from datetime import datetime, timezone
import joblib
import numpy as np
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression
from sklearn.tree import DecisionTreeClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.utils.class_weight import compute_sample_weight
from xgboost import XGBClassifier
from lightgbm import LGBMClassifier
from pyspark.sql import functions as F
from src.common.config import load_settings, load_thresholds, path_of
from src.modeling.labels import calibrate_thresholds, apply_labels
from src.modeling.evaluate import classification_report, escalation_report
from src.processing.features import FEATURE_COLUMNS, get_spark
from src.db.mongo import get_db
from src.modeling.alert import train_alert


def compare(spark, df, cfg, percentiles):
    m=cfg['model']; seed=m['seed']
    ready=df.filter('use_for_model').dropna(subset=FEATURE_COLUMNS+['target_discharge_t1'])
    for c in FEATURE_COLUMNS+['target_discharge_t1']:
        ready=ready.filter(F.abs(F.col(c)) < float('inf'))
    ready=ready.cache()
    core=ready.filter(F.col('target_date') < m['validation_start'])
    val=ready.filter((F.col('target_date') >= m['validation_start']) & (F.col('target_date') <= m['train_end']))
    train=ready.filter(F.col('target_date') <= m['train_end'])
    test=ready.filter(F.col('target_date') > m['train_end'])
    def pdf(d,th):
        p=apply_labels(d,th,spark).select('location_id','level_now','level_next',*FEATURE_COLUMNS).toPandas()
        if p.empty: raise ValueError('Empty temporal split')
        return p
    th_core=calibrate_thresholds(ready,percentiles,date_before=m['validation_start'])
    th=calibrate_thresholds(ready,percentiles,date_until=m['train_end'])
    a,b,tr,te=pdf(core,th_core),pdf(val,th_core),pdf(train,th),pdf(test,th)
    for p in (a,tr):
        if set(p.level_next)!={0,1,2}: raise ValueError('Training must contain all classes')
    def build(name,param):
        if name=='logistic_regression': return make_pipeline(StandardScaler(),LogisticRegression(C=param,max_iter=1000,random_state=seed))
        if name=='decision_tree': return DecisionTreeClassifier(max_depth=param,random_state=seed)
        if name=='random_forest': return RandomForestClassifier(max_depth=param,n_estimators=100,n_jobs=2,random_state=seed)
        if name=='xgboost': return XGBClassifier(max_depth=param,n_estimators=150,learning_rate=.05,n_jobs=2,random_state=seed,eval_metric='mlogloss')
        return LGBMClassifier(num_leaves=param,n_estimators=150,learning_rate=.05,n_jobs=2,random_state=seed,verbosity=-1)
    def fit(name,param,p):
        model=build(name,param); w=compute_sample_weight('balanced',p.level_next)
        kw={'logisticregression__sample_weight':w} if name=='logistic_regression' else {'sample_weight':w}
        return model.fit(p[FEATURE_COLUMNS],p.level_next,**kw)
    grids={'logistic_regression':[.1,1.0],'decision_tree':[5,10],'random_forest':[10,12],'xgboost':[3,6],'lightgbm':[15,31]}
    def report(p,pred):
        r=classification_report(p.level_next,pred); r['escalation']=escalation_report(p.level_now,p.level_next,pred); return r
    out={'trained_at':datetime.now(timezone.utc).isoformat(),'features':FEATURE_COLUMNS,'locations_used':sorted(th),'split':{'validation_start':m['validation_start'],'train_end':m['train_end']},'train_rows':len(tr),'validation_rows':len(b),'test_rows':len(te),'models':{},'tuning':{},'validation':{}}
    for name in ('majority','persistence'):
        for p,ref,key in [(b,a,'validation'),(te,tr,'models')]:
            pred=p.level_now if name=='persistence' else np.full(len(p),ref.level_next.mode().iloc[0]); out[key][name]=report(p,pred)
    fitted={}
    for name,grid in grids.items():
        scores=[]
        for param in grid:
            r=report(b,fit(name,param,a).predict(b[FEATURE_COLUMNS])); scores.append({'param':param,'f1_macro':r['f1_macro'],'report':r})
        best=max(scores,key=lambda x:x['f1_macro']); out['tuning'][name]=scores; out['validation'][name]=best['report']
        fitted[name]=fit(name,best['param'],tr); out['models'][name]=report(te,fitted[name].predict(te[FEATURE_COLUMNS]))
        print(name, 'validation F1',best['f1_macro'],flush=True)
    winner=max(out['validation'],key=lambda n:out['validation'][n]['f1_macro'])
    out.update(model_name=winner,selected_by_validation=winner,majority_level=int(tr.level_next.mode().iloc[0]),thresholds=th)
    models=path_of(m['models_dir']); models.mkdir(parents=True,exist_ok=True)
    joblib.dump({'model':fitted.get(winner),'metadata':out},models/'deployment.joblib.tmp'); (models/'deployment.joblib.tmp').replace(models/'deployment.joblib')
    for path in (models/'metrics_latest.json',path_of(m['reports_dir'])/'model_comparison.json'):
        path.parent.mkdir(parents=True,exist_ok=True); path.write_text(json.dumps(out,indent=2))
    (models/'thresholds_calibrated.json').write_text(json.dumps({'per_location':th,'percentiles':percentiles},indent=2))
    ready.unpersist(); return out


def main():
    cfg=load_settings(); db=get_db(); db.command('ping'); spark=get_spark(cfg,'FloodSense-Compare')
    try:
        result=compare(spark,spark.read.parquet(str(path_of(cfg['data']['features_parquet']))),cfg,load_thresholds()['label']['percentiles'])
        db['model_metrics'].replace_one({'trained_at':result['trained_at']},result,upsert=True)
        print('Selected:',result['model_name'])
        train_alert(cfg)  # model peringatan kenaikan harus sinkron dengan ambang ini
    finally: spark.stop()

if __name__=='__main__': main()
