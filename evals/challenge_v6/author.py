from pathlib import Path
import copy, hashlib, itertools, json, random, re
from collections import Counter, defaultdict, deque

def save(filename, obj):
    Path(filename).write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)+'\n')
def jsonl(filename, seq):
    Path(filename).write_text(''.join(json.dumps(x, ensure_ascii=False, separators=(',',':'))+'\n' for x in seq))
def key(seed):
    return hashlib.sha256(('fictional-v6:'+str(seed)).encode()).hexdigest()
rng=random.Random(187763)
patterns={'P1':('AAABBB','aaaaaa'),'P2':('AAAAAA','aabbcd'),'P3':('AABBCC','abbccd'),'P4':('AAABBB','aabbcc')}
lang=lambda g:'en' if g<=9 else 'hinglish' if g<=18 else 'hi' if g<=24 else 'roman_hi'
visitors={7:'vx1',8:'vx2',9:'vx1',16:'vx3',17:'vx4',18:'vx3',24:'vx5',30:'vx6'}
mirrors={7:1,8:1,9:4,16:10,17:10,18:13,24:19,30:29}
mapped={(7,'A'):(1,'A'),(8,'A'):(1,'B'),(9,'A'):(4,'A'),(16,'A'):(10,'A'),(17,'A'):(10,'B'),(18,'A'):(13,'A'),(24,'A'):(19,'A'),(30,'A'):(29,'A')}
def script(g,c):
    if not g:return None
    g,c=mapped.get((g,c),(g,c))
    return 's-'+key(str(g)+c)[:9]
def token(g,c):
    n=mirrors.get(g,g)
    k=key(str(n)+':'+c)
    stem='zq'+''.join(chr(97+int(ch,16)) for ch in k[:7])
    return 'https://'+stem+'.invalid/'+k[7:14] if (n+ord(c))%2 else stem+'@upi'
def spans(turns,t):
    assert t and sum(line.count(t) for line in turns)==1
    pos=next(i for i,x in enumerate(turns) if t in x)
    k=turns[pos].index(t)
    return [{'value':t,'type':'url' if t.startswith('https:') else 'upi','turn':pos,'start':k,'end':k+len(t)}]

inputs={}; labels={}; bygroup=defaultdict(list); body={}
def add(text,ch,l,reason,topic,t,script_id,visitor=None,g=None):
    ix='v6-'+key('record'+str(len(inputs)))[:12]
    turns=text.replace('^',t or '').split('|')
    assert all(x.strip()==x and x for x in turns)
    assert text.count('^')==int(t is not None)
    inputs[ix]={'id':ix,'channel':ch,'language':l,'turns':turns}
    labels[ix]={'id':ix,'eligible':reason=='suspicious','reason':reason,
                'family':'f-'+key('family'+str(g))[:8] if g else None,'expected_group':None,
                'scope':'playground:'+visitor if visitor else 'operational','visitor_id':visitor,
                'support':{'identifiers':spans(turns,t) if t else [],'script_id':script_id,'topic':topic}}
    if g:bygroup[g].append(ix)
for row in Path('families.txt').read_text().splitlines():
    if row.startswith('#'):
        num,p,*topics=row[1:].split()
        group=int(num); body[group]=(p,topics,[])
    else:body[group][2].append(row)
for g,(pattern,topics,texts) in body.items():
    assert len(texts)==6
    ss,ids=patterns[pattern]
    # Randomize channel placement within each operational family.
    ch=['playground']*6 if g in visitors else ['voice','sms','telegram']*2
    rng.shuffle(ch)
    for i,text in enumerate(texts):
        add(text,ch[i],lang(g),'suspicious',topics[ord(ss[i])-65],token(g,ids[i]) if '^' in text else None,script(g,ss[i]),visitors.get(g),g)
for row in Path('controls.txt').read_text().splitlines():
    meta,text=row.split('|',1)
    l,ch,reason,topic,ref=meta.split()
    if ref=='-':
        g=0;t=None
    else:
        g=int(ref[:-1]);t=token(g,ref[-1])
    visitor=visitors.get(g) or ({'hi':'vx5','roman_hi':'vx6'}.get(l) if ch=='playground' else None)
    sid=None
    if reason=='rejected':
        pattern,topics,_=body[g]
        sid=script(g,'ABC'[topics.index(topic)])
    add(text,ch,l,'suspicious' if reason=='solo' else reason,topic,t,sid,visitor)
def ids(r):
    return {t['value'] for t in r['support']['identifiers']}
def common(x,y):
    a=x['support']['script_id']
    return sorted(ids(x)&ids(y)), a if a and a==y['support']['script_id'] else None
def graph(rows):
    edges={i:set() for i,r in rows.items() if r['eligible']}
    for a,b in itertools.combinations(edges,2):
        x=rows[a];y=rows[b]
        if x['scope']==y['scope'] and any(common(x,y)):
            edges[a].add(b);edges[b].add(a)
    groups={}
    for i in edges:
        if i in groups:continue
        done={i};pending=[i]
        while pending:
            x=pending.pop()
            for child in sorted(edges[x]-done):
                done.add(child);pending.append(child)
        members=sorted(done)
        for j in members:groups[j]=members
    return edges,groups
