
"""Uji penanganan ketidakseimbangan kelas pada model Part 5, validasi silang 5 lipat x 3, dikelompokkan menurut PSU.
Penyeimbangan hanya pada data latih tiap lipatan. Lipatan mengikuti scikit-learn 1.9.1 (versi lain memberi lipatan lain).

    python uji_ketidakseimbangan.py <folder hasil> <berkas PSU>      (dari folder train/part5; beberapa jam pada 4 inti)

Berkas PSU: rumahtangga.csv atau results_lokal/rumahtangga_psu.csv. Hasil tiap lipatan disimpan, jadi uji dapat dilanjutkan.
Pada 27 Desember 2026 fungsi forward di dalam GA dijalankan lewat versi C yang setara (selisih skor di bawah 1e-9)."""
import sys,os,glob,time,pickle,multiprocessing as mp
from concurrent.futures import ProcessPoolExecutor,as_completed
import numpy as np,pandas as pd
from sklearn.metrics import roc_auc_score
HERE=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,HERE); OUT=sys.argv[1]; Z_=os.path.join(os.path.dirname(HERE),'')
os.makedirs(OUT+'/jobs',exist_ok=True)
import part5_base as B,part5_data as D,part5_norm as N,part5_train as T,part5_experiments as E
w=dict(boys_0_24=Z_+'zs/boys02.xlsx',boys_24_60=Z_+'zs/boys25.xlsx',girls_0_24=Z_+'zs/girls02.xlsx',girls_24_60=Z_+'zs/girls25.xlsx')
d=D.build_frame(Z_+'dataset/Individu_balita_2023_merged.csv',sys.argv[2],w)
KEYS=('usia','tb','bb','mp','sex')
def balance(Z,y,arm,rng):
    if arm=='none': return Z,y
    pos=np.where(y==1)[0]; neg=np.where(y==0)[0]
    if arm=='rus':
        i=np.sort(np.concatenate([pos,rng.choice(neg,len(pos),replace=False)])); return {k:Z[k][i] for k in KEYS},y[i]
    need=len(neg)-len(pos); base=rng.choice(pos,need)
    if arm=='ros': new={k:Z[k][base].copy() for k in KEYS}
    else:
        new={k:Z[k][base].astype(float).copy() for k in KEYS}; sd={k:np.nanstd(Z[k])+1e-9 for k in ('usia','tb','bb','mp')}; known=~np.isnan(Z['mp'])
        for j,i in enumerate(base):
            c=pos[(Z['sex'][pos]==Z['sex'][i])&(known[pos]==known[i])&(pos!=i)]
            if len(c)==0: continue
            ks=[k for k in ('usia','tb','bb','mp') if k!='mp' or known[i]]
            dist=sum(((Z[k][c]-Z[k][i])/sd[k])**2 for k in ks); q=rng.choice(c[np.argsort(dist)[:5]]); u=rng.random()
            for k in ks: new[k][j]=Z[k][i]+u*(Z[k][q]-Z[k][i])
        new['sex']=new['sex'].astype(int)
    return {k:np.concatenate([Z[k],new[k]]) for k in KEYS},np.concatenate([y,np.ones(need,int)])
def job(t):
    pop,arm,r,f,tr,te=t; path=f'{OUT}/jobs/{pop}_{arm}_{r}_{f}.pkl'
    if os.path.exists(path): return 0
    P=POP[pop]; X=D.as_X(P); y=P.y.values.astype(int); Xtr=E._sub(X,tr); ref=N.fit_ref(Xtr)
    Z,yy=balance(N.apply(Xtr,ref),y[tr],arm,np.random.default_rng(1000*r+f)); mask=np.isnan(Z['mp']); ov=np.ones((len(yy),3)); old=T.forward
    T.forward=lambda g,X_,C=None,*a,**k: old(g,X_,C,ov,mask) if not a and not k else old(g,X_,C,*a,**k)
    try: g,_,_,_=T.run_ga_multiseed(Z,yy)
    finally: T.forward=old
    Zt=N.apply(E._sub(X,te),ref); mk=np.isnan(Zt['mp']); out={}; pr=yy.mean()
    for name,wt in ([(arm,None),('weight',np.where(yy==1,.5/pr,.5/(1-pr)))] if arm=='none' else [(arm,None)]):
        m=T.train_anfis(g,Z,yy,mp_ov=ov,mp_mask=mask,lam_c=2.,lam_m=2.,iters=300,weights=wt)
        s,_=B.forward(m['g'],Zt,m['C'],np.ones((len(te),3)),mk); p=T._sig(m['k']*(s-22.5)+m['b0'])
        st,_=B.forward(m['g'],Z,m['C'],ov,mask); out[name]=dict(s=s,p=p,youden=E.youden_thr(st,yy))
    pickle.dump(dict(pop=pop,r=r,f=f,te=te,out=out),open(path+'.tmp','wb')); os.replace(path+'.tmp',path); return 1
