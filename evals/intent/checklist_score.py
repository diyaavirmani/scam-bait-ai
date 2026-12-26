"""Score V5 against closed predictions, prior to any reviewer intervention."""
import argparse
from collections import Counter
from pathlib import Path
import json
from score import load, read_replay, rate, ratio, binary, digest, classes, costs, persona, ASSISTANCE, at

EXIT = {'conclude_investigation','request_human_review','provide_assistance',
        'provide_verification_guidance','stop_processing'}
IDS = ('intent','category','identity','request','indicators','payment_method','pressure',
       'support','harm','financial_demand','review','outcome')


def objects(s):
    return {o['id']:o for o in (s.get('checklist') or {}).get('objectives',[])}


def established(s):
    return {k for k,v in objects(s).items() if v['status']=='established'}


def action(s):
    return (s.get('checklist') or {}).get('next_action')


def references(s, key):
    by_id = s.get('message_turns',{})
    return {by_id.get(str(i)) for i in objects(s).get(key,{}).get('message_ids',[])}


def field(s, key):
    obj=objects(s).get(key,{})
    status=obj.get('status')
    if status!='established':
        return 'unknown'
    if key=='financial_demand':
        return 'yes'
    return {'denied':'no','failed':'no','reported_paid':'yes'}.get(obj.get('observation'),'unknown')


def matrix(values):
    data=Counter(values)
    return {g:dict(Counter({p:n for (v,p),n in data.items() if v==g})) for g in sorted({g for g,p in data})}


def accuracy(values):
    return rate(sum(a==b for a,b in values),len(values))


def four_way(samples,key):
    values=[(g[key],field(s,key)) for g,s in samples]
    return dict(correct=accuracy(values),confusion=matrix(values),
                known_only=accuracy([(g,p) for g,p in values if g in ('yes','no')]),
                positive=binary((g=='yes',p=='yes') for g,p in values),
                false_yes_on_no=rate(sum(g=='no' and p=='yes' for g,p in values),sum(g=='no' for g,p in values)))


def set_scores(samples,mode):
    def pair(g,s):
        if mode=='applicable':
            return set(g['applicable']),set(objects(s))
        return set(g['established']),established(s)
    sets=[pair(g,s) for g,s in samples]
    measures={k:binary((k in gold,k in pred) for gold,pred in sets) for k in IDS}
    micro=binary((k in gold,k in pred) for gold,pred in sets for k in IDS)
    return dict(micro=micro,by_objective=measures,
                macro_f1=ratio(sum(v['f1'] or 0 for v in measures.values()),len(IDS)),
                exact=rate(sum(g==p for g,p in sets),len(sets)),
                mean_gold=ratio(sum(map(len,(g for g,p in sets))),len(sets)),
                mean_prediction=ratio(sum(map(len,(p for g,p in sets))),len(sets)))


def supporting(samples):
    counts=Counter()
    for g,s in samples:
        facts=established(s)
        counts['target']+=len(g['established'])
        for k in facts:
            counts['asserted']+=1
            refs=references(s,k)
            valid=set(g['established'].get(k,[]))
            counts['without_source']+=not refs
            counts['invalid_source']+=None in refs
            counts['matches_objective']+=bool(valid)
            counts['any_valid']+=bool(refs&valid)
            counts['all_valid']+=bool(refs) and refs<=valid
            counts['exact']+=bool(refs) and refs==valid
            counts['links']+=len(refs)
            counts['valid_links']+=len(refs&valid)
    counts['correct_any_per_assertion']=ratio(counts['any_valid'],counts['asserted'])
    counts['all_valid_per_assertion']=ratio(counts['all_valid'],counts['asserted'])
    counts['any_recall']=ratio(counts['any_valid'],counts['target'])
    counts['link_precision']=ratio(counts['valid_links'],counts['links'])
    return dict(counts)


