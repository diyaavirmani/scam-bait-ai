"""Check the frozen V6 corpus using only the serialized files and standard library."""
import collections as c, hashlib, itertools, json, pathlib, re, sys
P=pathlib.Path
if not __debug__: raise RuntimeError('Checks need Python assertions enabled')
def load(n):
    return [json.loads(s) for s in P(n+'.jsonl').read_text().splitlines()]
def byid(n):
    records=load(n);d={x['id']:x for x in records}
    assert len(d)==len(records)
    return d
inputs=byid('inputs');labels=byid('labels');contexts=byid('contexts')
pairs=load('pairs');allpairs=load('pairs_all');events=byid('events')
assert inputs.keys()==labels.keys()==contexts.keys() and len(inputs)==240
assert len({tuple(i['turns']) for i in inputs.values()})==len(inputs)
assert len({' '.join(i['turns']).casefold() for i in inputs.values()})==len(inputs)
ch=c.Counter(v['channel'] for v in inputs.values())
lg=c.Counter(v['language'] for v in inputs.values())
assert ch==dict.fromkeys(['voice','sms','telegram','playground'],60)
assert lg==dict(en=75,hinglish=75,hi=45,roman_hi=45)
mix={z:c.Counter(i['language'] for i in inputs.values() if i['channel']==z) for z in ch}
assert all(max(v[l] for v in mix.values())-min(v[l] for v in mix.values())<=1 for l in lg)
entity=re.compile(r'https://[a-z]+\.invalid/[a-f0-9]+|[a-z]+@upi')
def locations(turns):
    return [dict(value=m.group(),type='url' if m.group().startswith('https') else 'upi',turn=k,start=m.start(),end=m.end()) for k,t in enumerate(turns) for m in entity.finditer(t)]
for i,x in inputs.items():
    l=labels[i];ctx=contexts[i]
    assert set(x)=={'id','channel','language','turns'}
    assert all(isinstance(s,str) and s.strip() for s in x['turns'])
    text=' '.join(x['turns'])
    assert not re.search('[\u2014\u2600-\u27bf\U0001f000-\U0001ffff]',text)
    assert not re.search(r'@|https?:|[0-9]{6}',entity.sub('',text))
    assert bool(re.search('[\u0900-\u097f]',text))==(x['language']=='hi')
    assert l['support']['identifiers']==locations(x['turns'])
    assert l['eligible']==(l['reason']=='suspicious')
    assert (ctx['review_status']=='rejected')==(l['reason']=='rejected')
    assert l['scope']==ctx['scope'] and ctx['visitor_id']==l['visitor_id']
    assert bool(l['visitor_id'])==(x['channel']=='playground')
    assert l['scope']==('playground:'+l['visitor_id'] if l['visitor_id'] else 'operational')
    assert bool(l['family'])==bool(l['expected_group'])
def features(l):
    return ({('id',s['value']) for s in l['support']['identifiers']}|
            ({('script',l['support']['script_id'])} if l['support']['script_id'] else set()))
def components(rows):
    # Union equal feature postings inside each scope, independent of pair labels.
    parent={i:i for i,v in rows.items() if v['eligible']}
    def root(i):
        while parent[i]!=i:i=parent[i]
        return i
    seen={}
    for i in parent:
        l=rows[i]
        for feat in features(l):
            k=(l['scope'],feat)
            parent[root(i)]=root(seen.setdefault(k,i))
    members=c.defaultdict(set)
    for i in parent:members[root(i)].add(i)
    return {i:frozenset(members[root(i)]) for i in parent}
parts=components(labels)
families=c.Counter(x['family'] for x in labels.values() if x['family'])
assert len(families)>=24 and all(3<=size<=6 for size in families.values())
for i,x in labels.items():
    for k in ['family','expected_group']:
        truth={j for j,v in labels.items() if x[k] and x[k]==v[k]}
        assert truth==(set(parts[i]) if i in parts and len(parts[i])>1 else set())
