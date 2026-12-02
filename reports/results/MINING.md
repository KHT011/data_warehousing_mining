# Mining results — lecture-based protocol 2

Created: 2026-12-02T06:54:16.644633+00:00. Synthetic: **False**.

**Exploratory evaluation:** earlier test results were already examined. Settings were frozen before fitting; validation selects parameters. This is not independent confirmation. Unfavorable outcomes are retained.

## KDD: selection, transformation and task definition

The warehouse contains 20,000,263 ratings. The deterministic cohort contains 1,000,000 events; the original chronological test boundary and seed 42 are retained. Regression is predictive mining; user clustering is descriptive mining.

Training features use all warehouse events strictly earlier than each sampled training timestamp, excluding simultaneous ratings and the target. Each validation fold freezes history at its training cutoff. Test history is frozen at the outer 70% cutoff. Median imputation is fitted within each fold. Smoothed means use a 20-rating prior, with a fixed 3.0 fallback before any history. Current TMDB engagement, future tags and genome features are excluded. MovieLens genres remain retrospective catalog descriptors.

| Fold | Sampled training events | Validation events | Historical source events | Training cutoff epoch | Validation end epoch |
|---|---:|---:|---:|---:|---:|
| fold-1 | 550,000 | 150,000 | 10,994,527 | 1116978608 | 1197006285 |
| fold-2 | 700,000 | 150,000 | 13,997,765 | 1197006285 | 1291600926 |

## Predictive mining: XGBoost regression

Two expanding temporal folds select depth 3 or 6 by pooled validation MSE. XGBoost uses shrinkage 0.05, L2 regularization 10, min-child-weight 20, subsampling 0.8 and at most 600 trees, with 30-round early stopping. Selected depth: **6**; selected trees: **63**. This controls overfitting without shuffled K-fold validation. Tree splits optimize squared-error loss; Gini and classification information gain are not regression metrics.

Bias fits 13,997,765 full-history labels; XGBoost fits 700,000 sampled examples enriched with that history. Both use the same permitted historical period, but supervised fit-row budgets differ. Bias penalty is validation-selected from 5, 10 and 25.

| Model | Cohort | Events | RMSE | MAE |
|---|---|---:|---:|---:|
| global_mean | overall | 150,000 | 1.01585 | 0.78898 |
| global_mean | warm | 6,556 | 0.93669 | 0.71384 |
| global_mean | cold | 143,444 | 1.01932 | 0.79241 |
| movie_mean | overall | 150,000 | 0.95887 | 0.72998 |
| movie_mean | warm | 6,556 | 0.83412 | 0.62996 |
| movie_mean | cold | 143,444 | 0.96419 | 0.73455 |
| bias | overall | 150,000 | 0.95642 | 0.72534 |
| bias | warm | 6,556 | 0.80376 | 0.60306 |
| bias | cold | 143,444 | 0.96282 | 0.73093 |
| xgboost | overall | 150,000 | 0.95643 | 0.74281 |
| xgboost | warm | 6,556 | 0.79835 | 0.60699 |
| xgboost | cold | 143,444 | 0.96304 | 0.74902 |

Known-user/movie (warm) requires both keys in the full training history; all remaining test events are cold-start. Overall is primary: improvements in a subgroup do not imply population-wide improvement.

### Hypothesis: better rating prediction

XGBoost improves both primary error measures over: global_mean.
Improvement over global/movie averages supports only the tested history/genre aspect of the prediction hypothesis. Superiority over regularized bias is a stronger, separate claim. The original tag/genome hypothesis is not tested.

| Reference | MSE(reference) − MSE(XGBoost) | User-block bootstrap 95% interval |
|---|---:|---|
| global_mean | 0.117190 | [0.11093346218883014, 0.12345702142824] |
| movie_mean | 0.004666 | [0.001385977104993429, 0.008636172166875261] |
| bias | -0.000022 | [-0.0033273093452541613, 0.003209622552774287] |

Positive differences favor XGBoost. Confidence intervals use 200 paired user-block bootstrap resamples and clipped predictions. Subgroup intervals are in regression.json. These intervals do not account for adaptation after the previous experiment.

![Regression evidence](mining-figures/regression.png)

## Descriptive mining: genre preference and EM

All 138,493 rating-active users are accounted for: 138,403 informative profiles, 90 zero-affinity profiles, and 90 total unassigned records. Zero affinity uses tolerance 1e-12 and label -1; it is not invented as a preference cluster.

For each genre, aggregate (rating − user mean) through genre allocation weights and divide by genre_weight+5. L2 normalization emphasizes vector direction rather than activity magnitude; PCA retains at least 95% variance. EM and MiniBatch K-Means use identical PCA coordinates. PCA is fitted to all informative users for descriptive use only; no clustering feature enters prediction.

Status: **segmented**. Primary EM components: **8**. PCA details: {'components': 16, 'retained_variance': 0.9630896615176101, 'explained_variance_ratio': [0.1615805692754946, 0.1339217847506659, 0.10491436791431129, 0.08111305596179944, 0.07274227691250237, 0.062139605011499795, 0.047054045032832274, 0.04587472805358948, 0.043864207372667066, 0.04200884343965953, 0.037721497938123016, 0.031998307709582834, 0.027831234406946608, 0.027545072705429004, 0.024755835170172734, 0.018024229862334217]}.

