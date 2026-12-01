"""Plots and a readable report built only from the current experiment's outputs."""
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from utils.common import read_json


def run(cfg):
    root=Path(cfg['paths']['reports'])
    results=root/'results'
    figures=root/'figures'
    figures.mkdir(parents=True,exist_ok=True)
    baseline=read_json(results/'baselines.json')
    full=read_json(results/'full-baselines.json')
    regression=read_json(results/'regression.json')
    clusters=read_json(results/'clustering.json')
    scaling=read_json(results/'scaling.json')
    manifest=read_json(results/'feature_manifest.json')
    comparisons=[('Global mean',baseline['global_mean']),('Movie mean',baseline['movie_mean']),
                 ('User/movie bias',baseline['bias_clipped']),('XGBoost',regression['test_clipped'])]
    scores=pd.DataFrame([{'model':name,**value} for name,value in comparisons])
    scores.to_csv(results/'model_comparison.csv',index=False)

    fig,axes=plt.subplots(2,2,figsize=(13,9))
    scores.plot.bar(x='model',y=['rmse','mae'],ax=axes[0,0],rot=15)
    axes[0,0].set(title='Same chronological sampled test events (lower is better)',ylabel='Stars')
    for name,values in regression['learning_curves'].items():
        axes[0,1].plot(np.arange(1,len(values['rmse'])+1),values['rmse'],label={'validation_0':'Train','validation_1':'Validation'}[name])
    axes[0,1].set(title='Selected XGBoost learning curve',xlabel='Trees',ylabel='RMSE');axes[0,1].legend()
    importance=pd.read_csv(results/'feature_importance.csv').head(12).iloc[::-1]
    axes[1,0].barh(importance.feature,importance.importance)
    axes[1,0].set(title='XGBoost feature importance (not causal)',xlabel='Normalized gain')
    predictions=pd.read_csv(results/'predictions-xgboost.csv')
    axes[1,1].hist2d(predictions.rating,predictions.prediction,bins=30,cmap='Blues')
    axes[1,1].plot([.5,5],[.5,5],'r--',linewidth=1)
    axes[1,1].set(title='Test predictions before clipping',xlabel='Observed rating',ylabel='Predicted rating')
    fig.tight_layout();fig.savefig(figures/'regression.png',dpi=160);plt.close(fig)

    candidates=pd.DataFrame(clusters['candidates'])
    candidates.drop(columns='sizes').to_csv(results/'cluster_candidates.csv',index=False)
    profiles=pd.read_csv(results/'cluster_profiles.csv')
    projection=pd.read_csv(results/'cluster_projection.csv')
    assignments=pd.read_csv(results/'assignments-users.csv',usecols=['cluster'])
    sizes=assignments.cluster.value_counts().sort_index()
    fig,axes=plt.subplots(2,2,figsize=(12,9))
    axes[0,0].plot(candidates.k,candidates.silhouette,'o-',label='Sampled silhouette')
    axes[0,0].plot(candidates.k,candidates.seed_stability_ari,'s--',label='Two-seed ARI')
    axes[0,0].set(xlabel='K',ylabel='Score',title='Cluster separation and seed stability');axes[0,0].legend()
    axes[0,1].plot(candidates.k,candidates.inertia,'o-')
    axes[0,1].set(title='PCA-space inertia',xlabel='K',ylabel='Within-cluster squared distance')
    points=axes[1,0].scatter(projection.PC1,projection.PC2,c=projection.cluster,cmap='tab10',s=5,alpha=.5)
    axes[1,0].legend(*points.legend_elements(),title='Cluster',markerscale=2)
    axes[1,0].set(title='Fixed user sample in first two PCs',xlabel='PC1',ylabel='PC2')
    axes[1,1].bar(sizes.index.astype(str),sizes.to_numpy())
    axes[1,1].set(title='Selected cluster support (all rating-active users)',xlabel='Cluster',ylabel='Users')
    fig.tight_layout();fig.savefig(figures/'clustering.png',dpi=160);plt.close(fig)

    fig,axes=plt.subplots(1,2,figsize=(11,4))
    measurements=pd.DataFrame(scaling['results'])
    axes[0].plot(measurements.sample_rows,measurements.preparation_seconds,'o-',label='Preparation')
    axes[0].plot(measurements.sample_rows,measurements.fit_seconds,'o-',label='Fit')
    axes[0].set(xlabel='Sample events',ylabel='Seconds',title='Controlled scaling (100 trees, depth 4)');axes[0].legend()
    axes[1].plot(measurements.sample_rows,measurements.training_rows_per_second,'o-')
    axes[1].set(xlabel='Sample events',ylabel='Training rows / second',title='Fit throughput')
    fig.tight_layout();fig.savefig(figures/'scaling.png',dpi=160);plt.close(fig)

    selected=next(c for c in clusters['candidates'] if c['k']==clusters['selected_k'])
    delta=regression['test_clipped']['rmse']-baseline['bias_clipped']['rmse']
    lines=['# Data mining results','',f"Created: {regression['created_at']}. Synthetic: **{cfg['synthetic']}**.",'',
           '## Scope and leakage controls','',
           f"Read-only source: {manifest['source_ratings']:,} warehouse rating events. Regression uses a deterministic {manifest['sample_rows']:,}-event hash sample chosen before splitting. Clustering describes all {clusters['users']:,} rating-active users.",'',
           'Regression predicts observed ratings, not recommendation ranking. User/movie training means and counts use strictly earlier training timestamps within the sample. Same-timestamp peers and future labels are excluded. The first event uses a fixed 3.0 prior. Validation and test features use frozen training aggregates; neither validation nor test labels update them. Imputation fits training data only. MovieLens genres are retrospective catalog descriptors. Current TMDB votes/popularity, tags, genome scores and continuous IDs are excluded. No live API call is needed.','',
           '| Split | Events | Minimum epoch | Maximum epoch |','|---|---:|---:|---:|']
    for name,split in manifest['splits'].items():
        lines.append(f"| {name} | {split['rows']:,} | {split['min_timestamp']} | {split['max_timestamp']} |")
    lines+=['','## Rating regression','',
            'Depth 4 or 6 is selected by validation RMSE; 150 histogram trees, learning rate 0.05, seed 42, two CPU threads. Bias regularization uses validation over [5,10,25]. No test-based tuning or random-fold cross-validation is used. Temporal validation preserves the intended time order.','',
            '| Model | Test RMSE | Test MAE | Events |','|---|---:|---:|---:|']
    for name,value in comparisons:
        lines.append(f"| {name} | {value['rmse']:.5f} | {value['mae']:.5f} | {value['n']:,} |")
    lines+=['',f"XGBoost minus bias clipped RMSE: **{delta:+.5f}** (negative favors XGBoost). Selected depth: {regression['selected_parameters']['max_depth']}; bias penalty: {baseline['selected_regularization']}.",'',
            f"XGBoost warm-start test support: {regression['warm_start']['n']:,}; cold-start support: {regression['cold_start']['n']:,}. Warm means both user and movie were present in the sampled training set. JSON includes warm/cold and unclipped errors.",'',
            f"Paired user-block bootstrap: {regression['uncertainty']}. The interval applies to the recorded sample and unclipped predictions; it is not proof of universal significance.",'',
            '![Regression errors, learning curves and importance](../figures/regression.png)','',
            '## Full-data baseline replication','',
            f"All {full['source_ratings']:,} warehouse events are split separately by time: {full['split_rows']}. Global baseline RMSE/MAE: {full['global_mean']['rmse']:.5f}/{full['global_mean']['mae']:.5f}; movie-mean RMSE/MAE: {full['movie_mean']['rmse']:.5f}/{full['movie_mean']['mae']:.5f}.",'',
            'These reproduce the progress-report evaluation scope. They must not be compared directly against sampled XGBoost scores because the cohorts, split boundaries and training support differ. Use the sampled comparison table for model conclusions.','',
            '## Descriptive user clustering','',
            f"Median imputation → standardization → PCA retaining at least 95% variance → MiniBatch K-Means. PCA retained {clusters['pca']['components']} of {clusters['pca']['input_features']} features and {clusters['pca']['retained_variance']:.2%} variance. All-user fitting is descriptive only; clusters are never fed into regression.",'',
            f"Selected K={clusters['selected_k']} by fixed-sample silhouette: {selected['silhouette']:.4f}; two-seed ARI: {selected['seed_stability_ari']:.4f}. Silhouette uses {selected['silhouette_sample']:,} users. Small silhouette or unstable ARI limits claims of distinct groups. Cluster numbers have no ordinal meaning.",'',
            '| Cluster | Users | Mean rating count | Mean rating | Mean activity days | Largest allocated genre shares |',
            '|---|---:|---:|---:|---:|---|']
    for _,profile in profiles.iterrows():
        key=int(profile.cluster)
        genre=profile[[c for c in profiles.columns if c.startswith('genre_')]].sort_values(ascending=False).head(3)
        description=', '.join(f"{name[6:]} {share:.1%}" for name,share in genre.items())
        lines.append(f"| {key} | {int(sizes.get(key,0)):,} | {profile.rating_count:.1f} | {profile.mean_rating:.3f} | {profile.activity_span_days:.1f} | {description} |")
    lines+=['',f"Ordinary versus MiniBatch K-Means, fitted to identical sampled users and PCA coordinates: {clusters['ordinary_kmeans']}. Inertia in PCA space is not directly comparable with the archived non-PCA experiment.",'',
            'Genre shares sum to one per user by distributing each rating over its movie genres. They describe rated catalog exposure, not demonstrated liking, viewing histories or demographics. The two-PC plot shows only a projection.','',
            '![Clustering diagnostics](../figures/clustering.png)','',
            '## Controlled scaling','',
            'Fixed 100 trees/depth 4, two threads, seed 42. Preparation includes full warehouse scanning, hash sampling and feature creation. Fit time includes imputation and fitting; timings are single local observations, not distributed scaling evidence.','',
            '| Sample events | Train events | Preparation seconds | Fit seconds | Train rows/second |',
            '|---|---:|---:|---:|---:|']
    for entry in scaling['results']:
        lines.append(f"| {entry['sample_rows']:,} | {entry['train_rows']:,} | {entry['preparation_seconds']:.3f} | {entry['fit_seconds']:.3f} | {entry['training_rows_per_second']:,.0f} |")
    lines+=['','![Scaling measurements](../figures/scaling.png)','','## Reproducibility and limits','',
            'The adjacent run.json records source code hashes, package versions, platform, CPU count, seed and measured stage times. feature_manifest.json records exact split boundaries, feature policy and warehouse ETL run IDs. Predictions, models, preprocessing, assignments and original-unit centroids are saved locally in this run. Historical reports and previously generated features are preserved.','',
            'This implements regression and clustering, the two categories proposed in the progress report. It does not test tag/genome hypotheses from the original proposal. No population-level causal interpretation is supported. The warehouse may have changed since the PDF; current results come from the current read-only warehouse. Repeated experiments on the same holdout are not independent confirmations.','']
    (results/'MINING.md').write_text('\n'.join(lines),encoding='utf-8')
    return {'report':str(results/'MINING.md'),'figures':str(figures)}
