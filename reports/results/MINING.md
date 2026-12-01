# Data mining results

Created: 2026-12-01T11:31:59.528188+00:00. Synthetic: **False**.

## Scope and leakage controls

Read-only source: 20,000,263 warehouse rating events. Regression uses a deterministic 1,000,000-event hash sample chosen before splitting. Clustering describes all 138,493 rating-active users.

Regression predicts observed ratings, not recommendation ranking. User/movie training means and counts use strictly earlier training timestamps within the sample. Same-timestamp peers and future labels are excluded. The first event uses a fixed 3.0 prior. Validation and test features use frozen training aggregates; neither validation nor test labels update them. Imputation fits training data only. MovieLens genres are retrospective catalog descriptors. Current TMDB votes/popularity, tags, genome scores and continuous IDs are excluded. No live API call is needed.

| Split | Events | Minimum epoch | Maximum epoch |
|---|---:|---:|---:|
| train | 700,000 | 822873600 | 1197006160 |
| validation | 150,000 | 1197006285 | 1291600875 |
| test | 150,000 | 1291600926 | 1427777118 |

## Rating regression

Depth 4 or 6 is selected by validation RMSE; 150 histogram trees, learning rate 0.05, seed 42, two CPU threads. Bias regularization uses validation over [5,10,25]. No test-based tuning or random-fold cross-validation is used. Temporal validation preserves the intended time order.

| Model | Test RMSE | Test MAE | Events |
|---|---:|---:|---:|
| Global mean | 1.01596 | 0.78900 | 150,000 |
| Movie mean | 0.96499 | 0.73438 | 150,000 |
| User/movie bias | 0.95703 | 0.72617 | 150,000 |
| XGBoost | 0.96426 | 0.75045 | 150,000 |

XGBoost minus bias clipped RMSE: **+0.00723** (negative favors XGBoost). Selected depth: 6; bias penalty: 10.0.

XGBoost warm-start test support: 6,335; cold-start support: 143,665. Warm means both user and movie were present in the sampled training set. JSON includes warm/cold and unclipped errors.

Paired user-block bootstrap: {'method': 'paired user-block bootstrap MSE(first)-MSE(second)', 'repetitions': 200, 'seed': 42, 'mean_delta_mse': -0.013889515589766215, 'percentile_95_interval': [-0.018053639368753226, -0.009979698633241352], 'comparison': 'unclipped regularized bias minus unclipped XGBoost; negative favors bias'}. The interval applies to the recorded sample and unclipped predictions; it is not proof of universal significance.

![Regression errors, learning curves and importance](mining-figures/regression.png)

## Full-data baseline replication

All 20,000,263 warehouse events are split separately by time: {'train': 14000184, 'validation': 3000039, 'test': 3000040}. Global baseline RMSE/MAE: 1.01774/0.79009; movie-mean RMSE/MAE: 0.95799/0.72983.

These reproduce the progress-report evaluation scope. They must not be compared directly against sampled XGBoost scores because the cohorts, split boundaries and training support differ. Use the sampled comparison table for model conclusions.

## Descriptive user clustering

Median imputation → standardization → PCA retaining at least 95% variance → MiniBatch K-Means. PCA retained 19 of 24 features and 95.71% variance. All-user fitting is descriptive only; clusters are never fed into regression.

Selected K=4 by fixed-sample silhouette: 0.1171; two-seed ARI: 0.2415. Silhouette uses 5,000 users. Small silhouette or unstable ARI limits claims of distinct groups. Cluster numbers have no ordinal meaning.

| Cluster | Users | Mean rating count | Mean rating | Mean activity days | Largest allocated genre shares |
|---|---:|---:|---:|---:|---|
| 0 | 55,996 | 100.7 | 3.635 | 59.5 | Drama 15.8%, Comedy 14.3%, Action 13.2% |
| 1 | 46,841 | 117.9 | 3.674 | 76.1 | Drama 28.1%, Comedy 18.0%, Romance 9.1% |
| 2 | 26,268 | 108.1 | 3.582 | 70.5 | Comedy 23.1%, Drama 16.9%, Romance 9.0% |
| 3 | 9,388 | 639.0 | 3.473 | 1968.2 | Drama 21.0%, Comedy 17.4%, Thriller 9.5% |

Ordinary versus MiniBatch K-Means, fitted to identical sampled users and PCA coordinates: {'sample_users': 5000, 'seconds': 0.016474338000080024, 'inertia': 83938.49512228479, 'comparison': 'same sampled users and PCA coordinates', 'minibatch_seconds': 0.012583798999912688, 'minibatch_inertia': 84519.23197530727, 'label_agreement_ari': 0.7336371684678779}. Inertia in PCA space is not directly comparable with the archived non-PCA experiment.

Genre shares sum to one per user by distributing each rating over its movie genres. They describe rated catalog exposure, not demonstrated liking, viewing histories or demographics. The two-PC plot shows only a projection.

![Clustering diagnostics](mining-figures/clustering.png)

## Controlled scaling

Fixed 100 trees/depth 4, two threads, seed 42. Preparation includes full warehouse scanning, hash sampling and feature creation. Fit time includes imputation and fitting; timings are single local observations, not distributed scaling evidence.

| Sample events | Train events | Preparation seconds | Fit seconds | Train rows/second |
|---|---:|---:|---:|---:|
| 100,000 | 70,000 | 8.448 | 0.489 | 143,112 |
| 500,000 | 350,000 | 18.930 | 3.252 | 107,610 |
| 1,000,000 | 700,000 | 33.816 | 7.571 | 92,457 |

![Scaling measurements](mining-figures/scaling.png)
