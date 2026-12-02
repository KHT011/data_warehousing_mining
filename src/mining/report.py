"""Generate mining plots and comparison CSVs from saved metrics."""
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from utils.common import read_json


def run(cfg):
    root=Path(cfg['paths']['reports']);results=root/'results';figures=root/'figures'
    figures.mkdir(parents=True,exist_ok=True)
    reg=read_json(results/'regression.json');cluster=read_json(results/'clustering.json')
    scaling=read_json(results/'scaling.json')
    rows=[{'model':model,'cohort':cohort,**score} for model,groups in reg['comparisons'].items() for cohort,score in groups.items()]
    comparison=pd.DataFrame(rows);comparison.to_csv(results/'model_comparison.csv',index=False)
    overall=comparison[comparison.cohort=='overall']
    fig,axes=plt.subplots(2,2,figsize=(13,9))
    overall.plot.bar(x='model',y=['rmse','mae'],ax=axes[0,0],rot=15)
    axes[0,0].set(title='Primary: same chronological test events',ylabel='Error in stars')
    for name,values in reg['learning_curves'].items():
        axes[0,1].plot(np.arange(1,len(values['rmse'])+1),values['rmse'],label='Train' if name=='validation_0' else 'Validation')
    axes[0,1].axvline(reg['best_trees'],color='grey',linestyle='--',label='Selected trees')
    axes[0,1].set(title='Regularization and early stopping',xlabel='Trees',ylabel='RMSE');axes[0,1].legend()
    importance=pd.read_csv(results/'feature_importance.csv').head(12).iloc[::-1]
    axes[1,0].barh(importance.feature,importance.importance)
    axes[1,0].set(title='Fitted-tree gain importance (not causal)',xlabel='Normalized gain')
    comparison.pivot(index='model',columns='cohort',values='rmse').plot.bar(ax=axes[1,1],rot=15)
    axes[1,1].set(title='Overall, known-user/movie and cold-start errors',ylabel='RMSE')
    fig.tight_layout();fig.savefig(figures/'regression.png',dpi=160);plt.close(fig)

    candidates=pd.DataFrame(cluster['candidates'])
    if len(candidates):candidates.drop(columns='sizes').to_csv(results/'cluster_candidates.csv',index=False)
    users=pd.read_csv(results/'assignments-users.csv');projection=pd.read_csv(results/'cluster_projection.csv')
    fig,axes=plt.subplots(2,2,figsize=(12,9))
    if len(candidates):
        for name,group in candidates.groupby('algorithm'):
            axes[0,0].plot(group.k,group.silhouette,'o-',label=name)
            axes[0,1].plot(group.k,group.seed_stability_ari,'o-',label=name)
        axes[0,0].legend();axes[0,1].legend()
    axes[0,0].set(title='Internal validation: same feature geometry',xlabel='Components / K',ylabel='Silhouette')
    axes[0,1].set(title='Seed stability (converged fits only)',xlabel='Components / K',ylabel='Adjusted Rand index')
    if len(projection):
        points=axes[1,0].scatter(projection.PC1,projection.PC2,c=projection.cluster,cmap='tab10',s=5,alpha=.5)
        axes[1,0].legend(*points.legend_elements(),title='EM component')
    axes[1,0].set(title='Descriptive projection; first two PCs only',xlabel='PC1',ylabel='PC2')
    sizes=users.cluster.value_counts().sort_index()
    axes[1,1].bar(sizes.index.astype(str),sizes.to_numpy())
    axes[1,1].set(title='EM assignments; -1 means unassigned',xlabel='Component',ylabel='Users')
    fig.tight_layout();fig.savefig(figures/'clustering.png',dpi=160);plt.close(fig)
    measurements=pd.DataFrame(scaling['results'])
    fig,axes=plt.subplots(1,2,figsize=(11,4))
    axes[0].plot(measurements.sample_rows,measurements.fit_seconds,'o-')
    axes[0].set(title='Controlled fit scaling: 100 trees / depth 4',xlabel='Sample events',ylabel='Fit seconds')
    axes[1].plot(measurements.sample_rows,measurements.training_rows_per_second,'o-')
    axes[1].set(title='Local throughput',xlabel='Sample events',ylabel='Training rows / second')
    fig.tight_layout();fig.savefig(figures/'scaling.png',dpi=160);plt.close(fig)

    return {'figures':str(figures)}
