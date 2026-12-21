import sqlite3,numpy as np,pandas as pd,json
from sklearn.mixture import GaussianMixture
from sklearn.metrics import adjusted_rand_score,balanced_accuracy_score
from sklearn.tree import DecisionTreeClassifier
from itertools import combinations
P='/mnt/data/seoul_segments_final.gpkg'; cols=['green_s','water_s','curve_s','tree_s','smooth_s','culture_s']
with sqlite3.connect('file:'+P+'?mode=ro',uri=True) as c:
 x=pd.read_sql_query('select '+','.join(cols)+' from seoul_segments_final',c).to_numpy()
rs=np.random.default_rng(222); val=rs.choice(len(x),size=10000,replace=False)
res=[]
configs=[('spherical4_ninit8',4,'spherical',8,1e-4),('spherical4_ninit12',4,'spherical',12,1e-4),('spherical4_reg1e3',4,'spherical',8,1e-3),('spherical3_ninit8',3,'spherical',8,1e-4),('diag4_ninit8',4,'diag',8,1e-3)]
for name,k,cov,ninit,reg in configs:
 pred=[]; bic=[]
 for seed in [4,14,24]:
  tr=np.random.default_rng(seed).choice(len(x),size=20000,replace=False)
  m=GaussianMixture(n_components=k,covariance_type=cov,n_init=ninit,reg_covar=reg,max_iter=180,random_state=seed).fit(x[tr]);pred.append(m.predict(x[val]));bic.append(m.bic(x[val]))
 aris=[adjusted_rand_score(a,b) for a,b in combinations(pred,2)]
 z=(x[val][:,[1,3,5]]>0).astype('int8');perm=np.random.default_rng(42).permutation(len(val));a,b=np.array_split(perm,2);dc=DecisionTreeClassifier(max_depth=3,random_state=42).fit(z[a],pred[0][a]);ba=balanced_accuracy_score(pred[0][b],dc.predict(z[b])); shares=np.bincount(pred[0],minlength=k)/len(val)
 r={'name':name,'ari':np.round(aris,4).tolist(),'mean_ari':round(float(np.mean(aris)),4),'zero_bal_acc':round(float(ba),4),'shares':np.round(shares,3).tolist(),'bic_mean':round(float(np.mean(bic)),1)}
 print(r,flush=True);res.append(r)
open('/mnt/data/DrivePick_GMM_최종검증_20261120/gmm_tuning.json','w').write(json.dumps(res,indent=2))
