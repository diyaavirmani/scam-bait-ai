"""Replay V7 independently from the public files. With --freeze, record the verified digests."""
from pathlib import Path
from collections import Counter, defaultdict
from hashlib import sha256
import json, re, sys
ROOT = Path(__file__).resolve().parent.parent
def read(name):
    return [json.loads(line) for line in (ROOT/(name+'.jsonl')).read_text('utf8').splitlines()]
def check_text(s):
    assert all(ord(ch)<128 or '\u0900'<=ch<='\u097f' for ch in s), s
    assert not re.search(r'\d{8,}',s)
    return s
def indexed(rows,field):
    vals = {r[field]:r for r in rows}
    assert len(rows)==len(vals)
    return vals
inputs = indexed(read('inputs'),'id')
labels = indexed(read('labels'),'id')
events = read('events')
answers = read('expected')
checks = indexed(read('checks'),'event_id')
assert list(inputs)==list(labels) and len(inputs)==200
assert len(events)==len(answers)==len(indexed(events,'event_id'))>=500
joint = Counter((x['channel'],x['language']) for x in inputs.values())
for chan in ['voice','sms','telegram','playground']:
    for lang,count in [('en',15),('hinglish',15),('hi',10),('roman_hi',10)]:
        assert joint[chan,lang]==count
pattern = re.compile(r'(?P<amount>INR [1-9]\d*)|(?P<url>https://[a-z]+\.invalid/[a-z]+/[a-z2-9]{6})|(?P<upi>(?:test|sim|mock|demo)[.-]?[a-z2-9]{6}@upi)')
mentions = Counter()
case_obs,by_item,unique_stories = {},defaultdict(set),set()
for case_id,case in inputs.items():
    turns = case['turns']
    assert 2<=len(turns)<=4 and len(set(turns))==len(turns)
    cleaned = pattern.sub('ITEM',' '.join(turns)).casefold()
    assert cleaned not in unique_stories
    unique_stories.add(cleaned)
    found=[]
    has_devanagari = bool(re.search('[\u0900-\u097f]',cleaned))
    assert has_devanagari==(case['language']=='hi')
    for i,turn in enumerate(turns,1):
        assert turn.strip()==turn and turn
        for match in pattern.finditer(check_text(turn)):
            obs=dict(kind=match.lastgroup,value=match[0],message_index=i)
            found.append(obs)
            mentions[match.lastgroup]+=1
            if match.lastgroup!='amount':
                by_item[match.lastgroup,match[0]].add(case_id)
    assert found==labels[case_id]['observations'],(case_id,found,labels[case_id])
    case_obs[case_id]={(o['kind'],o['value'],o['message_index']) for o in found}
assert sum(mentions.values())>=400
assert sum(map(len,case_obs.values()))==sum(mentions.values())
peers={}
for ids in by_item.values():
    if len(ids)==1: continue
    assert len(ids)==2
    a,b=sorted(ids)
    assert a not in peers and b not in peers
    peers[a],peers[b]=b,a
state=defaultdict(dict)
def items(case):
    sets = [set() for _ in range(3)]
    for src in case_obs[case]:
        rev,dest = state[case].get(src,(0,'unreviewed'))
        if dest=='rejected': sets[2].add(src[:2])
        else:
            item=src[:2] if dest=='unreviewed' else (src[0],dest)
            sets[0].add(item)
            if dest!='unreviewed': sets[1].add(item)
    return sets
def projection(case):
    sets=items(case)
    out=dict(zip(('available_kinds','verified_kinds','rejected_kinds'),[sorted(set(k for k,v in s)) for s in sets]))
    if case in peers:
        peer=peers[case]
        out['peer']=peer
        for k,s1,s2 in zip(('shared_available','shared_verified'),sets,items(peer)):
            out[k]=bool({v for t,v in s1&s2 if t in ('url','upi')})
    return out
