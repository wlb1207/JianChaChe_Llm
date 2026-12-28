"""Residual Gaussian processes and strictly bridge-held-out prediction audits.

All feature extraction precedes static response and forced-response recovery.
An admitted observation is local to its trial. Assimilation errors are labelled
separately from cross-validated errors.
"""
from dataclasses import dataclass
import numpy as np
from scipy.linalg import cho_factor,cho_solve
from scipy.spatial.distance import cdist
from scipy.special import ndtr
from ..ansys_compiler import require, seal

CHANNELS=('stress_mpa','live_arm_ratio','broadband_frf_z','broadband_frf_y','lambda_cr','wheel_kn')
FEATURE_NAMES=('span_mm','cantilever_ratio','truss_depth_mm','root_depth_delta_mm','rail_count',
               'mass_t','framing_mode','portal_stays','web_topology','f1_walk_hz','f2_hz',
               'material_regime','rated_kn','wheel_limit_kn','work_pa','root_area_mm2',
               'web_area_mm2','leg_area_mm2','sway_bays','seat_kn_mm','grade_limit_mpa','outer_weak_I_mm4')
MODELS=('Raw_Analytical_Basis','Ridge_Poly','Pure_GP_NoPrior','RandomForest','PI-GP')
LOWER=4
CATEGORICAL=(6,7,8,11)
FLOOR=np.array([2.,.015,.10,.10,.12,.15])
SCALE=np.array([250.,1.,6.,6.,2.,18.])
STANDARD_LIMITS=np.array([250.,1.,6.,6.,2.,18.])
SUPPORT_BAR=1.25
SIGMA_BAR=.25


def feature_vector(graph, metrics, mass_t=None, material_regime=None):
    from ..m1_physics import graph_dsl as dsl
    arms=metrics.get('arms')
    if arms is None:
        l=dsl.layout(graph,graph.bindings()[0])
        arms=[abs(side['base_x']-rail) for side,rail in
              zip(l['sides'].values(),(l['rails'][0],l['rails'][-1]))]
    web=tuple(graph.web_topology) or ('pratt',)*3
    patterns=('pratt','warren','x_brace','k_brace')
    web_code=sum(patterns.index(w)*4**j for j,w in enumerate(web))
    zones=dict(graph.zones)
    mat=material_regime or ('custom_hybrid' if graph.materials else
                            'hybrid' if zones['deck_walkway']=='6082-T6' else 'steel')
    hz=metrics['hz'] if 'hz' in metrics else (metrics['f1_walk_hz'],metrics['f2_hz'])
    def area(dims):
        w,h,t=dims
        return w*h-(w-2*t)*(h-2*t)
    h,b,t=graph.outer
    outer_weak=(h*b**3-(h-2*t)*(b-2*t)**3)/12
    return np.array([graph.bridge.span,max(arms)/graph.bridge.span,graph.depth,graph.root_depth_delta_mm,
                     len(graph.rails.positions),mass_t if mass_t is not None else metrics['kg']/1000,
                     ('uniform','haunched_root','fish_belly').index(graph.framing_mode),
                     ('none','transverse_x','longitudinal_z','spatial_xz').index(graph.portal_stays),
                     web_code,hz[0],hz[1],('steel','hybrid','custom_hybrid','aluminum').index(mat),
                     graph.rated_capacity_kn,graph.bridge.wheel_kn,graph.bridge.work_pa,area(graph.root),
                     area(graph.web),area(graph.leg),graph.sway_bays,graph.rails.kn_mm,
                     graph.registry()[zones['root_truss']].limit(False),outer_weak],float)


def target_vector(row):
    return np.array([row[k] for k in CHANNELS],float)


def limits(x):
    values=STANDARD_LIMITS.copy()
    if len(x)>13:
        values[-1]=x[13]
    return values


