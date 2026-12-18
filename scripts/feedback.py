"""Development summaries only. Does not read the Cue database."""
import json,sys,collections,statistics
rows=json.load(open(sys.argv[1],encoding='utf8'))
for state in (True,False):
    subset=[r for r in rows if r['current']==state]
    print('Current' if state else 'Historical',len(subset),'voluntary reports')
    for role in ('Intro','Recap','Outro','Unknown'):
        selected=[r for r in subset if r['role']==role]
        edits=[r for r in selected if r['rating']=='adjust' and r['original'] and r['original'][0]==role]
        print(role,dict(collections.Counter(r['rating'] for r in selected)),len(set(r['group'] for r in selected)),'series groups')
        if edits:
            print('Median signed start/end correction (seconds)',*[statistics.median(r[k]-r['original'][i] for r in edits) for i,k in enumerate(['start','end'],1)])
print('No exposure denominator. Do not interpret as accuracy or safety.')
