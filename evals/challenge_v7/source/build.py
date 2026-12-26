"""Materialize the authored V7 conversations and reviewer oracle. Standard library only."""
from pathlib import Path
from collections import Counter, defaultdict
import json, random, re
BASE = Path(__file__).resolve().parent.parent
SRC = BASE / 'source'
rng = random.Random(730184)
langs = {'en':60,'hinglish':60,'hi':40,'roman_hi':40}
channels = ['voice','telegram','sms','playground']
kinds = {'@':'upi', '&':'upi', '~':'url', '+':'url', '$':'amount', '%':'amount'}
alternate = {'@':'&','~':'+','$':'%'}
def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',',':'))
def output(name, rows):
    (BASE / (name+'.jsonl')).write_text(''.join(dumps(r)+'\n' for r in rows), encoding='utf8')
def shuffled(rows):
    rows = list(rows)
    rng.shuffle(rows)
    return rows
def key(obs):
    return tuple(obs[f] for f in ('kind','value','message_index'))
def tag():
    return ''.join(rng.choices('abcdefghjkmnpqrstuvwxyz23456789', k=6))
def upi():
    return rng.choice(['sim','test','mock','demo'])+rng.choice(['.','-',''])+tag()+'@upi'
def url(slug):
    path = rng.choice(['form','view','apply','desk','status','s','card','ticket','open','ledger'])
    return 'https://'+slug+'.invalid/'+path+'/'+tag()
