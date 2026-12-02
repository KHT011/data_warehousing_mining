"""Run the notebook 03 rating models on the progress report's full warehouse split."""
import numpy as np
import pandas as pd
import xgboost as xgb

from etl.load import connect
from mining.evaluation import metrics
from mining.notebook import start_run


def history_features(keys, times, ratings, ntrain, fallback):
    """Prefix differences within each key exclude every rating at the target timestamp."""
    train_keys = keys[:ntrain]
    order = np.argsort(train_keys, kind='stable')
    ids = train_keys[order]
    ts = times[order]
    positions = np.arange(ntrain)
    new_key = np.r_[True, ids[1:] != ids[:-1]]
    key_start = np.maximum.accumulate(np.where(new_key, positions, 0))
    new_time = new_key | np.r_[True, ts[1:] != ts[:-1]]
    time_start = np.maximum.accumulate(np.where(new_time, positions, 0))
    prefix = np.r_[0., np.cumsum(ratings[order], dtype=np.float64)]
    counts = np.bincount(train_keys, minlength=int(keys.max()) + 1)
    sums = np.bincount(train_keys, weights=ratings[:ntrain], minlength=len(counts))
    count = counts[keys].astype('float32')
    mean = np.divide(sums, counts, out=np.full(len(counts), fallback[-1], dtype=float),
                     where=counts > 0)[keys].astype('float32')
    count[order] = time_start - key_start
    mean[order] = np.divide(prefix[time_start] - prefix[key_start], count[order],
                            out=fallback[order].copy(), where=count[order] > 0)
    return mean, count


def main():
    cfg, results = start_run('full_regression')
    with connect(cfg, read_only=True) as con:
        cuts = con.execute('SELECT quantile_disc(epoch(rating_timestamp), [.70,.85]) FROM FactRatings').fetchone()[0]
        data = con.execute("""SELECT user_key::INT u, movie_key::INT m, rating::FLOAT y,
            epoch(rating_timestamp)::BIGINT ts, year(rating_timestamp)::SMALLINT yr,
            month(rating_timestamp)::TINYINT mo, (isodow(rating_timestamp)-1)::TINYINT dow
            FROM FactRatings ORDER BY rating_timestamp,rating_event_id""").fetchnumpy()
        catalog = con.execute("""SELECT movie_key, release_year, genre_name FROM DimMovie
            JOIN BridgeMovieGenre USING(movie_key) JOIN DimGenre USING(genre_key)""").fetchdf()
    u, m, y, ts = (data[k] for k in ('u','m','y','ts'))
    n, end = ts.searchsorted(cuts)
    val, test = slice(n,end), slice(end,None)
    sizes = [int(n),int(end-n),int(len(y)-end)]
    print('Rows (train, validation, test)', sizes, flush=True)
    pd.DataFrame({'split': ['train', 'validation', 'test'], 'ratings': sizes,
                  'first_utc': pd.to_datetime(ts[[0,n,end]],unit='s',utc=True),
                  'last_utc': pd.to_datetime(ts[[n-1,end-1,-1]],unit='s',utc=True)
                  }).to_csv(results/'chronological_splits.csv', index=False)
    avg = y[:n].mean(dtype='float64')
    scores = {}
    def record(name, prediction):
        scores[name] = metrics(y[test], np.clip(prediction,.5,5))
        print(name, scores[name], flush=True)
    record('Global mean', avg)
    fallback = np.full(len(y), avg, dtype='float64')
    _, starts, repeats = np.unique(ts[:n], return_index=True, return_counts=True)
    prior_sum = np.r_[0.,np.cumsum(y[:n],dtype='float64')][starts]
    fallback[:n] = np.repeat(np.divide(prior_sum, starts, out=np.full(len(starts),3.),where=starts>0),repeats)
    um, uc = history_features(u,ts,y,n,fallback)
    mm, mc = history_features(m,ts,y,n,fallback)
    record('Movie mean', mm[test])
    U, M = u[:n], m[:n]
    nu = np.bincount(U,minlength=int(u.max())+1)
    nm = np.bincount(M,minlength=int(m.max())+1)
    centered = y[:n].astype('float64') - avg
    best = np.inf
    for penalty in (5,10,25):
        mb = np.zeros(len(nm))
        for _ in range(10):
            ub = np.bincount(U,centered-mb[M],minlength=len(nu))/(nu+penalty)
            mb = np.bincount(M,centered-ub[U],minlength=len(nm))/(nm+penalty)
        loss = metrics(y[val],avg+ub[u[val]]+mb[m[val]])['rmse']
        if loss < best:
            best, best_bias, best_penalty = loss,(ub,mb),penalty
    ub,mb = best_bias
    record('User/movie bias',avg+ub[u[test]]+mb[m[test]])
    movies = catalog.drop_duplicates('movie_key').set_index('movie_key')
    years = movies.release_year.reindex(range(len(nm))).to_numpy(dtype='float32',na_value=np.nan)
    genres = pd.crosstab(catalog.movie_key,catalog.genre_name).reindex(range(len(nm)),fill_value=0)
    flags = genres.loc[:,genres.to_numpy()[nm>0].any(axis=0)].to_numpy(dtype='float32')
    release = years[m]
    age = data['yr']-release
    missing = np.isnan(age)
    cols = [um,mm,uc,mc,data['yr'],data['mo'],data['dow'],release,age,age<0,missing]
    indicators = [missing,missing] if missing[:n].any() else []
    for column in (age,release):
        column[missing] = np.nanmedian(column[:n])
    def matrix(rows, ref=None):
        numeric = [col[rows] for col in cols]
        features = np.column_stack([*numeric,flags[m[rows]],*[col[rows] for col in indicators]]).astype('float32',copy=False)
        return xgb.QuantileDMatrix(features,label=y[rows],ref=ref,nthread=4)
    train_matrix = matrix(slice(0,n))
    validation_matrix = matrix(val,train_matrix)
    trials = []
    best = np.inf
    for depth in (4,6):
        model = xgb.train(dict(max_depth=depth,eta=.05,subsample=.8,colsample_bytree=.8,
                               objective='reg:squarederror',tree_method='hist',seed=42,nthread=4),
                          train_matrix,num_boost_round=150)
        loss = metrics(y[val],model.predict(validation_matrix))['rmse']
        trials.append((depth,loss))
        print('Depth and validation RMSE',depth,loss,flush=True)
        if loss < best:
            best, selected = loss, model
    record('XGBoost',selected.predict(matrix(test,train_matrix)))
    pd.DataFrame.from_dict(scores,orient='index').to_csv(results/'model_comparison.csv',index_label='model')
    pd.DataFrame(trials,columns=['depth','validation_rmse']).to_csv(results/'validation.csv',index=False)
    print('Cutoffs (epoch seconds)',cuts,'bias penalty',best_penalty,'results',results,flush=True)


if __name__ == '__main__':
    main()
