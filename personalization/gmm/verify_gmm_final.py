"""DrivePick GMM independent checks. Read-only input; no original file replacement.
Run: python verify_gmm_final.py --segments seoul_segments_final.gpkg
"""
from __future__ import annotations
import argparse, json, sqlite3, struct, csv
from pathlib import Path
from itertools import combinations
import numpy as np
import pandas as pd
from sklearn.mixture import GaussianMixture
from sklearn.metrics import balanced_accuracy_score, adjusted_rand_score, normalized_mutual_info_score
from sklearn.tree import DecisionTreeClassifier
from scipy.stats import chi2_contingency

C=['green_s','water_s','curve_s','tree_s','smooth_s','culture_s']
ZERO=['water_s','tree_s','culture_s']

def zero_prediction(x,lab,seed=11):
    r=np.random.default_rng(seed).permutation(len(lab)); a,b=np.array_split(r,2)
    z=(x[:,[1,3,5]]>0).astype('int8')
    t=DecisionTreeClassifier(max_depth=3,random_state=seed).fit(z[a],lab[a]); pr=t.predict(z[b]);
    return dict(balanced_accuracy=round(float(balanced_accuracy_score(lab[b],pr)),4),accuracy=round(float((lab[b]==pr).mean()),4),chance_balanced_accuracy=round(1/len(np.unique(lab)),4))