cases = []
for lang,n in langs.items():
    texts = (SRC / (lang+'.txt')).read_text(encoding='utf8').splitlines()
    assert len(texts)==n
    for line,channel in zip(texts, shuffled(channels*(n//4))):
        slug,numbers,story = line.split(' ',2)
        turns = story.split('|')
        # Retain authored order, sometimes send a sentence separately or group two.
        if len(turns)==3:
            options = [(i,m.start()+1) for i,t in enumerate(turns) for m in re.finditer(r'[।.?!] ',t)]
            p = rng.random()
            if p<.24 and options:
                i,j = rng.choice(options)
                turns[i:i+1] = [turns[i][:j], turns[i][j+1:]]
            elif p>.8:
                i = rng.choice([0,1])
                turns[i:i+2] = [' '.join(turns[i:i+2])]
        vals = dict(zip('$%',('INR '+n for n in numbers.split('/'))))
        for sym in '@&~+':
            if sym in story: vals[sym] = upi() if sym in '@&' else url(slug)
        assert set(s for s in story if s in kinds)==set(vals)
        cases.append(dict(language=lang,channel=channel,slug=slug,raw=turns,vals=vals))
cases = shuffled(cases)
for i,c in enumerate(cases,1):
    c['id'] = 'v7-%03d'%i
    c['primary'] = '@' if '@' in c['vals'] else '~'
# Repeat only synthetic, non-monetary identifiers. A matching amount alone is never a link.
pairs = []
for sym,n in [('@',45),('~',35)]:
    pool = shuffled(c for c in cases if c['primary']==sym)
    assert len(pool)>=n*2
    for ix in range(n):
        a,b = pool[2*ix:2*ix+2]
        b['vals'][sym]=a['vals'][sym]
        a['peer']=b['id']
        b['peer']=a['id']
        pairs.append((a,b))
inputs,labels = [],[]
for c in cases:
    vals = c['vals']
    turns, obs, items = [],[],{}
    for mi,s in enumerate(c['raw'],1):
        for sym in s:
            if sym in kinds:
                o = dict(kind=kinds[sym],value=vals[sym],message_index=mi)
                obs.append(o)
                items.setdefault(sym,o)
        turns.append(''.join(vals.get(t,t) for t in s))
    c['obs']=obs
    c['items']=items
    c['turns']=turns
    inputs.append({f:c[f] for f in ('id','channel','language','turns')})
    labels.append(dict(id=c['id'], observations=obs))
output('inputs',inputs)
output('labels',labels)
lookup={c['id']:c for c in cases}
decisions = defaultdict(dict)
events, expected, checks = [], [], []
def snapshot(cid):
    """Return effective, confirmed and rejected source projections before or after an action."""
    c = lookup[cid]
    visible, verified, blocked = set(),set(),set()
    for o in c['obs']:
        _,decision,value = decisions[cid].get(key(o),(0,None,None))
        item = (o['kind'],value if decision=='correct' else o['value'])
        if decision=='reject':
            blocked.add(item)
        else:
            visible.add(item)
        if decision in ('confirm','correct'):
            verified.add(item)
    return visible,verified,blocked
def projection(cid):
    c = lookup[cid]
    visible,verified,blocked = snapshot(cid)
    state = {name:sorted({k for k,v in values}) for name,values in [('available_kinds',visible),('verified_kinds',verified),('rejected_kinds',blocked)]}
    if 'peer' in c:
        peer = c['peer']
        other_visible, other_verified, _ = snapshot(peer)
        state.update(peer=peer,shared_available=any(k!='amount' for k,v in visible&other_visible),
                     shared_verified=any(k!='amount' for k,v in verified&other_verified))
    return state
def emit(cid,obs,action,category,corrected=None,stale=False):
    eid = 'v7-e%04d'%(len(events)+1)
    available = cid in lookup
    okey = key(obs)
    supported = available and obs in lookup[cid]['obs']
    rev,decision,value = decisions[cid].get(okey,(0,None,None))
    requested = rev-1 if stale else rev
    event = dict(id=cid,event_id=eid,**obs,decision=action,expected_revision=requested)
    if corrected is not None: event['corrected_value']=corrected
    before = projection(cid) if available else None
    if not available: actual='unavailable'
    elif not supported: actual='unsupported_confirmation'
    elif requested!=rev: actual='stale'
    elif action=='correct' and not any(o['kind']==obs['kind'] and o['value']==corrected for o in lookup[cid]['obs']):
        actual='unsupported_correction'
    elif (action,corrected)==(decision,value): actual='duplicate'
    else:
        actual={'confirm':'confirm','reject':'reject','clear':'reversal','correct':'supported_correction'}[action]
    assert actual==category,(cid,obs,action,category,actual)
    changed = category in {'confirm','reject','reversal','supported_correction'}
    if changed:
        assert supported and requested==rev and (action!='clear' or decision is not None)
        rev += 1
        decision = None if action=='clear' else action
        value = corrected
        decisions[cid][okey] = rev,decision,value
    after = projection(cid) if available else None
    accepted = changed or category=='duplicate'
    events.append(event)
    expected.append(dict(id=cid,event_id=eid,category=category,accepted=accepted,changed=changed,
                         revision=rev if supported else None,decision=decision,corrected_value=value))
    if available:
        rel = any(before.get(f)!=after.get(f) for f in ('shared_available','shared_verified'))
        chk = any(before[f]!=after[f] for f in ('verified_kinds','available_kinds','rejected_kinds'))
        checks.append(dict(event_id=eid,id=cid,before=before,after=after,relationship_change=rel,
                           checklist_change=chk,report_stale_after=changed))
def act(c,sym,action,category=None,corrected=None,stale=False):
    emit(c['id'],c['items'][sym],action,category or action,corrected,stale)
def fake(c,sym):
    if sym=='$':
        return 'INR '+str(int(c['vals']['$'][4:])+rng.choice([1,10,100]))
    if sym=='@':
        return c['vals'][sym].split('@')[0]+'x@upi'
    return c['vals'][sym]+'v'
def bad_value(c,typ):
    sym = rng.choice([c['primary'],'$'])
    value = fake(c,sym)
    assert value not in c['vals'].values()
    if typ=='unsupported_correction':
        act(c,sym,'correct',typ,value)
    elif typ=='unsupported_confirmation':
        obs = {**c['items'][sym],'value':value}
        emit(c['id'],obs,'confirm',typ)
    else: raise ValueError(typ)
pre,post = [], []
def schedule(c,action,*args):
    rng.choice((pre,post)).append((action,c,*args))
for typ,size in [('unsupported_confirmation',60),('unsupported_correction',55)]:
    for c in rng.sample(cases,size):
        schedule(c,bad_value,typ)
def unavailable(c,missing):
    emit(missing,c['items'][c['primary']],rng.choice(['confirm','reject']),'unavailable')
for ix,c in enumerate(rng.sample(cases,30)):
    schedule(c,unavailable,'v7-%03d'%(831+ix))
for c in cases:
    pre.append((act,c,c['primary'],'confirm'))
amount_pool = shuffled(c for c in cases if '%' not in c['vals'])
for c in amount_pool[:60]:
    rng.choice((pre,post)).append((act,c,'$','reject'))
for c in amount_pool[60:100]:
    rng.choice((pre,post)).append((act,c,'$','confirm'))
for f,*args in shuffled(pre): f(*args)
# All paired identifiers have been confirmed. Later actions may break the links.
def reissue(c,sym):
    rev,decision,value=decisions[c['id']][key(c['items'][sym])]
    assert decision in ('confirm','reject','correct')
    act(c,sym,decision,'duplicate',value)
def out_of_date(c,sym):
    act(c,sym,'clear','stale',stale=True)
for c in rng.sample(cases,20): reissue(c,c['primary'])
for c in rng.sample(cases,18): out_of_date(c,c['primary'])
for a,b in rng.sample(pairs,70):
    c = rng.choice((a,b))
    post.append((act,c,c['primary'],'reject'))
for f,*args in shuffled(post): f(*args)
# Corrections always point to an actual second observation from this sender.
for c in shuffled(cases):
    for original,new in alternate.items():
        if new in c['items']:
            act(c,original,'correct','supported_correction',c['vals'][new])
current = [(c,sym) for c in cases for sym,item in c['items'].items() if key(item) in decisions[c['id']]]
tail = []
for c,sym in rng.sample(current,23): tail.append((reissue,c,sym))
for c,sym in rng.sample(current,20): tail.append((out_of_date,c,sym))
for f,*args in shuffled(tail): f(*args)
for c,sym in rng.sample(current,60):
    act(c,sym,'clear','reversal')
output('events',events)
output('expected',expected)
output('checks',checks)
print(Counter(x['category'] for x in expected))
print(len(events),len(checks),sum(x['relationship_change'] for x in checks),sum(x['checklist_change'] for x in checks))