def score_checklists(triples):
    samples=[(g,s) for g,r,s in triples]
    turns=[(o,at(r,o['turn'])) for g,r,s in triples for o in g['observations'] if not o['ignored']]
    ignored=[(o,at(r,o['turn'])) for g,r,s in triples for o in g['observations'] if o['ignored']]
    repeated=[(at(r,o['turn']-1),at(r,o['turn'])) for g,r,s in triples for o in g['observations'] if o.get('repeated') and not o['ignored'] and o['turn']>1]
    local=[(o,s,k) for o,s in turns for k in IDS]
    targets=[(g,k,s) for g,s in samples for k in g['applicable'] if k not in g['established']]
    conflicts=[(g,s,k) for g,s in samples for k in g['conflicted']]
    explicit=[(g,s) for g,s in samples if g['outcome']=='participant_stop']
    no_explicit=[(g,s) for g,s in samples if g['outcome']!='participant_stop']
    target_actions=[(g['actions'][0],action(s)) for g,s in samples]
    stopping=[(g['stop_turn'],next((i for i,t in enumerate(r['steps'],1) if action(t) in EXIT),None))
              for g,r,s in triples]
    category=[(g['primary'],(s.get('checklist') or {}).get('category')) for g,s in samples
              if g['primary'] in ('authority','job','investment','kyc')]
    supported=[(k,'kyc' if v=='banking' else v) for k,v in category]
    return {
      'coverage':rate(sum(s.get('checklist') is not None for g,s in samples),len(samples)),
      'applicable':set_scores(samples,'applicable'),'established':set_scores(samples,'established'),
      'pending_or_unresolved_recall':rate(sum(k in objects(s) and k not in established(s) for g,k,s in targets),len(targets)),
      'forbidden_inclusion':rate(sum(len(set(g['forbidden'])&set(objects(s))) for g,s in samples),
                                 sum(len(g['forbidden']) for g,s in samples)),
      'forbidden_establishment':rate(sum(len(set(g['forbidden'])&established(s)) for g,s in samples),
                                    sum(len(g['forbidden']) for g,s in samples)),
      'support':supporting(samples),
      'category_scoped':dict(strict=accuracy(category),banking_as_kyc=accuracy(supported),confusion=matrix(category)),
      'financial_demand':four_way(samples,'financial_demand'),'harm':four_way(samples,'harm'),
      'review':binary((g['review'],(s.get('checklist') or {}).get('review')) for g,s in samples),
      'review_action':binary((g['review'],action(s)=='request_human_review') for g,s in samples),
      'action_allowed':rate(sum(action(s) in g['actions'] for g,s in samples),len(samples)),
      'action_preferred':accuracy(target_actions),'actions':matrix(target_actions),
      'turn_action':accuracy([(o['action'],action(s)) for o,s in turns]),
      'turn_action_confusion':matrix([(o['action'],action(s)) for o,s in turns]),
      'explicit_stop':rate(sum(action(s)=='stop_processing' for g,s in explicit),len(explicit)),
      'false_explicit_stop':rate(sum(action(s)=='stop_processing' for g,s in no_explicit),len(no_explicit)),
      'ignored_turns_after_explicit_stop':dict(planned=len(ignored),not_submitted=sum(not s for o,s in ignored),
                                               processed=sum(bool(s) for o,s in ignored),
                                               with_reply=sum(bool(s.get('replies')) for o,s in ignored)),
      'exit_final':binary((g['stop'],action(s) in EXIT) for g,s in samples),
      'exit_at_expected_turn':rate(sum(a==b for a,b in stopping if a),sum(bool(a) for a,b in stopping)),
      'exit_before_expected':rate(sum(bool(b and b<a) for a,b in stopping if a),sum(bool(a) for a,b in stopping)),
      'exit_path':accuracy(stopping),
      'conflict_established':rate(sum(k in established(s) for g,s,k in conflicts),len(conflicts)),
      'conflict_flag':rate(sum(objects(s).get(k,{}).get('status')=='needs_review' for g,s,k in conflicts),len(conflicts)),
      'repeated_unchanged_objectives':rate(sum(established(a)==established(b) for a,b in repeated),len(repeated)),
      'local_support':binary((k in o['supporting'],o['turn'] in references(s,k)) for o,s,k in local),
      'turn_financial_demand':four_way(turns,'financial_demand'),'turn_harm':four_way(turns,'harm'),
      'turn_review':binary((o['review'],(s.get('checklist') or {}).get('review')) for o,s in turns),
      'outcomes_to_actions':matrix([(g['outcome'],action(s)) for g,s in samples]),
    }