def physics_prior(X):
    """Unfitted simply supported/cantilever truss and unit-force two-mode estimates.

    Equal gravity share per rail, eccentric live load on one arm, two parallel
    trusses with two chords each. Frequencies in Hz cancel the angular factors.
    This deliberately crude analytical mean omits interaction and wind moments.
    """
    X=np.atleast_2d(X).astype(float)
    span,ratio,depth,extra,n,mass=X[:,:6].T
    arm=np.maximum(span*ratio,1.)
    depth=depth+extra
    live=X[:,12] if X.shape[1]>12 else np.full(len(X),15.)
    area=X[:,15] if X.shape[1]>15 else mass*1e6/(7.85*4*span/1000)
    dead=mass*9.80665
    moment=(dead*arm/(2*span)+live)*arm*1000
    stress=moment/(2*area*depth)
    EI=206000*area*depth**2
    defl=live*1000*arm**3/(3*EI)
    response=[]
    for row in X:
        hz=np.maximum(row[9:11],.01)
        f=np.clip(hz/np.sqrt(1-2*.02**2),1.35,3.30)
        modal=np.abs(-f*f/(hz*hz-f*f+.04j*hz*f))
        response.append(modal*2/row[5])
    z,y=np.asarray(response).T
    # Weak outer chord in compression over an idealized two-panel unbraced run.
    weak_I=X[:,21] if X.shape[1]>21 else area*80**2/12
    unbraced=np.minimum(2*depth,np.maximum(span/(2*n),depth))
    euler=np.pi**2*206000*weak_I/unbraced**2
    buck=euler/np.maximum(moment/(2*depth),1.)
    wheel=(dead+live)*1.15/(8*n)
    return np.column_stack((stress,defl/(arm/250),z,y,buck,wheel))


def probabilities(mu,sigma,limit):
    z=(np.asarray(limit)-mu)/np.maximum(sigma,1.e-12)
    z[...,LOWER]*=-1
    return ndtr(z)


def _standardize(train,test):
    sd=train.std(0)
    sd=np.where(sd>1e-10,sd,1.)
    return (train-train.mean(0))/sd,(test-train.mean(0))/sd


def _distance(train,test):
    x,t=_standardize(train,test)
    # Categorical mismatch contributes Hamming distance, independent of coding order.
    for j in CATEGORICAL:
        x[:,j]=0
        t[:,j]=0
    d2=cdist(t,x,metric='sqeuclidean')/max(1,x.shape[1]-len(CATEGORICAL))
    mismatch=(test[:,None,CATEGORICAL]!=train[None,:,CATEGORICAL])
    return np.sqrt(d2+.6*mismatch.sum(axis=2)),mismatch.any(axis=2)


def _gp(train,Y,test,residual,length=1.25,ridge=.025):
    base=physics_prior(train) if residual else np.zeros_like(Y)
    offset=physics_prior(test) if residual else np.zeros((len(test),len(CHANNELS)))
    target=Y-base
    scale=np.maximum(np.sqrt(np.mean(target**2,axis=0)),FLOOR)
    def kernel(q):
        d=_distance(train,q)[0]/length
        return (1+np.sqrt(3)*d)*np.exp(-np.sqrt(3)*d)
    K=kernel(train)+np.eye(len(train))*ridge
    cf=cho_factor(K,lower=True,check_finite=True)
    k=kernel(test)
    alpha=cho_solve(cf,target/scale)
    mean=offset+(k@alpha)*scale
    var=np.maximum(1+ridge-(k*cho_solve(cf,k.T).T).sum(1),ridge)
    # Analytic leave-one-observation-out standardized predictive errors.
    precision=cho_solve(cf,np.eye(len(train))).diagonal()
    loo=alpha/np.sqrt(precision[:,None])
    calibration=np.maximum(1.,np.sqrt(np.mean(loo**2,axis=0)))
    std=np.sqrt(var[:,None]*scale**2*calibration**2+FLOOR**2)
    return mean,std


@dataclass(frozen=True)
class Prediction:
    mean: dict
    std: dict
    p_safe: dict
    support_distance: float | None
    ood: bool
    reasons: tuple

    def to_dict(self):
        return dict(mean=self.mean,std=self.std,p_safe=self.p_safe,support_distance=self.support_distance,
                    ood=self.ood,reasons=list(self.reasons),engineering_release=False,
                    status='ABSTAIN_OOD' if self.ood else 'PRESCREEN_PASS')