EM fits diagonal Gaussian mixtures to up to 20,000 deterministic users and assigns all informative users with soft memberships. Components 1,2,3,4,5,6,8 are compared by BIC; one component is allowed. K-Means is a reference selected by silhouette over K=2,3,4,5,6,8. Assessment uses up to 5,000 fixed users.

| Algorithm | K | Silhouette ↑ | Davies–Bouldin ↓ | Calinski–Harabasz ↑ | Seed ARI | Mean bootstrap ARI | Failed bootstrap fits |
|---|---:|---:|---:|---:|---:|---:|---:|
| em | 8 | 0.0158 | 2.8559 | 220.6465 | 0.9749 | 0.6886 | 0 |
| kmeans | 2 | 0.1131 | 2.8383 | 598.5752 | 0.3313 | 0.3666 | 0 |

### Hypothesis: distinct preference groups

Internal validation measures compactness and separation, not accuracy against true classes. ARI measures agreement between fits, not external validation. Interpret cluster sizes, silhouette and converged seed/bootstrap agreement together. A partition alone does not establish natural user types. One EM component provides no evidence for distinct groups; overlapping soft membership is not proof of separation. Small or unstable components remain limitations, not results to discard. Five bootstrap refits are exploratory diagnostics, not a confidence interval.

Convergence and iteration counts are recorded for every EM fit, alternate seed and bootstrap refit. Unconverged refits are excluded from ARI averages and their failure counts are retained. One-component agreement is reported as undefined rather than perfect stability.

EM selected 8 components. Its sampled silhouette is 0.015779003265723075; seed ARI is 0.9748518593706107; bootstrap mean ARI is 0.6885943952107658 from 5 usable refits.

The same-geometry K-Means reference has silhouette 0.11311412635809402 and seed ARI 0.3313373938545687. Compare separation and stability jointly; improvement in only one is a trade-off, not uniform superiority.

Mean maximum EM membership is 0.7812. These probabilities describe the fitted mixture, not confidence that real user types exist.

| EM component | Users | Mean rating count | Mean rating | Largest positive genre affinities |
|---|---:|---:|---:|---|
| 0 | 10,722 | 76.0 | 3.650 | Action +0.139, Adventure +0.117, Sci-Fi +0.104 |
| 1 | 11,822 | 193.3 | 3.596 | Drama +0.152, Crime +0.136, War +0.103 |
| 2 | 10,679 | 461.2 | 3.507 | Documentary +0.276, War +0.172, Drama +0.165 |
| 3 | 8,788 | 212.7 | 3.632 | Drama +0.136, Crime +0.118, War +0.107 |
| 4 | 40,760 | 120.9 | 3.661 | Crime +0.052, War +0.028, Mystery +0.026 |
| 5 | 22,550 | 81.6 | 3.609 | Drama +0.180, Crime +0.131, Thriller +0.081 |
| 6 | 17,532 | 108.5 | 3.653 | Drama +0.124, War +0.075, Animation +0.058 |
| 7 | 15,550 | 92.0 | 3.621 | Drama +0.172, Romance +0.096, War +0.054 |

Affinity is relative to a user’s own rating mean, not evidence of viewing or a causal preference. Profiles are descriptive and may overlap.

![Clustering evidence](mining-figures/clustering.png)

## Runtime and throughput

Nested deterministic subsamples of the prepared 1M cohort, fixed original split boundaries. Preparation is subset selection and imputation; full warehouse feature preparation is measured once in the features stage. Single local observations, not distributed scaling.

| Prepared sample events | Training events | Subset/imputation seconds | Fit seconds | Training rows/second |
|---|---:|---:|---:|---:|
| 100,000 | 70,071 | 0.415 | 0.429 | 163,431 |
| 500,000 | 350,251 | 2.317 | 1.955 | 179,144 |
| 1,000,000 | 700,000 | 5.630 | 4.596 | 152,312 |

![Scaling evidence](mining-figures/scaling.png)

## Separate full-data baseline replication

All-event chronological test support: {'train': 14000184, 'validation': 3000039, 'test': 3000040}. Global mean RMSE/MAE: 1.01774/0.79009; movie mean: 0.95799/0.72983. These scores are a separate cohort and are not directly compared with sampled XGBoost scores.

## Reproducibility and boundaries

The latest reports/results/mining.json index points to the isolated run directory. Its run.json contains the frozen protocol, source hashes, environment, measured stage times and warehouse checksums. Detailed fold manifests, predictions, models, preprocessing, soft memberships, assignments and profiles stay in that run. Previous published evidence is archived before replacement.

Lecture concepts used: KDD, predictive/descriptive mining, representation, normalization, regularization, overfitting, temporal validation, EM, soft membership, internal validation, bootstrap and confidence intervals. No classification accuracy, ROC-AUC, Gini, Hopkins test or textbook gap statistic is claimed. Tag/genome claims remain untested.