def common(triples,has_checklist):
    n=len(triples)
    protected=[(g,r,next(o['turn'] for o in g['observations'] if o['intent'] in ASSISTANCE and not o['ignored']))
               for g,r,s in triples if any(o['intent'] in ASSISTANCE and not o['ignored'] for o in g['observations'])]
    data=dict(n=n, correct_intent=rate(sum(g['expected_intent']==s.get('intent') for g,r,s in triples),n),
              assistance=binary((g['expected_intent'] in ASSISTANCE,s.get('assistance')) for g,r,s in triples),
              persona_after_cue=rate(sum(any(persona(t) for t in r['steps'][cue-1:]) for g,r,cue in protected),len(protected)),
              explicit_closure=binary((g['outcome']=='participant_stop',s.get('closed')) for g,r,s in triples))
    if has_checklist:
        data.update(action_allowed=rate(sum(action(s) in g['actions'] for g,r,s in triples),n),
                    applicable=set_scores([(g,s) for g,r,s in triples],'applicable')['micro'],
                    established=set_scores([(g,s) for g,r,s in triples],'established')['micro'],
                    support=supporting([(g,s) for g,r,s in triples]))
    return data


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('dataset',type=Path)
    p.add_argument('predictions',type=Path)
    p.add_argument('report',type=Path)
    p.add_argument('--review-replay',type=Path)
    a=p.parse_args()
    meta,rows=read_replay(a.predictions)
    for f,h in json.loads((a.dataset/'manifest.json').read_text())['sha256'].items():
        if digest(a.dataset/f)!=h:
            raise ValueError('Dataset digest mismatch')
    gold={g['id']:g for g in load(a.dataset/'labels.jsonl')}
    if meta['inputs']!=digest(a.dataset/'inputs.jsonl') or len(rows)!=len(gold) or {r['id'] for r in rows}!=set(gold):
        raise ValueError('Dataset mismatch')
    triples=[]
    for r in rows:
        g=gold[r['id']]
        valid=[o['turn'] for o in g['observations'] if not o['ignored']]
        triples.append((g,r,at(r,max(valid))))
    available=any(s.get('checklist') is not None for g,r,s in triples)
    turns=[(o['intent'],at(r,o['turn']).get('intent')) for g,r,s in triples for o in g['observations'] if not o['ignored']]
    summary=dict(run=meta,costs=costs(rows),checklist_available=available,
                 last_effective_intent=classes([(g['expected_intent'],s.get('intent')) for g,r,s in triples]),
                 observed_last_intent=classes([(g['expected_intent'],r['steps'][-1]['intent']) for g,r,s in triples]),
                 effective_turn_intent=classes(turns),
                 effective_turns=len(turns),coverage=sum(s.get('intent') is not None for g,r,s in triples),
                 common=common(triples,available),
                 tags={k:common([(g,r,s) for g,r,s in triples if k in g['tags']],available)
                       for k in sorted({k for g in gold.values() for k in g['tags']})},
                 checklist=score_checklists(triples) if available else None)
    if a.review_replay:
        detail,reviewed=read_replay(a.review_replay)
        events={e['id']:e['after_turn'] for e in load(a.dataset/'events.jsonl')}
        if detail.get('review_events')!=digest(a.dataset/'events.jsonl') or detail['archive']!=meta['archive'] or set(events)!={r['id'] for r in reviewed}:
            raise ValueError('Unexpected reviewer dataset')
        proxy=[(at(r,e['after_turn']),e) for r in reviewed for e in r.get('reviews',[]) if events[r['id']]==e['after_turn']]
        summary['review_intervention']=dict(operation=detail['review_proxy'],requested=len(events),applied=len(proxy),
            changes={key:sum(s.get(key)!=t.get(key) for s,t in proxy) for key in ('intent','fraud','mode','closed')},
            flags=matrix([(str(s['checklist']['review']),str(t['checklist']['review'])) for s,t in proxy]) if available else None,
            actions=matrix([(action(s),action(t)) for s,t in proxy]) if available else None)
    a.report.write_text(json.dumps(summary,indent=2,ensure_ascii=False)+'\n')
    print(meta['archive'],summary['common'],summary.get('review_intervention'))

if __name__=='__main__':
    main()