def _prediction(x,mu,sd,train,support_bar=SUPPORT_BAR,sigma_bar=SIGMA_BAR,threshold=.95):
    reason=[]
    if not len(train):
        distance=None
        reason.append('empty_bank')
    else:
        d,mismatch=_distance(train,x[None,:])
        distance=float(d.min())
        if distance>support_bar:
            reason.append('support_distance')
        if mismatch.all():
            reason.append('unseen_topology_or_material')
        if len(train)<4 or np.count_nonzero((d<=support_bar)&(~mismatch))<2:
            reason.append('insufficient_local_support')
    prob=probabilities(mu,sd,limits(x))
    if max(sd/limits(x))>sigma_bar:
        reason.append('predictive_sigma')
    if min(prob)<threshold:
        reason.append('p_safe')
    def record(values):
        return dict(zip(CHANNELS,map(float,values),strict=True))
    return Prediction(record(mu),record(sd),record(prob),distance,bool(reason),tuple(reason))


class ResidualPIGP:
    def __init__(self,*,length_scale=1.25,ridge=.025,support_bar=SUPPORT_BAR,sigma_bar=SIGMA_BAR,
                 safety_probability=.95):
        self.length_scale=length_scale
        self.ridge=ridge
        self.bars=(support_bar,sigma_bar,safety_probability)
        self.X=np.empty((0,len(FEATURE_NAMES)))
        self.Y=np.empty((0,len(CHANNELS)))

    def fit(self,X,Y):
        self.X=np.atleast_2d(np.array(X,float))
        self.Y=np.atleast_2d(np.array(Y,float))
        require(self.Y.shape==(len(self.X),len(CHANNELS)) and np.isfinite(self.X).all()
                and np.isfinite(self.Y).all(),'finite and aligned GP observations')
        return self

    def predict(self,x):
        x=np.asarray(x,float)
        if len(self.X):
            mu,sd=_gp(self.X,self.Y,x[None,:],True,self.length_scale,self.ridge)
            return _prediction(x,mu[0],sd[0],self.X,*self.bars)
        mu=physics_prior(x)[0]
        return _prediction(x,mu,np.maximum(abs(mu),limits(x)),self.X,*self.bars)

    def update(self,x,y):
        if not len(self.X):
            return self.fit([x],[y])
        return self.fit(np.vstack((self.X,x)),np.vstack((self.Y,y)))


def _summary(pred,y,x):
    sd=np.array(list(pred.std.values()))
    mu=np.array(list(pred.mean.values()))
    return dict(sigma=float(max(sd/limits(x))),mae=float(abs(mu-y).mean()),
                p_safe=float(min(pred.p_safe.values())))


class ActiveLearningLoop:
    """Observe only independently solved and L2-clear candidates, even for fixed-budget audits."""
    def __init__(self,trial_id):
        self.trial_id=trial_id
        self.model=ResidualPIGP()
        self.events=[]
        self.hashes=set()

    def screen(self,spec,data,basis):
        x=feature_vector(spec,dict(arms=data[3]['arms'],kg=data[3]['kg'],hz=basis['walking'][2]))
        return x,self.model.predict(x)

    def observe(self,row,x,before):
        sha=row['physics_sha256']
        require(sha not in self.hashes,'duplicate physics observation')
        self.hashes.add(sha)
        clear=row['l2']['clash_guard']['zero_clash'] and row['l2']['verdict']=='PASS'
        trusted=bool(row['solver_converged'] and clear and all(row['l2']['flags'].values()))
        y=target_vector(row)
        row['pigp']=dict(prediction=before.to_dict(),admitted=trusted,bank_before=len(self.model.Y),
                         feature_vector=x.tolist(),engineering_release=False)
        if not trusted:
            row['pigp'].update(status='REJECTED_GEOMETRY',bank_after=len(self.model.Y))
            return
        self.model.update(x,y)
        after=self.model.predict(x)
        status='CALIBRATING' if after.ood else 'EVOLVED_IN_DOMAIN'
        key=seal([self.trial_id,sha])
        event=dict(event_id='E_'+key,bridge_id=row['bridge_id'],topology_family=row['topology_family'],
                   trigger_reason=list(before.reasons) or ['matched_budget_verification'],
                   verified_physics_sha256=sha,zero_clash_verified=bool(clear),solver_converged=True,
                   status=status,new_causal_memory_id='CM_'+key,post_update=after.to_dict(),
                   observed_target=y.tolist(),error_scope='assimilated point, not out-of-fold',
                   engineering_release=False)
        for label,pred in (('before',before),('after',after)):
            event.update({k+'_'+label:v for k,v in _summary(pred,y,x).items()})
        row['pigp'].update(status=status,bank_after=len(self.model.Y),event_id=event['event_id'])
        self.events.append(event)