POP={p:D.population(d,p) for p in ('P_1630','P389')}
LAB=dict(none='Tanpa penyeimbangan (sekarang)',weight='Bobot kelas',ros='Random oversampling',smote='SMOTE',rus='Random undersampling',youden='Geser ambang (Youden)')
NM=['auroc','sensitivitas','spesifisitas','presisi','f1','brier','selisih_risiko_rata']
def met(s,p,y,flag):
    tp=(flag&(y==1)).sum(); fp=(flag&(y==0)).sum(); fn=(~flag&(y==1)).sum(); tn=(~flag&(y==0)).sum()
    return [roc_auc_score(y,s),tp/(tp+fn),tn/(tn+fp),tp/max(tp+fp,1),2*tp/(2*tp+fp+fn),np.mean((p-y)**2),p.mean()-y.mean()]
def summarise():
    """Rata-rata 3 ulangan, selisih terhadap tanpa penyeimbangan dengan selang 95% dari bootstrap menurut PSU (B = 1000)."""
    rows=[]
    for pop,P in POP.items():
        y=P.y.values.astype(int); psu=np.unique(P.psu.values.astype(str),return_inverse=True)[1]; n=len(y); arms=list(LAB); S={a:np.full((3,n),np.nan) for a in arms}; Q={a:S[a].copy() for a in arms}; F={a:np.zeros((3,n),bool) for a in arms}
        for f in glob.glob(f'{OUT}/jobs/{pop}_*.pkl'):
            o=pickle.load(open(f,'rb'))
            for a,v in o['out'].items():
                S[a][o['r'],o['te']]=v['s']; Q[a][o['r'],o['te']]=v['p']; F[a][o['r'],o['te']]=np.round(v['s'],2)>22.5
                if a=='none': S['youden'][o['r'],o['te']]=v['s']; Q['youden'][o['r'],o['te']]=v['p']; F['youden'][o['r'],o['te']]=v['s']>=v['youden']
        M=lambda ix:{a:np.mean([met(S[a][r][ix],Q[a][r][ix],y[ix],F[a][r][ix]) for r in range(3)],0) for a in arms}
        pt=M(np.arange(n)); rng=np.random.default_rng(0); g=[np.where(psu==k)[0] for k in range(psu.max()+1)]; bs=[M(np.concatenate([g[k] for k in rng.integers(0,len(g),len(g))])) for _ in range(1000)]
        for a in arms:
            lo,hi=np.percentile(np.array([b[a]-b['none'] for b in bs]),[2.5,97.5],0); r=dict(populasi=pop,n=n,stunting=int(y.sum()),metode=LAB[a],**{k:round(v,4) for k,v in zip(NM,pt[a])})
            for i,k in enumerate(NM[:6]):
                if a!='none': r['beda_'+k]=f'{pt[a][i]-pt["none"][i]:+.3f} ({lo[i]:+.3f}, {hi[i]:+.3f})'
            rows.append(r)
    pd.DataFrame(rows).to_csv(OUT+'/uji_ketidakseimbangan.csv',index=False)
if __name__=='__main__':
    t0=time.time()
    tasks=[(p,a,r,f,tr,te) for p in POP for r,f,tr,te in E.make_folds(POP[p],3,5) for a in ('none','smote','ros','rus')]
    with ProcessPoolExecutor(int(os.environ.get('INTI','4')),mp_context=mp.get_context('fork')) as ex:
        for i,q in enumerate(as_completed([ex.submit(job,t) for t in tasks])):
            q.result(); open(OUT+'/progress.txt','w').write(f'{i+1}/{len(tasks)} {time.time()-t0:.0f}s')
    summarise(); print('selesai',round(time.time()-t0),'detik')