lookup={}
for p in allpairs:
    a=p['a'];b=p['b'];x=labels[a];y=labels[b];s=p['support']
    assert a<b and (a,b) not in lookup
    lookup[a,b]=p
    intersection=features(x)&features(y)
    same={f for t,f in intersection if t=='id'}
    same_script={f for t,f in intersection if t=='script'}
    assert sorted(same)==s['identifiers'] and same_script==({s['script_id']} if s['script_id'] else set())
    assert p['related']==(b in parts.get(a,set()))
    if p['related']:
        assert p['category']=={(False,False):'indirect',(True,False):'exact_only',(False,True):'script_only',(True,True):'both'}[bool(same),bool(same_script)]
        if p['category']=='indirect':
            path=s['path']
            assert len(path)==len(set(path))>=3 and path[0]==a and path[-1]==b
            for u,v in zip(path,path[1:]):
                assert v in parts[a] and features(labels[u])&features(labels[v])
    elif not x['eligible'] or not y['eligible']:
        assert p['category']=='excluded' and s['reason']=='ineligible'
        assert s['exclusions']=={i:labels[i]['reason'] for i in (a,b) if not labels[i]['eligible']}
    elif x['scope']!=y['scope']:
        assert p['category']=='excluded' and s['reason']==('different_visitors' if x['visitor_id'] and y['visitor_id'] else 'different_surfaces')
    else:
        assert p['category']==('hard_negative' if x['support']['topic']==y['support']['topic'] else 'unrelated')
assert len(lookup)==len(inputs)*(len(inputs)-1)//2
assert all(lookup[p['a'],p['b']]==p for p in pairs)
assert len({(p['a'],p['b']) for p in pairs})==len(pairs)>=600
tally=c.Counter(p['category'] for p in pairs)
for k,v in dict(exact_only=100,script_only=100,both=80,indirect=60,hard_negative=120,unrelated=80,excluded=60).items():assert tally[k]>=v
assert all(sum(p['category']==k for p in allpairs)==tally[k] for k in ['both','exact_only','script_only','indirect'])
assert {p['support']['reason'] for p in pairs if p['category']=='excluded'}=={'ineligible','different_visitors','different_surfaces'}
assert {why for p in pairs for why in p['support'].get('exclusions',{}).values()}=={'victim','assistance','commercial','legitimate','rejected'}
ops=c.Counter(e['op'] for e in events.values())
assert len(events)>=30 and set(ops)=={'network_split','correction','reclassification','review_rejection'}
for e in events.values():
    item=e['target'];patch=e['patch']
    row=dict(labels[item])
    if e['op']=='correction':
        assert patch['identifiers']==locations(patch['turns'])
        assert patch['identifiers']!=row['support']['identifiers']
        assert [entity.sub('',s) for s in patch['turns']]==[entity.sub('',s) for s in inputs[item]['turns']]
        row['support']=dict(row['support'],identifiers=patch['identifiers'])
    else:
        assert row['eligible']!=patch['eligible'] and patch['eligible']==(patch['reason']=='suspicious')
        assert (patch['review_status']=='rejected')==(patch['reason']=='rejected')
        row['eligible']=patch['eligible']
    revised=components(labels|{item:row})
    affected={i for i in inputs if revised.get(i)!=parts.get(i)}
    assert item in affected
    for k,truth in [('before',parts),('expected',revised)]:
        r=e[k]
        seen=set()
        for group in r['groups']+[[i] for i in r['singletons']]:
            assert not seen.intersection(group) and all(truth[i]==set(group) for i in group)
            seen.update(group)
        assert not set(r['ineligible']).intersection(truth)
        assert seen|set(r['ineligible'])==affected
    if e['op']=='network_split':assert len(e['expected']['groups'])>len(e['before']['groups'])
assets=sorted([p for p in P('.').iterdir() if p.is_file() and p.name not in {'manifest.json','manifest.sha256','.DS_Store'}])
hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in assets}
counts=dict(investigations=len(inputs),languages=lg,channels=ch,channel_languages=mix,
            families=len(families),pair_sample=len(pairs),pair_universe=len(allpairs),pair_categories=tally,
            events=len(events),event_types=ops)
manifest=dict(version='v6',counts=counts,sha256=hashes)
if sys.argv[1:]==['--freeze']:
    with P('manifest.json').open('x') as f:json.dump(manifest,f,ensure_ascii=False,sort_keys=True,indent=2);f.write('\n')
    with P('manifest.sha256').open('x') as f:f.write(hashlib.sha256(P('manifest.json').read_bytes()).hexdigest()+'  manifest.json\n')
else:
    assert json.loads(P('manifest.json').read_text())==manifest
    assert P('manifest.sha256').read_text()==hashlib.sha256(P('manifest.json').read_bytes()).hexdigest()+'  manifest.json\n'
print('PASS',counts)
