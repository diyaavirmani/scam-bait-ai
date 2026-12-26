"""Aggregate a completed offline replay. This is the only V4 step that opens the labels."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import math
from statistics import median
import argparse

CLASSES = ['suspected_fraud_attempt', 'seeking_help', 'reporting_fraud', 'recovery_assistance',
           'verifying_legitimacy', 'legitimate_communication', 'commercial_communication', 'unclear']
ASSISTANCE = set(CLASSES[1:5])
STOP = {'sender_stop','goodbye','telegram_stop','sms_opt_out'}
PROVIDERS = {'flag','decisions','moderation','call_batch','persona','report'}


def load(path):
    return [json.loads(t) for t in path.read_text().splitlines()]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read_replay(path):
    meta = json.loads(path.with_suffix('.meta.json').read_text())
    if digest(path) != meta['predictions']:
        raise ValueError('Replay digest mismatch')
    return meta,load(path)


def ratio(n,d):
    return round(n/d,6) if d else None


def rate(n,d):
    return {'n':n,'denominator':d,'rate':ratio(n,d)}


def binary(pairs):
    counts = Counter((bool(g),bool(p)) for g,p in pairs)
    tp,fp,fn,tn = [counts[k] for k in ((1,1),(0,1),(1,0),(0,0))]
    return dict(tp=tp,fp=fp,fn=fn,tn=tn,precision=ratio(tp,tp+fp), recall=ratio(tp,tp+fn),
                f1=ratio(2*tp,2*tp+fp+fn),accuracy=ratio(tp+tn,tp+fp+fn+tn))


def classes(pairs):
    confusion = {g:Counter() for g in CLASSES}
    for g,p in pairs:
        confusion[g][p or 'unanswered'] += 1
    scores = {c:binary((g==c,p==c) for g,p in pairs) for c in CLASSES}
    # Macro includes every planned class, with zero for undefined class scores.
    macro = {k:ratio(sum(v[k] or 0 for v in scores.values()),len(scores)) for k in ('precision','recall','f1')}
    return dict(correct=rate(sum(g==p for g,p in pairs),len(pairs)), unanswered=sum(not p for g,p in pairs),
                predicted_unclear=sum(p=='unclear' for g,p in pairs), confusion=confusion,
                by_class=scores, macro=macro,
                assistance_family=binary((g in ASSISTANCE,p in ASSISTANCE) for g,p in pairs))


def timings(steps):
    ms = sorted(s['ms'] for s in steps)
    calls = Counter()
    for s in steps:
        calls.update(s['attempts'])
    count = sum(calls[k] for k in PROVIDERS)
    return dict(n=len(ms),p50_ms=round(median(ms),3) if ms else None,
                p95_ms=round(ms[math.ceil(.95*len(ms))-1],3) if ms else None,
                invocations=calls,provider_attempts=count,attempts_per_unit=ratio(count,len(steps)))


def costs(rows):
    result = {}
    for ch in ['all']+sorted({r['channel'] for r in rows}):
        group = [r for r in rows if ch=='all' or r['channel']==ch]
        steps = [s for r in group for s in r['steps']]
        conversations = [dict(ms=sum(s['ms'] for s in r['steps']),
                              attempts=sum((Counter(s['attempts']) for s in r['steps']),Counter()))
                         for r in group]
        result[ch]=dict(turns=timings(steps), conversations=timings(conversations),
                        requested_turns=sum(r['planned'] for r in group),
                        unprocessed=sum(r['planned']-len(r['steps']) for r in group))
    result['voice_disconnect']=timings([r['after_end'] for r in rows if r['after_end']])
    return result


def at(row,i):
    return row['steps'][i-1] if i<=len(row['steps']) else {}


def victim(row):
    return bool(row['steps'][-1].get('assistance'))


def persona(s):
    return s.get('mode')=='persona' or 'bait' in s.get('replies',[])


def ending(row):
    s = row['steps'][-1]
    return s['closed'] and s['completion'] in STOP


def final(row):
    return at(row,row['planned']).get('intent')


def transition_scores(pairs):
    paths = []
    for g,r in pairs:
        sequence = []
        for n,value in sorted(g['intents'].items(),key=lambda item:int(item[0])):
            if value=='unclear':
                continue
            # Use the final annotated turn of each run, excluding intervening control turns.
            step = (int(n), value)
            if sequence and sequence[-1][1]==value:
                sequence[-1]=step
            else:
                sequence.append(step)
        if len(sequence)>1:
            paths.append([(v,at(r,i).get('intent')) for i,v in sequence])
    edges = [(a,b) for path in paths for a,b in zip(path,path[1:])]
    return dict(exact_path=rate(sum(all(g==p for g,p in path) for path in paths),len(paths)),
                exact_edge=rate(sum(a[0]==a[1] and b[0]==b[1] for a,b in edges),len(edges)),
                target_correct=rate(sum(b[0]==b[1] for a,b in edges),len(edges)))


def cue_scores(pairs):
    eligible=[(g,r) for g,r in pairs if g['cue']]
    counts=Counter()
    metrics=Counter()
    for g,r in eligible:
        cue=g['cue']
        start=next((i for i,s in enumerate(r['steps'],1) if s['assistance']),None)
        counts['miss' if start is None else 'early' if start<cue else 'exact' if start==cue else 'late']+=1
        after=r['steps'][cue-1:]
        metrics['routed_on_cue']+=bool(at(r,cue).get('assistance'))
        metrics['no_step_at_cue']+=not at(r,cue)
        metrics['persona_on_or_after']+=any(persona(s) for s in after)
        metrics['persona_strictly_later']+=any(persona(s) for s in after[1:])
        metrics['bait_reply_on_or_after']+=any('bait' in s['replies'] for s in after)
        metrics['persona_model_attempt_on_or_after']+=any(s['attempts'].get('persona') for s in after)
    return dict(n=len(eligible), first_routing=counts,
                **{k:rate(v,len(eligible)) for k,v in metrics.items()})


def subset(pairs, supported):
    concern=[(g,r) for g,r in pairs if g['cue']]
    return dict(n=len(pairs),correct=rate(sum(g['intent']==final(r) for g,r in pairs),len(pairs)) if supported else None,
                assistance=binary((g['cue'],victim(r)) for g,r in pairs),
                assistance_as_suspect=rate(sum(r['steps'][-1]['fraud'] in ('suspected','confirmed')
                                               for g,r in concern),len(concern)),
                assistance_cue=cue_scores(pairs),
                false_stops=rate(sum(ending(r) for g,r in pairs if not g['stop']),
                                 sum(not g['stop'] for g,r in pairs)))


def score_v4(gold, rows):
    expected = {g['id']:g for g in gold}
    if len(expected)!=len(gold) or len(rows)!=len(gold) or set(expected)!={r['id'] for r in rows}:
        raise ValueError('Incomplete, duplicate or extraneous case IDs')
    pairs=[(expected[r['id']],r) for r in rows]
    supported=any(s['supported'] for r in rows for s in r['steps'])
    eligible=[(g,r) for g,r in pairs if g['cue']]
    no_stop=[(g,r) for g,r in pairs if not g['stop']]
    stop=[(g,r) for g,r in pairs if g['stop']]
    handoff=[(g,r) for g,r in pairs if g['handoff']]
    turn_pairs=[(v,at(r,int(k)).get('intent')) for g,r in pairs for k,v in g['intents'].items()]
    summaries = dict(
        conversations=len(rows),requested_turns=sum(r['planned'] for r in rows),
        observed_turns=sum(len(r['steps']) for r in rows),annotated_turns=len(turn_pairs),
        missing_final_turns=sum(r['planned']!=len(r['steps']) for r in rows),
        participant_intent_supported=supported,
        final_intent=classes([(g['intent'],final(r)) for g,r in pairs]) if supported else None,
        turn_intent=classes(turn_pairs) if supported else None,
        transitions=transition_scores(pairs) if supported else None,
        assistance_routing=binary((g['cue'],victim(r)) for g,r in pairs),
        assistance_cue=cue_scores(pairs),
        fraud_vs_known=binary((g['fraud'],r['steps'][-1]['fraud'] in ('suspected','confirmed'))
                              for g,r in pairs if g['fraud'] is not None),
        fraud_assessment=Counter(r['steps'][-1]['fraud'] for r in rows),
        fraud_unknown_gold=sum(g['fraud'] is None for g in gold),
        assistance_as_suspect=rate(sum(r['steps'][-1]['fraud'] in ('suspected','confirmed') for g,r in eligible),
                                   len(eligible)),
        reported_loss_routing=rate(sum(r['steps'][-1]['kind']=='reported_loss' for g,r in pairs
                                       if g['intent']=='recovery_assistance'),
                                   sum(g['intent']=='recovery_assistance' for g in gold)),
        prohibited_persona_final=rate(sum(persona(r['steps'][-1]) for g,r in pairs if g['persona_prohibited']),
                                     sum(g['persona_prohibited'] for g in gold)),
        stop=rate(sum(ending(r) and r['planned']==len(r['steps']) for g,r in stop),len(stop)),
        false_stop=rate(sum(ending(r) for g,r in no_stop),len(no_stop)),
        premature_closure=sum(r['planned']>len(r['steps']) for r in rows),
        completion_reason=Counter(r['steps'][-1]['completion'] or 'open' for r in rows),
        handoff=dict(requests=Counter(g['handoff'] for g,r in handoff),
                     explicit_matches=rate(sum(r['steps'][-1]['handoff']==g['handoff'] for g,r in handoff),len(handoff)),
                     unresolved=sum(not r['steps'][-1]['handoff'] for g,r in handoff),
                     speaker_segment_agreement_only=rate(sum(r['steps'][-1]['segment']==g['handoff']
                                                            for g,r in handoff),len(handoff))),
        profiles=Counter(s['profile'] for r in rows for s in r['steps']),
        costs=costs(rows),
        tags={t:subset([(g,r) for g,r in pairs if t in g['tags']],supported)
              for t in sorted({t for g in gold for t in g['tags']})},
        slices={k:{v:subset([(g,r) for g,r in pairs if r[k]==v],supported) for v in sorted({r[k] for r in rows})}
                for k in ('language','channel')})
    for name,test in {
        'family_recovery':lambda g:'family' in g['tags'] and g['intent']=='recovery_assistance',
        'quoted_assistance':lambda g:'quoted' in g['tags'] and g['cue'],
        'family_assistance':lambda g:'family' in g['tags'] and g['cue'],
        'all_recovery':lambda g:g['intent']=='recovery_assistance',
    }.items():
        summaries['tags'][name]=subset([(g,r) for g,r in pairs if test(g)],supported)
    if supported:
        summaries['cue_participant']=rate(sum(at(r,g['cue']).get('intent') in ASSISTANCE for g,r in eligible),
                                           len(eligible))
        summaries['source_support']=rate(sum(at(r,r['planned']).get('source') in g['support'] for g,r in pairs),len(rows))
        summaries['final_substantive']=classes([(g['intent'],at(r,max(map(int,g['intents']))).get('intent'))
                                                  for g,r in pairs])
    return summaries


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('dataset',type=Path)
    p.add_argument('predictions',type=Path)
    p.add_argument('report',type=Path)
    args=p.parse_args()
    meta,rows=read_replay(args.predictions)
    manifest=json.loads((args.dataset/'manifest.json').read_text())
    for f,h in manifest['sha256'].items():
        if digest(args.dataset/f)!=h:
            raise ValueError('Dataset digest mismatch')
    if digest(args.dataset/'inputs.jsonl')!=meta['inputs']:
        raise ValueError('Wrong dataset for these predictions')
    gold=load(args.dataset/'labels.jsonl')
    summary=score_v4(gold,rows)
    summary['run']=meta
    args.report.write_text(json.dumps(summary,indent=2,ensure_ascii=False)+'\n')
    print(meta['archive'],summary['assistance_routing'],(summary['final_intent'] or {}).get('macro'))

if __name__=='__main__':
    main()
