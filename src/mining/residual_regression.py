"""Fit the two XGBoost correction models used in the H3 follow-up notebook."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from xgboost import XGBRegressor

from mining.evaluation import metrics


def compare_corrections(data_path, results, seed):
    data = pd.read_parquet(data_path)
    train = data[data.split == 'train']
    validation = data[data.split == 'validation']
    test = data[data.split == 'test']
    predictors = data.columns.drop(['rating_event_id', 'split', 'rating'])
    residual = train.rating - train.bias_prediction
    predictions = test[['rating_event_id']].copy()
    trials = []
    for name, columns in [('Bias + correction', predictors.drop('genre_preference')),
                          ('Bias + correction + genre preference', predictors)]:
        best_rmse = np.inf
        for depth in (2, 4):
            model = XGBRegressor(n_estimators=150, max_depth=depth, learning_rate=.05,
                                 objective='reg:squarederror', tree_method='hist',
                                 random_state=seed, n_jobs=2)
            model.fit(train[columns], residual)
            corrected = (validation.bias_prediction + model.predict(validation[columns])).clip(.5, 5)
            score = metrics(validation.rating, corrected)['rmse']
            trials.append({'model': name, 'depth': depth, 'validation_rmse': score})
            if score < best_rmse:
                best_model, best_rmse = model, score
        predictions[name] = (test.bias_prediction + best_model.predict(test[columns])).clip(.5, 5)
    pd.DataFrame(trials).to_csv(results / 'residual_validation.csv', index=False)
    predictions.to_parquet(results / 'residual_predictions.parquet', index=False)


if __name__ == '__main__':
    compare_corrections(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]))