def path(a,b):
    q=deque([[a]]); done={a}
    while q:
        record=q.popleft()
        if record[-1]==b:return record
        for adj in sorted(edges[record[-1]]-done):
            q.append(record+[adj]);done.add(adj)
    raise AssertionError
edges,groups=graph(labels)
for g,rr in bygroup.items():
    assert groups[rr[0]]==sorted(rr)
    for x in rr:
        labels[x]['expected_group']='g-'+key('group'+str(g))[:8]
indexes=list(inputs);rng.shuffle(indexes)
jsonl('inputs.jsonl',[inputs[i] for i in indexes])
jsonl('labels.jsonl',[labels[i] for i in indexes])
jsonl('contexts.jsonl',[dict(id=i,scope=labels[i]['scope'],visitor_id=labels[i]['visitor_id'],review_status='rejected' if labels[i]['reason']=='rejected' else 'unreviewed') for i in indexes])
buckets=defaultdict(list)
for a,b in itertools.combinations(sorted(labels),2):
    x=labels[a];y=labels[b]
    values,sid=common(x,y)
    support={'identifiers':values,'script_id':sid}
    if not x['eligible'] or not y['eligible']:
        cat='excluded';support['reason']='ineligible'
        support['exclusions']={r['id']:r['reason'] for r in (x,y) if not r['eligible']}
    elif x['scope']!=y['scope']:
        cat='excluded';support['reason']='different_visitors' if x['visitor_id'] and y['visitor_id'] else 'different_surfaces'
    elif values or sid:
        cat='both' if values and sid else 'exact_only' if values else 'script_only'
    elif b in groups[a]:
        cat='indirect';support['path']=path(a,b)
    elif x['support']['topic']==y['support']['topic']:
        cat='hard_negative';support['topic']=x['support']['topic']
    else:
        cat='unrelated'
    related=cat in ('exact_only','script_only','both','indirect')
    assert related==(a in groups and b in groups[a])
    buckets[cat].append(dict(a=a,b=b,category=cat,related=related,support=support))
allpairs=sum(buckets.values(),[])
jsonl('pairs_all.jsonl',allpairs)
sample=[]
for cat,items in buckets.items():
    rng.shuffle(items)
    if cat=='excluded':
        # Favor collisions over easy exclusions.
        picked=[]
        for reason,n in [('ineligible',100),('different_visitors',18),('different_surfaces',50)]:
            candidates=[p for p in items if p['support']['reason']==reason]
            candidates.sort(key=lambda p:bool(p['support']['identifiers'] or p['support']['script_id']),reverse=True)
            picked+=candidates[:n]
        sample+=picked
    elif cat in ('unrelated','hard_negative'):
        sample+=items[:150 if cat=='unrelated' else 232]
    else:sample+=items
rng.shuffle(sample);jsonl('pairs.jsonl',sample)
# A replay starts from the original records each time.
events=[]
def event(target,op,reason=None,new_value=None):
    x=copy.deepcopy(labels[target])
    patch={}
    if reason:
        x.update(eligible=reason=='suspicious',reason=reason)
        patch.update(eligible=x['eligible'],reason=x['reason'],review_status='rejected' if reason=='rejected' else 'unreviewed')
    if new_value:
        was=x['support']['identifiers'][0]['value']
        turns=[line.replace(was,new_value) for line in inputs[target]['turns']]
        x['support']['identifiers']=spans(turns,new_value)
        patch.update(turns=turns,identifiers=x['support']['identifiers'])
    alt=labels|{target:x}
    _,after=graph(alt)
    changed={i for i in indexes if groups.get(i)!=after.get(i)}|{target}
    # Cover all members touched, even if a component becomes a singleton.
    def state(g):
        affected=[list(t) for t in sorted(set(tuple(g[i]) for i in changed if i in g))]
        return {'groups':[v for v in affected if len(v)>1],'singletons':[v[0] for v in affected if len(v)==1],
                'ineligible':sorted(i for i in changed if i not in g)}
    expected=state(after)
    if op=='network_split':assert len(expected['groups'])==2
    events.append(dict(id='ev-%02d'%(len(events)+1),op=op,target=target,patch=patch,before=state(groups),expected=expected))
for g in [1,2,3,8,10,11,17,19,20,25]:
    event(bygroup[g][2],'review_rejection','rejected')
for g in [5,6,14,15,21,22,27,28]:
    event(bygroup[g][2],'network_split','rejected')
for g in [5,6,14,15,21,22,27,28,23,29]:
    j=2 if body[g][0]=='P3' else 3
    event(bygroup[g][j],'correction',new_value=token(100+g,'c'))
for g,other in [(1,2),(10,11),(19,20),(25,26)]:
    event(bygroup[g][0],'correction',new_value=token(other,'a'))
for i,x in labels.items():
    if x['reason']=='rejected':event(i,'reclassification','suspicious')
for g in [4,16,24,30]:event(bygroup[g][0],'reclassification','legitimate')
jsonl('events.jsonl',events)
print('records',len(inputs),Counter(i['channel'] for i in inputs.values()), Counter(i['language'] for i in inputs.values()))
print('pairs',len(sample),Counter(p['category'] for p in sample))
print('events',len(events),Counter(e['op'] for e in events))
