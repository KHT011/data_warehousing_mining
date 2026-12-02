"""Measured mining evidence, interpreted with the lecture's KDD terminology."""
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
    manifest=read_json(results/'feature_manifest.json');scaling=read_json(results/'scaling.json')
    full=read_json(results/'full-baselines.json')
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

    lines=['# Mining results — lecture-based protocol 2','',
        f"Created: {reg['created_at']}. Synthetic: **{cfg['synthetic']}**.",'',
        '**Exploratory evaluation:** earlier test results were already examined. Settings were frozen before fitting; validation selects parameters. This is not independent confirmation. Unfavorable outcomes are retained.','',
        '## KDD: selection, transformation and task definition','',
        f"The warehouse contains {manifest['source_ratings']:,} ratings. The deterministic cohort contains {manifest['sample_rows']:,} events; the original chronological test boundary and seed 42 are retained. Regression is predictive mining; user clustering is descriptive mining.",'',
        'Training features use all warehouse events strictly earlier than each sampled training timestamp, excluding simultaneous ratings and the target. Each validation fold freezes history at its training cutoff. Test history is frozen at the outer 70% cutoff. Median imputation is fitted within each fold. Smoothed means use a 20-rating prior, with a fixed 3.0 fallback before any history. Current TMDB engagement, future tags and genome features are excluded. MovieLens genres remain retrospective catalog descriptors.','',
        '| Fold | Sampled training events | Validation events | Historical source events | Training cutoff epoch | Validation end epoch |',
        '|---|---:|---:|---:|---:|---:|']
    for fold in manifest['folds']:
        lines.append(f"| {fold['name']} | {fold['train_rows']:,} | {fold['validation_rows']:,} | {fold['history_events']:,} | {fold['train_end']} | {fold['validation_end']} |")
    lines+=['','## Predictive mining: XGBoost regression','',
        f"Two expanding temporal folds select depth 3 or 6 by pooled validation MSE. XGBoost uses shrinkage 0.05, L2 regularization 10, min-child-weight 20, subsampling 0.8 and at most 600 trees, with 30-round early stopping. Selected depth: **{reg['selected_parameters']['max_depth']}**; selected trees: **{reg['best_trees']}**. This controls overfitting without shuffled K-fold validation. Tree splits optimize squared-error loss; Gini and classification information gain are not regression metrics.",'',
        f"Bias fits {reg['training_history_events']:,} full-history labels; XGBoost fits {reg['train_rows']:,} sampled examples enriched with that history. Both use the same permitted historical period, but supervised fit-row budgets differ. Bias penalty is validation-selected from 5, 10 and 25.",'',
        '| Model | Cohort | Events | RMSE | MAE |','|---|---|---:|---:|---:|']
    for row in rows:
        rmse='n/a' if row['rmse'] is None else f"{row['rmse']:.5f}"
        mae='n/a' if row['mae'] is None else f"{row['mae']:.5f}"
        lines.append(f"| {row['model']} | {row['cohort']} | {row['n']:,} | {rmse} | {mae} |")
    lines+=['','Known-user/movie (warm) requires both keys in the full training history; all remaining test events are cold-start. Overall is primary: improvements in a subgroup do not imply population-wide improvement.','',
        '### Hypothesis: better rating prediction','']
    xgb=reg['comparisons']['xgboost']['overall']
    improved=[name for name in ['global_mean','movie_mean','bias'] if all(xgb[m]<reg['comparisons'][name]['overall'][m] for m in ['rmse','mae'])]
    lines.append('XGBoost improves both primary error measures over: '+(', '.join(improved) if improved else '**none of the reference models**')+'.')
    lines+=['Improvement over global/movie averages supports only the tested history/genre aspect of the prediction hypothesis. Superiority over regularized bias is a stronger, separate claim. The original tag/genome hypothesis is not tested.','',
        '| Reference | MSE(reference) − MSE(XGBoost) | User-block bootstrap 95% interval |',
        '|---|---:|---|']
    for name,value in reg['uncertainty'].items():
        lines.append(f"| {name} | {value['mean_delta_mse']:.6f} | {value['percentile_95_interval']} |")
    lines+=['','Positive differences favor XGBoost. Confidence intervals use 200 paired user-block bootstrap resamples and clipped predictions. Subgroup intervals are in regression.json. These intervals do not account for adaptation after the previous experiment.','',
        '![Regression evidence](../figures/regression.png)','',
        '## Descriptive mining: genre preference and EM','',
        f"All {cluster['users']:,} rating-active users are accounted for: {cluster['eligible_users']:,} informative profiles, {cluster['uninformative_users']:,} zero-affinity profiles, and {cluster['unassigned_users']:,} total unassigned records. Zero affinity uses tolerance 1e-12 and label -1; it is not invented as a preference cluster.",'',
        'For each genre, aggregate (rating − user mean) through genre allocation weights and divide by genre_weight+5. L2 normalization emphasizes vector direction rather than activity magnitude; PCA retains at least 95% variance. EM and MiniBatch K-Means use identical PCA coordinates. PCA is fitted to all informative users for descriptive use only; no clustering feature enters prediction.','',
        f"Status: **{cluster['status']}**. Primary EM components: **{cluster['selected_k']}**. PCA details: {cluster['pca']}.",'',
        'EM fits diagonal Gaussian mixtures to up to 20,000 deterministic users and assigns all informative users with soft memberships. Components 1,2,3,4,5,6,8 are compared by BIC; one component is allowed. K-Means is a reference selected by silhouette over K=2,3,4,5,6,8. Assessment uses up to 5,000 fixed users.','',
        '| Algorithm | K | Silhouette ↑ | Davies–Bouldin ↓ | Calinski–Harabasz ↑ | Seed ARI | Mean bootstrap ARI | Failed bootstrap fits |',
        '|---|---:|---:|---:|---:|---:|---:|---:|']
    for name,row in cluster['selected'].items():
        if 'status' in row:
            lines.append(f"| {name}: {row['status']} | | | | | | | |")
        else:
            fmt=lambda v:'n/a' if v is None else f'{v:.4f}'
            lines.append(f"| {name} | {row['k']} | {fmt(row['silhouette'])} | {fmt(row['davies_bouldin'])} | {fmt(row['calinski_harabasz'])} | {fmt(row['seed_stability_ari'])} | {fmt(row['bootstrap']['mean_ari'])} | {row['bootstrap']['failed_fits']} |")
    lines+=['','### Hypothesis: distinct preference groups','',
        'Internal validation measures compactness and separation, not accuracy against true classes. ARI measures agreement between fits, not external validation. Interpret cluster sizes, silhouette and converged seed/bootstrap agreement together. A partition alone does not establish natural user types. One EM component provides no evidence for distinct groups; overlapping soft membership is not proof of separation. Small or unstable components remain limitations, not results to discard. Five bootstrap refits are exploratory diagnostics, not a confidence interval.','',
        'Convergence and iteration counts are recorded for every EM fit, alternate seed and bootstrap refit. Unconverged refits are excluded from ARI averages and their failure counts are retained. One-component agreement is reported as undefined rather than perfect stability.','',
        '![Clustering evidence](../figures/clustering.png)','',
        '## Runtime and throughput','',scaling['scope'],'',
        '| Prepared sample events | Training events | Subset/imputation seconds | Fit seconds | Training rows/second |',
        '|---|---:|---:|---:|---:|']
    # Keep an explicit interpretation and actual profile descriptions with the diagnostics.
    interpretation=[]
    em=cluster['selected'].get('em',{})
    reference=cluster['selected'].get('kmeans',{})
    if cluster['status']=='single_component':
        interpretation=['EM selected one component: this run does not support distinct preference groups.','']
    elif cluster['status']=='segmented':
        interpretation=[f"EM selected {em['k']} components. Its sampled silhouette is {em['silhouette']}; seed ARI is {em['seed_stability_ari']}; bootstrap mean ARI is {em['bootstrap']['mean_ari']} from {em['bootstrap']['valid_fits']} usable refits.",'']
        if 'silhouette' in reference:
            interpretation.append(f"The same-geometry K-Means reference has silhouette {reference['silhouette']} and seed ARI {reference['seed_stability_ari']}. Compare separation and stability jointly; improvement in only one is a trade-off, not uniform superiority.")
        interpretation += ['',f"Mean maximum EM membership is {em['mean_max_membership']:.4f}. These probabilities describe the fitted mixture, not confidence that real user types exist.",'',
            '| EM component | Users | Mean rating count | Mean rating | Largest positive genre affinities |',
            '|---|---:|---:|---:|---|']
        profiles=pd.read_csv(results/'cluster_profiles.csv')
        for _,profile in profiles.iterrows():
            key=int(profile.cluster)
            if key<0:continue
            affinities=profile[[c for c in profiles.columns if c.startswith('affinity_')]].sort_values(ascending=False)
            description=', '.join(f'{name[9:]} {value:+.3f}' for name,value in affinities.head(3).items())
            interpretation.append(f"| {key} | {int(sizes.get(key,0)):,} | {profile.rating_count:.1f} | {profile.mean_rating:.3f} | {description} |")
        interpretation += ['','Affinity is relative to a user’s own rating mean, not evidence of viewing or a causal preference. Profiles are descriptive and may overlap.','']
    else:interpretation=[f"This run did not yield an interpretable converged EM segmentation: {cluster['status']}.",'']
    at=lines.index('![Clustering evidence](../figures/clustering.png)')
    lines[at:at]=interpretation
    for row in scaling['results']:
        lines.append(f"| {row['sample_rows']:,} | {row['train_rows']:,} | {row['preparation_seconds']:.3f} | {row['fit_seconds']:.3f} | {row['training_rows_per_second']:,.0f} |")
    lines+=['','![Scaling evidence](../figures/scaling.png)','',
        '## Separate full-data baseline replication','',
        f"All-event chronological test support: {full['split_rows']}. Global mean RMSE/MAE: {full['global_mean']['rmse']:.5f}/{full['global_mean']['mae']:.5f}; movie mean: {full['movie_mean']['rmse']:.5f}/{full['movie_mean']['mae']:.5f}. These scores are a separate cohort and are not directly compared with sampled XGBoost scores.",'',
        '## Reproducibility and boundaries','',
        'The latest reports/results/mining.json index points to the isolated run directory. Its run.json contains the frozen protocol, source hashes, environment, measured stage times and warehouse checksums. Detailed fold manifests, predictions, models, preprocessing, soft memberships, assignments and profiles stay in that run. Previous published evidence is archived before replacement.','',
        'Lecture concepts used: KDD, predictive/descriptive mining, representation, normalization, regularization, overfitting, temporal validation, EM, soft membership, internal validation, bootstrap and confidence intervals. No classification accuracy, ROC-AUC, Gini, Hopkins test or textbook gap statistic is claimed. Tag/genome claims remain untested.','']
    (results/'MINING.md').write_text('\n'.join(lines),encoding='utf-8')
    return {'report':str(results/'MINING.md')}