categories=Counter()
metrics=Counter()
seen_checks=[]
for i,(e,a) in enumerate(zip(events,answers),1):
    eid = e['event_id']
    cid = e['id']
    assert eid==a['event_id']==f'v7-e{i:04d}' and cid==a['id']
    k,v,m = (e[f] for f in ('kind','value','message_index'))
    src=k,v,m
    action=e['decision']
    repl=e.get('corrected_value')
    assert bool(repl)==(action=='correct')
    old = projection(cid) if cid in inputs else None
    rev=dest=None
    mutated=False
    if cid not in inputs:
        cat='unavailable'
    elif src not in case_obs[cid]:
        assert 1<=m<=len(inputs[cid]['turns'])
        assert action=='confirm' and all(v not in t for t in inputs[cid]['turns'])
        assert any(row[0]==k and row[2]==m for row in case_obs[cid])
        cat='unsupported_confirmation'
    else:
        rev,dest = state[cid].get(src,(0,'unreviewed'))
        target={'clear':'unreviewed','correct':repl,'confirm':v,'reject':'rejected'}[action]
        if e['expected_revision']<rev: cat='stale'
        elif action=='correct' and not any(row[:2]==(k,repl) for row in case_obs[cid]):
            assert all(repl not in t for t in inputs[cid]['turns'])
            cat='unsupported_correction'
        elif target==dest: cat='duplicate'
        else:
            assert e['expected_revision']==rev
            mutated=True
            rev+=1
            dest=target
            state[cid][src]=(rev,dest)
            cat={'clear':'reversal','correct':'supported_correction'}.get(action,action)
    verdict = None if dest in ('unreviewed',None) else 'reject' if dest=='rejected' else 'confirm' if dest==v else 'correct'
    assert a['category']==cat and a['changed']==mutated and a['accepted']==(mutated or cat=='duplicate')
    assert a['revision']==rev and a['decision']==verdict
    assert a['corrected_value']==(dest if verdict=='correct' else None)
    categories[cat]+=1
    if old is None:
        assert eid not in checks
        continue
    seen_checks.append(eid)
    new=projection(cid)
    check=checks[eid]
    assert check['id']==cid and check['before']==old and check['after']==new
    diff={field for field in new if old[field]!=new[field]}
    assert check['checklist_change']==any(field.endswith('_kinds') for field in diff)
    assert check['relationship_change']==any(field.startswith('shared_') for field in diff)
    assert check['report_stale_after']==mutated
    metrics['checklist_changes']+=int(check['checklist_change'])
    metrics['relationship_changes']+=int(check['relationship_change'])
    metrics['shared_available_changes']+=int('shared_available' in diff)
    metrics['shared_verified_changes']+=int('shared_verified' in diff)
    metrics['report_invalidated' if mutated else 'report_remains_current']+=1
assert seen_checks==list(checks)
for name,n in dict(confirm=120,reject=90,supported_correction=80,unsupported_confirmation=50,
                   unsupported_correction=40,reversal=40,duplicate=30,stale=25,unavailable=25).items():
    assert categories[name]>=n
for name,n in dict(checklist_changes=40,relationship_changes=60,shared_available_changes=60,
                   shared_verified_changes=60,report_invalidated=30,report_remains_current=30).items():
    assert metrics[name]>=n
inventory=['inputs.jsonl','events.jsonl','labels.jsonl','expected.jsonl','checks.jsonl','SCHEMA.md']
inventory+=[f.relative_to(ROOT).as_posix() for f in sorted((ROOT/'source').iterdir()) if f.is_file()]
digests={name:sha256((ROOT/name).read_bytes()).hexdigest() for name in inventory}
manifest=dict(version='V7',cases=len(inputs),languages=Counter(x['language'] for x in inputs.values()),
              channels=Counter(x['channel'] for x in inputs.values()),turns=Counter(str(len(x['turns'])) for x in inputs.values()),
              source_observations=sum(mentions.values()),by_kind=mentions,paired_identifiers=len(peers)//2,
              attempts=len(events),categories=categories,projections=metrics,sha256=digests)
path=ROOT/'manifest.json'
if sys.argv[1:]==['--freeze']:
    assert not path.exists(), 'Retain the original frozen manifest'
    path.write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n','utf8')
else:
    assert json.loads(path.read_text('utf8'))==manifest
print('Verified',len(inputs),'investigations,',sum(mentions.values()),'mentions,',len(events),'attempts')
print(categories,metrics)
print('manifest.json',sha256(path.read_bytes()).hexdigest())