def gpkg_centroid(raw):
    # GPKG header: GP, version, flags, srs_id; envelope indicator in flags bits 1..3
    if not raw or raw[:2]!=b'GP':return None
    flag=raw[3]; n={0:0,1:32,2:48,3:48,4:64}.get((flag>>1)&7)
    if n is None:return None
    from shapely import from_wkb
    try:
        g=from_wkb(raw[8+n:]); p=g.centroid
        return (float(p.x),float(p.y))
    except Exception:return None

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--segments',type=Path,default=Path('seoul_segments_final.gpkg'));ap.add_argument('--out',type=Path,default=Path('gmm_final_audit'));ap.add_argument('--train',type=int,default=20000);ap.add_argument('--geo-sample',type=int,default=12000);args=ap.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(f'file:{args.segments.resolve().as_posix()}?mode=ro',uri=True) as db:
        tab=db.execute("SELECT table_name FROM gpkg_contents WHERE data_type='features'").fetchone()[0]
        q=','.join('"'+c+'"' for c in ['fid','id','u','v','highway','road_rank','speed_est','is_tunnel','length',*C])
        df=pd.read_sql_query(f'SELECT {q} FROM "{tab}"',db)
    X=df[C].to_numpy('float64');N=len(df)
    if not np.isfinite(X).all():raise ValueError('Feature NaN/Inf found')
    if ((X<0)|(X>1)).any():raise ValueError('Feature out of range')
    rng=np.random.default_rng(20261120)
    train=rng.choice(N,size=min(args.train,N//2),replace=False)
    models={
      'original_diag3':GaussianMixture(n_components=3,covariance_type='diag',reg_covar=1e-4,max_iter=130,n_init=2,random_state=42),
      'six_diag6':GaussianMixture(n_components=6,covariance_type='diag',reg_covar=1e-4,max_iter=130,n_init=2,random_state=42),
      'candidate_spherical4':GaussianMixture(n_components=4,covariance_type='spherical',reg_covar=1e-4,max_iter=160,n_init=2,random_state=42),
      'final_spherical3':GaussianMixture(n_components=3,covariance_type='spherical',reg_covar=1e-4,max_iter=180,n_init=8,random_state=42)
    }
    result={'source':str(args.segments),'n_segments':N,'feature_order':C,'feature_zero_pct':{c:round(float((df[c]==0).mean()*100),2) for c in C},'feature_missing':{c:int(df[c].isna().sum()) for c in C},'training_n':len(train),'models':{}}
    labs={}
    for key,m in models.items():
        print('[fit]',key,flush=True);m.fit(X[train]);l=m.predict(X).astype(np.int8);labs[key]=l
        sizes=np.bincount(l,minlength=m.n_components)
        row={'cluster_sizes':[int(v) for v in sizes], 'cluster_shares_pct':[round(float(v/N*100),2) for v in sizes], 'zero_only':zero_prediction(X,l)}
        row['cluster_mean_features']=df.groupby(l)[C].mean().round(4).to_dict(orient='index')
        row['cluster_zero_pct']=df.groupby(l)[ZERO].agg(lambda s:round(float((s==0).mean()*100),2)).to_dict(orient='index')
        # Independent OSM highway categorization, not among GMM inputs.
        high=df.highway.fillna('unknown').astype(str).str.replace(';.*','',regex=True)
        common=high.value_counts().head(9).index
        high=high.where(high.isin(common),'other')
        ct=pd.crosstab(pd.Series(l,name='cluster'),high)
        chi2,p,dof,exp=chi2_contingency(ct)
        cramer=float(np.sqrt((chi2/N)/max(1,min(ct.shape[0]-1,ct.shape[1]-1))))
        row['osm_highway_assoc']={'cramers_v':round(cramer,4),'chi2_p_value':float(p),'contingency_counts':ct.to_dict(orient='index'),'per_cluster_pct':(ct.div(ct.sum(axis=1),axis=0)*100).round(2).to_dict(orient='index')}
        row['osm_road_rank_means']=df.groupby(l).road_rank.mean().round(3).to_dict()
        row['osm_speed_est_means']=df.groupby(l).speed_est.mean().round(2).to_dict()
        row['osm_tunnel_rates_pct']=(df.groupby(l).is_tunnel.mean()*100).round(2).to_dict()
        # Does zero signature FORCE cluster? quantify variety within most common zero pattern
        z=(df[ZERO].to_numpy()==0).astype('int8')
        patterns=pd.Series([''.join(map(str,v)) for v in z]); pat=patterns.value_counts().index[0]
        sel=(patterns==pat).to_numpy(); zfreq=np.bincount(l[sel],minlength=m.n_components)
        row['dominant_zero_pattern']={'columns':ZERO,'pattern_1_is_zero':pat,'n':int(sel.sum()),'cluster_distribution_pct':(zfreq/zfreq.sum()*100).round(2).tolist(),'nontrivial_clusters_gt5pct':int(np.sum(zfreq/zfreq.sum()>.05))}
        result['models'][key]=row
        print('   zero-balanced',row['zero_only']['balanced_accuracy'],'highway Cramer V',row['osm_highway_assoc']['cramers_v'],flush=True)
    # Fair held-out repeat stability on identical source and fixed evaluation subset
    hold=rng.choice(N,size=min(12000,N),replace=False)
    for key in ['six_diag6','candidate_spherical4','final_spherical3']:
        arr=[]
        for s in [7,17,27]:
            tr=np.random.default_rng(s).choice(N,size=min(args.train,N//2),replace=False)
            m=GaussianMixture(n_components=models[key].n_components,covariance_type=models[key].covariance_type,reg_covar=1e-4,max_iter=180,n_init=(8 if key=='final_spherical3' else 2),random_state=s).fit(X[tr])
            arr.append(m.predict(X[hold]))
        aris=[adjusted_rand_score(a,b) for a,b in combinations(arr,2)]
        result['models'][key]['retraining_ari']={'pairwise':np.round(aris,4).tolist(),'mean':round(float(np.mean(aris)),4)}
    # Geo coordinates from actual geometry in source (not feature proxies)
    ids=np.random.default_rng(99).choice(N,size=min(args.geo_sample,N),replace=False)
    fids=df.fid.iloc[ids].tolist()
    geo={}
    with sqlite3.connect(f'file:{args.segments.resolve().as_posix()}?mode=ro',uri=True) as db:
        tab=db.execute("SELECT table_name FROM gpkg_contents WHERE data_type='features'").fetchone()[0]
        for start in range(0,len(fids),800):
            batch=fids[start:start+800]
            sql=f'SELECT fid,geom FROM "{tab}" WHERE fid IN ('+','.join('?'*len(batch))+')'
            for fid,raw in db.execute(sql,batch):
                p=gpkg_centroid(raw)
                if p:geo[int(fid)]=p
    # Derive coordinate CRS and plot; GPKG may use EPSG:5179, transform to lon lat.
    with sqlite3.connect(f'file:{args.segments.resolve().as_posix()}?mode=ro',uri=True) as db:
        tab=db.execute("SELECT table_name FROM gpkg_contents WHERE data_type='features'").fetchone()[0]
        srs=db.execute('SELECT srs_id FROM gpkg_geometry_columns WHERE table_name=?',(tab,)).fetchone()[0]
    xy=np.array([geo.get(int(f),[np.nan,np.nan]) for f in fids])
    from pyproj import Transformer
    if srs!=4326:
        xx,yy=Transformer.from_crs(f'EPSG:{srs}','EPSG:4326',always_xy=True).transform(xy[:,0],xy[:,1]);xy=np.c_[xx,yy]
    okay=np.isfinite(xy).all(axis=1) & (xy[:,0]>125)&(xy[:,0]<129)&(xy[:,1]>36)&(xy[:,1]<39)
    kept=ids[okay];xy=xy[okay]
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,axs=plt.subplots(1,3,figsize=(18,6),layout='constrained')
    for ax,key in zip(axs,['six_diag6','candidate_spherical4','final_spherical3']):
        sc=ax.scatter(xy[:,0],xy[:,1],c=labs[key][kept],s=1.7,cmap='tab10',alpha=.65,vmin=0,vmax=models[key].n_components-1,rasterized=True)
        ax.set_title(key+' (geographic sample, cluster IDs)');ax.set_xlabel('longitude');ax.set_ylabel('latitude');fig.colorbar(sc,ax=ax,shrink=.65)
    fig.savefig(args.out/'gmm_spatial_clusters.png',dpi=155);plt.close(fig)
    result['geographic_check']={'crs':srs,'sample_valid':int(len(kept)),'bounds_lonlat':[round(float(xy[:,0].min()),4),round(float(xy[:,1].min()),4),round(float(xy[:,0].max()),4),round(float(xy[:,1].max()),4)],'map':'gmm_spatial_clusters.png'}
    # City-wide spatial bins for geometry plausibility; not an external ground truth
    if len(kept)>0:
        bins=np.floor((xy-np.array([126.7,37.35]))/np.array([.03,.03])).astype(int)
        grid=pd.Series([f'{a},{b}' for a,b in bins])
        groups=grid.value_counts(); selection=grid.isin(groups[groups>=25].index)
        for key in labs:
            ctab=pd.crosstab(grid[selection],pd.Series(labs[key][kept],index=grid.index)[selection]);
            prop=ctab.div(ctab.sum(axis=1),axis=0)
            result['models'][key]['geographic_grid_dominant_cluster_mean_share_pct']=round(float(prop.max(axis=1).mean()*100),2)
    csvfile=args.out/'cluster_profiles.csv'
    rows=[]
    for key,r in result['models'].items():
        for ci in range(len(r['cluster_sizes'])):
            d={'model':key,'cluster':ci,'segment_count':r['cluster_sizes'][ci],'segment_pct':r['cluster_shares_pct'][ci]}
            d.update({k:float(v) for k,v in r['cluster_mean_features'][ci].items()})
            d.update({k+'_zero_pct':float(v) for k,v in r['cluster_zero_pct'][ci].items()})
            d['speed_est_mean']=r['osm_speed_est_means'].get(ci)
            rows.append(d)
    pd.DataFrame(rows).to_csv(csvfile,index=False,encoding='utf-8-sig')
    (args.out/'gmm_final_validation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
    print('[DONE]',args.out,flush=True)

if __name__=='__main__': main()
