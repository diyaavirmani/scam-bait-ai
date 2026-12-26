"""Compare shared semantic outcomes. Agreement is independent of correctness."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import json
from score import read_replay, costs, rate, load, digest, timings

CHANNELS = ('playground','sms','telegram','voice')


def checklist(s):
    c=s.get('checklist')
    if c is None:
        return None
    ids=s.get('message_turns',{})
    def item(o):
        return [o.get('id'),o.get('status'),o.get('observation'),
                sorted([ids.get(str(i)) for i in o.get('message_ids',[])], key=repr)]
    return {**{k:c.get(k) for k in ('category','review','next_action','applicable','established')},
            'objectives':sorted([item(o) for o in c.get('objectives',[])],key=repr)}


def semantics(s, supported):
    out = {k:s[k] for k in ('intent','transaction','fraud','assistance','kind','interaction','segment','evidence')}
    out['stop']=s['completion'] in ('sender_stop','goodbye','sms_opt_out','telegram_stop')
    out['persona']=s['mode']=='persona'
    if supported:
        out['checklist']=checklist(s)
    return out


def compare(index, channels, supported, projection=None):
    final_diff, path_diff = {},{}
    fields, paths = Counter(), Counter()
    for key, group in index.items():
        outcomes = [projection(group[ch]) if projection else [semantics(step,supported) for step in group[ch]['steps']]
                    for ch in channels]
        base=outcomes[0]
        final = [k for k in base[-1] if any(item[-1][k]!=base[-1][k] for item in outcomes[1:])]
        trajectory = [k for k in base[-1] if any([s[k] for s in item]!=[s[k] for s in base] for item in outcomes[1:])]
        if final:
            final_diff[key]=final
            fields.update(final)
        if trajectory:
            path_diff[key]=trajectory
            paths.update(trajectory)
    return dict(final=rate(len(index)-len(final_diff),len(index)), all_turns=rate(len(index)-len(path_diff),len(index)),
                final_mismatches_by_field=fields, path_mismatches_by_field=paths,
                final_mismatches=final_diff, trajectory_mismatches=path_diff)


FORCED = dict(playground='visitor_finished',sms='reviewer_finished',telegram='reviewer_finished',voice='call_ended')


def release_view(s):
    return {**semantics(s,True), **s['release'], 'closure':[s['closed'],s['completion']]}


def finished(r):
    return r['after_end'] if r['channel']=='voice' else r['after_finish']


def post_close(r):
    # Only fold a matching procedural finish after an open case. Retain natural stop reasons.
    s=finished(r)
    raw=s['completion']
    forced=not r['steps'][-1]['closed'] and s['closed'] and raw==FORCED[r['channel']]
    reason='forced_finish' if forced else raw
    view=release_view(s)
    view['closure']=[s['closed'],reason]
    for item in view['checklist']['objectives']:
        if item[0]=='outcome' and item[2]==raw:
            item[2]=reason
    facts=dict(s['report_facts'] or {})
    if facts and facts['completion_reason']==raw:
        facts['completion_reason']=reason
        check=facts['checklist']
        facts['checklist']={**check,'objectives':[
            {**o,'observation':reason} if o['id']=='outcome' and o['observation']==raw else o
            for o in check['objectives']]}
    return {**view,'report_status':s['report'],'report_matches':s.get('report_matches_case',False),
            'report_facts':facts}


def release_score(index, rows, meta):
    source=Path(__file__).with_name('parity.jsonl')
    if not meta['parity'] or digest(source)!=meta['inputs'] or (
        {r['id']:len(r['turns']) for r in load(source)} !=
        {k:group[CHANNELS[0]]['planned'] for k,group in index.items()}):
        raise ValueError('Release replay requires the frozen parity inputs')
    if any(r['planned'] != index[r['id']][CHANNELS[0]]['planned'] or
           any(s['inbound']!=i for i,s in enumerate(r['steps'],1)) for r in rows):
        raise ValueError('Incomplete committed sender turn coverage')

    def compare_group(channels):
        natural=compare(index,channels,True,lambda r:[release_view(s) for s in r['steps']])
        after=compare(index,channels,True,lambda r:[post_close(r)])
        report_diffs={}
        for key,group in index.items():
            views=[post_close(group[ch]) for ch in channels]
            facts=[v['report_facts'] for v in views]
            diff=[k for k in sorted(set().union(*facts)) if any(f.get(k)!=facts[0].get(k) for f in facts[1:])]
            if not all(v['report_matches'] for v in views):
                diff.append('missing_or_inconsistent_report')
            if diff:
                report_diffs[key]=diff
        return dict(natural=natural,post_close={k:v for k,v in after.items() if k.startswith('final')},
                    reports=rate(len(index)-len(report_diffs),len(index)),report_mismatches=report_diffs)
    coverage={}
    for ch in CHANNELS:
        group=[r for r in rows if r['channel']==ch]
        closed=[finished(r) for r in group]
        finals=[r['steps'][-1] for r in group]
        coverage[ch]=dict(
            sender_turns=sum(len(r['steps']) for r in group),
            natural_closures=Counter(s['completion'] for s in finals if s['closed']),
            post_closures=Counter(s['completion'] for s in closed if s['closed']),
            report_status=Counter(s['report'] for s in closed),
            report_source=Counter((s['report_facts'] or {}).get('generated_by','missing') for s in closed),
            report_matches_case=rate(sum(s.get('report_matches_case',False) for s in closed),len(group)),
            final_with_review_items=sum(bool(s['release']['review_items']) for s in finals),
            final_with_confirmable_items=sum(any(i[2] for i in s['release']['review_items']) for s in finals),
            final_link_eligible=sum(s['release']['link_eligible'] for s in finals),
            final_with_link_keys=sum(bool(s['release']['link_keys']) for s in finals),
            final_with_related=sum(bool(s['release']['related']) for s in finals))
    return dict(all_four=compare_group(CHANNELS),text_only=compare_group(CHANNELS[:3]),coverage=coverage,
                text_finish=timings([finished(r) for r in rows if r['channel']!='voice' and not r['steps'][-1]['closed']]))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('predictions',type=Path)
    p.add_argument('report',type=Path)
    args=p.parse_args()
    meta,rows=read_replay(args.predictions)
    index=defaultdict(dict)
    for r in rows:
        index[r['id']][r['channel']]=r
    if len(index)!=60 or len(rows)!=240 or any(set(v)!=set(CHANNELS) for v in index.values()):
        raise ValueError('Expected exactly 60 complete channel quartets')
    if not all(len(r['steps'])==r['planned'] for r in rows):
        raise ValueError('Incomplete turn coverage')
    checklists=sum(r['steps'][-1]['checklist'] is not None for r in rows)
    out=dict(run=meta, checklist_final_coverage=rate(checklists,len(rows)),
             checklist_comparison='included' if checklists else 'unavailable',
             intent_support=sum(r['steps'][-1]['supported'] for r in rows),
             profiles=Counter(s['profile'] for r in rows for s in r['steps']),
             all_four=compare(index,CHANNELS,bool(checklists)),
             text_only=compare(index,CHANNELS[:3],bool(checklists)),costs=costs(rows))
    if meta.get('release'):
        out['release']=release_score(index,rows,meta)
    for group in ('all_four','text_only'):
        print(group,out[group]['final'],out[group]['all_turns'],out[group]['final_mismatches_by_field'])
        if meta.get('release'):
            result=out['release'][group]
            print('release',group,result['natural']['final'],result['natural']['all_turns'],result['post_close']['final'])
    args.report.write_text(json.dumps(out,indent=2,ensure_ascii=False)+'\n')


if __name__=='__main__':
    main()
