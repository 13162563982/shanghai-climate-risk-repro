"""Compare two treatments of missing community years using R06 district sums."""
import csv
import json
import subprocess
import sys
from pathlib import Path
from collections import defaultdict
from math import fsum

root = Path(__file__).resolve().parent
folder = root / 'reviewer' / 'exposure'
designs = ('oldest_missing', 'district_height_mix', 'primary')

def main():
    subprocess.run([sys.executable, '-I', '-B', str(folder/'verify_exposure.py')], check=True)
    by_case = defaultdict(lambda: defaultdict(dict))
    with (folder/'recomputed'/'exposure_district.csv').open(encoding='utf8', newline='') as f:
        for r in csv.DictReader(f):
            if r['design'] in designs:
                key = (r['catalogue'], r['start_year'], r['profile'])
                by_case[key][r['design']][r['district']] = r
    results = []
    for key, data in sorted(by_case.items()):
        old, mix, base = [data[k] for k in designs]
        if len(old) != 16 or old.keys() != mix.keys() or old.keys() != base.keys():
            raise ValueError(f'Incomplete districts in {key}')
        if any(len({data[k][d]['exposure'] for k in designs}) != 1 for d in old):
            raise ValueError(f'Unmatched exposures in {key}')
        entry = dict(zip(('catalogue','start_year','profile'), key))
        for k in designs:
            table = data[k]
            leader = max(table, key=lambda d: float(table[d]['per_thousand']))
            entry[k] = dict(total_cny=fsum(float(r['total']) for r in table.values()),
                            relative_leader=leader, leader_per_thousand=float(table[leader]['per_thousand']))
        for metric in ('absolute_rank','relative_rank'):
            entry[metric] = {d:[int(old[d][metric]),int(mix[d][metric])]
                             for d in sorted(old) if old[d][metric] != mix[d][metric]}
            entry[metric+'_mix_vs_primary'] = {d:[int(base[d][metric]),int(mix[d][metric])]
                                              for d in sorted(old) if base[d][metric] != mix[d][metric]}
        results.append(entry)
    counts = dict(cases=len(results), absolute_unchanged=sum(not r['absolute_rank'] for r in results),
                  relative_unchanged=sum(not r['relative_rank'] for r in results),
                  leader_unchanged=sum(r[designs[0]]['relative_leader']==r[designs[1]]['relative_leader'] for r in results))
    if counts["cases"] != 3*3*3 or not all(0<=v<=counts["cases"] for v in counts.values()):
        raise ValueError(f'Unexpected rank comparisons {counts}')
    out = root/'recomputed'
    out.mkdir(exist_ok=True)
    (out/'district_age.json').write_text(json.dumps(dict(counts=counts, comparisons=results), indent=2)+'\n', encoding='utf8')
    print(counts)

if __name__ == '__main__':
    main()