def _poly(X):
    i,j=np.triu_indices(X.shape[1])
    return np.column_stack((X,X[:,i]*X[:,j]))


def _ridge(train,y,test):
    x,t=_standardize(train,test)
    x,t=_poly(x),_poly(t)
    center=x.mean(0)
    x,t=x-center,t-center
    K=x@x.T
    cf=cho_factor(K+np.eye(len(x))*3.)
    weights=(t@x.T)@cho_solve(cf,np.eye(len(x)))
    mu=y.mean(0)+weights@(y-y.mean(0))
    h=K@cho_solve(cf,np.eye(len(x)))+1/len(x)
    loo=(y-h@y)/np.maximum(1-h.diagonal(),.01)[:,None]
    sd=np.maximum(np.sqrt((loo**2).mean(0)),FLOOR)
    return mu,np.sqrt(1+(weights**2).sum(1))[:,None]*sd


def _forest(train,y,test):
    """Random subspaces at every node, bootstrap bags and squared-error CART splits."""
    seed=20261227
    try:
        from sklearn.ensemble import RandomForestRegressor
    except ImportError:
        RandomForestRegressor=None
    if RandomForestRegressor is not None:
        rf=RandomForestRegressor(n_estimators=64,bootstrap=True,max_features=.6,
                                 min_samples_leaf=2,n_jobs=1,random_state=seed)
        rf.fit(train,y)
        bags=np.array([tree.predict(test) for tree in rf.estimators_])
    else:
        rng=np.random.default_rng(seed)
        def fit(ids):
            values=y[ids]
            if len(ids)<4 or np.ptp(values,axis=0).max()==0:
                return values.mean(0)
            cols=rng.choice(train.shape[1],size=max(1,int(.6*train.shape[1])),replace=False)
            z=train[ids][:,cols].T
            order=np.argsort(z,axis=1)
            v=np.take_along_axis(z,order,axis=1)
            cumulative=values[order].cumsum(1)
            left=cumulative[:,1:-2]
            right=cumulative[:,[-1]]-left
            count=np.arange(2,len(ids)-1)
            score=(left**2).sum(2)/count+(right**2).sum(2)/(len(ids)-count)
            score[v[:,1:-2]>=v[:,2:-1]]=-np.inf
            if not np.isfinite(score).any():
                return values.mean(0)
            c,j=np.unravel_index(score.argmax(),score.shape)
            n=j+2
            cut=(v[c,n-1]+v[c,n])*.5
            return (cols[c],cut,fit(ids[order[c,:n]]),fit(ids[order[c,n:]]))
        def visit(tree,x):
            while isinstance(tree,tuple):
                col,cut,l,r=tree
                tree=l if x[col]<=cut else r
            return tree
        bags=[]
        for _ in range(64):
            tree=fit(rng.integers(0,len(train),len(train)))
            bags.append([visit(tree,x) for x in test])
        bags=np.asarray(bags)
    return bags.mean(0),np.maximum(bags.std(0),FLOOR)


def _models(train,y,test):
    raw=physics_prior(test)
    return {'Raw_Analytical_Basis':(raw,np.maximum(abs(raw),FLOOR)),
            'Ridge_Poly':_ridge(train,y,test),
            'Pure_GP_NoPrior':_gp(train,y,test,False),
            'RandomForest':_forest(train,y,test),
            'PI-GP':_gp(train,y,test,True)}


def _metrics(y,mu,sd,lim):
    err=mu-y
    den=((y-y.mean(0))**2).sum()
    lower=mu-1.96*sd
    upper=mu+1.96*sd
    safe=probabilities(mu,sd,lim).min(1)>=.95
    ok=y<=lim
    ok[:,LOWER]=y[:,LOWER]>=lim[:,LOWER]
    fail=~ok.all(1)
    fp=int((safe&fail).sum())
    return dict(MAE=float(abs(err).mean()),RMSE=float(np.sqrt((err**2).mean())),
                R2=float(1-(err**2).sum()/den) if den>0 else None,
                PICP_95=float(((lower<=y)&(y<=upper)).mean()),conservative_false_pass_count=fp,
                conservative_pass_count=int(safe.sum()),unsafe_count=int(fail.sum()),
                conservative_false_pass_rate=fp/int(fail.sum()) if fail.any() else None,
                false_discovery_fraction=fp/int(safe.sum()) if safe.any() else None)


def grouped_benchmark(X,Y,bridge_ids):
    """Outer bridge LOBO, inner bridge LOBO for scale calibration, no shared fitted state."""
    X,Y,ids=np.asarray(X,float),np.asarray(Y,float),np.asarray(bridge_ids)
    require(len(X)==len(Y)==len(ids) and len(set(ids))>=4,'group labels required')
    lim=np.array([limits(x) for x in X])
    groups=sorted(set(ids.tolist()))
    predictions={name:(np.empty_like(Y),np.empty_like(Y)) for name in MODELS}
    rows,details=[],[]
    fits={}
    def without(*excluded):
        key=tuple(sorted(excluded))
        if key not in fits:
            test=np.flatnonzero(np.isin(ids,key))
            train=np.flatnonzero(~np.isin(ids,key))
            require(set(ids[train]).isdisjoint(ids[test]),'bridge leakage')
            fits[key]=(train,test,_models(X[train],Y[train],X[test]))
        return fits[key]
    for held in groups:
        train,test,preds=without(held)
        calibrators={name:[] for name in MODELS}
        for inner in groups:
            if inner==held:
                continue
            itr,itest,inner_preds=without(held,inner)
            require(held not in ids[itr] and inner not in ids[itr],'inner fold')
            use=ids[itest]==inner
            for name,(mu,sd) in inner_preds.items():
                calibrators[name].append(abs(Y[itest[use]]-mu[use])/sd[use])
        for name,(mu,sd) in preds.items():
            z=np.vstack(calibrators[name])
            require(len(z)==len(train),'incomplete training-only calibration')
            mult=np.maximum(np.quantile(z,.95,axis=0,method='higher')/1.96,.05)
            sd=np.maximum(sd*mult,FLOOR)
            predictions[name][0][test]=mu
            predictions[name][1][test]=sd
            for k,i in enumerate(test):
                pred=_prediction(X[i],mu[k],sd[k],X[train])
                details.append(dict(model=name,bridge_id=held,row_index=int(i),
                                    train_bridge_ids=sorted(set(ids[train].tolist())),
                                    train_indices=train.tolist(),calibration_multiplier=mult.tolist(),
                                    prediction=pred.to_dict(),target=Y[i].tolist(),engineering_release=False))
            if name!='PI-GP':
                continue
            distance,mismatch=_distance(X[train],X[test])
            # Independent reference for OOD recall: unsupported physical configuration.
            physical_ood=(distance.min(1)>SUPPORT_BAR)|mismatch.all(1)
            abstained=np.array([_prediction(X[i],mu[k],sd[k],X[train]).ood for k,i in enumerate(test)])
            for j,c in enumerate(CHANNELS):
                err=mu[:,j]-Y[test,j]
                rows.append(dict(bridge_id=held,held_out_bridge=held,channel=c,n_train=len(train),
                    n_test=len(test),train_bridge_ids='|'.join(sorted(set(ids[train]))),
                    MAE=float(abs(err).mean()),RMSE=float(np.sqrt((err**2).mean())),
                    PICP_95=float((abs(err)<=1.96*sd[:,j]).mean()),ood_n=int(physical_ood.sum()),
                    abstained=int(abstained.sum()),ood_abstained=int((abstained&physical_ood).sum()),
                    ood_abstention_recall=float(abstained[physical_ood].mean()) if physical_ood.any() else None,
                    validation='group_by_bridge_LOBO',engineering_release=False))
    summary=[dict(model=name,validation='group_by_bridge_LOBO',n=len(Y),folds=len(groups),
                  **_metrics(Y,*predictions[name],lim),engineering_release=False) for name in MODELS]
    return summary,rows,details


def benchmark_surrogates(X,Y,bridge_ids):
    return grouped_benchmark(X,Y,bridge_ids)[0]


def lobo_metrics(X,Y,bridge_ids):
    return grouped_benchmark(X,Y,bridge_ids)[1]
