"""Cross-tabulate matched scenarios and construct the numerical summary in Table 9."""
from pathlib import Path
import csv
import json
from itertools import product
from math import isclose

def write(out):
    def read(name):
        with (out / (name + '.csv')).open(encoding='utf-8-sig') as f:
            return list(csv.DictReader(f))

    def one(data, **key):
        row, = [r for r in data if all(r[k] == v for k,v in key.items())]
        return row

    def emit(name, header, data):
        with (out / (name + '.csv')).open('w', encoding='utf8', newline='') as f:
            w = csv.writer(f, lineterminator='\n')
            w.writerow(header)
            w.writerows(data)

    def pct(a, b):
        return 100 * (float(a) / float(b) - 1)

    m = {}
    def metric(name, value, unit, source):
        assert name not in m
        m[name] = (float(value), unit, source)
        return float(value)

    data = [x for x in read('damage_pairs') if x['profile'] in ('A','L') and x['portfolio']=='base']
    assert len(data)==3024 and {r['cat'] for r in data}=={'n10_s54'}
    fields = ['onset','model','rate','basis','offset']
    grid = set(product(*[set(r[f] for r in data) for f in fields]))
    assert len(grid)==504
    by = []
    for y,route in product(('1945','1980','1995'),('A','L')):
        group = [r for r in data if r['year']==y and r['profile']==route]
        assert len(group)==504 and {tuple(r[k] for k in fields) for r in group}==grid
        pairs = [(float(r['native']),float(r['expanded'])) for r in group]
        assert all(0<=a<=1 and 0<=b<=1 and .5 not in (a,b) for a,b in pairs)
        delta = [100*(b-a) for a,b in pairs]
        assert all(isclose(v,float(r['diff']),abs_tol=1e-8) for r,v in zip(group,delta))
        up = sum(a<.5<b for a,b in pairs)
        down = sum(b<.5<a for a,b in pairs)
        eligible = sum(a<.5 for a,b in pairs)
        assert up==sum(int(r['cross']) for r in group)
        by.append([y,'connected' if route=='A' else 'legacy',len(pairs),
                   sum(v>0 for v in delta),sum(v<0 for v in delta),eligible,up,down,
                   100*up/len(pairs),100*up/eligible,min(delta),max(delta)])
    assert sum(x[2] for x in by)==len(data) and all(x[3]+x[4]<=x[2] and x[6]<=x[5] for x in by)
    assert {r['offset'] for r in data if float(r['diff'])<0}=={'0.3','0.5'}
    emit('robustness_strata','start routing pairs rises falls native_below_half up down up_per_100_pairs up_per_100_below min_pp max_pp'.split(),by)
    for i,label in enumerate(['pairs','rises','falls','eligible','up','down'],2):
        metric(label,sum(x[i] for x in by),'design count','damage_pairs')
    def wind(**change):
        cond=dict(year='1980',profile='A',onset='25.7',model='class',rate='Tu',basis='floor',offset='0')
        return 100*float(one(data,**(cond|change))['expanded'])
    e = one(data,year='1980',profile='A',onset='25.7',model='class',rate='Tu',basis='floor',offset='0')
    for k in ['native','hourly','expanded']:
        metric(k,100*float(e[k]),'wind %','damage_pairs')
    for k,v in [('lower_onset',wind(onset='23.0')),('higher_onset',wind(onset='28.5')),
                ('legacy_route',wind(profile='L')),('uniform',wind(model='uniform')),
                ('scaled',wind(rate='scaled')),('raw',wind(rate='raw'))]:
        metric(k,v,'wind %','damage_pairs')
    deleted=one(read('selection_leverage'),sample='n10_s54',start='1980',removed='10')
    metric('deleted',100*float(deleted['remaining_share']),'wind %','selection_leverage')
    metric('wind_removed',100*float(deleted['wind_fraction']),'% of wind loss','selection_leverage')
    port=read('portfolio_city')
    for cost in ['low','primary','high']:
        r=one(port,cat='n10_s54',start='1980',profile='A',test=cost)
        metric(cost+'_eal',float(r['total'])/1e6,'million 2019 CNY/year','portfolio_city')
        metric(cost+'_share',100*float(r['wind'])/float(r['total']),'wind %','portfolio_city')
    assert isclose(m['primary_share'][0],wind(),abs_tol=1e-7)
    tide=read('barrier_city')
    gross,inc=[],[]
    for i in range(9):
        g,b,h=[one(tide,catalogue='n10_s54',start='1980',phase='p'+str(i),mode=k) for k in ('gross','background','increment')]
        assert isclose(float(g['A'])-float(b['A']),float(h['A']),abs_tol=.00001)
        assert g['wind']==h['wind']
        for target,r in [(gross,g),(inc,h)]:
            target.append(100*float(r['wind'])/(float(r['wind'])+float(r['A'])))
    assert max(gross)<50<min(inc)
    for label,z in [('gross',gross),('increment',inc)]:
        metric(label+'_min',min(z),'wind %','barrier_city')
        metric(label+'_max',max(z),'wind %','barrier_city')
    river=json.loads((out/'huangpu_U18.json').read_text('utf8'))
    for stage in '01':
        for mode in ('total','surge'):
            for tag,v in zip(('min','max'),river[stage]['pct_'+mode]):
                metric('defence_'+stage+'_'+mode+'_'+tag,v,'reduction %','huangpu_U18')
        a,b=[one(read('interaction_r05'),stage_offset_m=stage,catalogue='n10_s54',start_year='1945',config=k) for k in ('all_zero','all_1')]
        metric('coupling_'+stage,(float(b['A_total'])-float(a['A_total']))/1e6,'million 2019 CNY/year','interaction_r05')
        if stage=='0':
            for key in ('total','surge'):
                metric('cut_'+key,-pct(a['C_'+key],a['A_'+key]),'reduction %','interaction_r05')
    sea=read('offset_current')
    def amount(case):
        return float(one(sea,catalogue='n10_s54',start='1945',scenario=case,treatment='raw',
                         level='zero' if case=='ref' else 'global50')['surge'])
    for case in ('245','585'):
        metric('sea_'+case,amount(case)/amount('ref'),'water loss multiple','offset_current')
    c=one(read('drivers_levels'),case='R05')
    for k in ['CRI','without_D','H_only']:
        metric(k,c[k],'CRI points','drivers_levels')
    metric('urban',100*(float(c['E'])+float(c['V']))/(float(c['CRI'])-100),'% of growth','drivers_levels')
    scores=read('valid_scores')
    for k in ['0','seasonal_H']:
        metric('rmse_'+k,one(scores,rule=k)['RMSE'],'CRI points','valid_scores')
    corr=one(read('channel_blocks'),series='price',method='Spearman',months='12')
    for k in ('estimate','low','high'):
        metric('rho_'+k,corr[k],'historical rank correlation','channel_blocks')
    mat=read('channel_matrix')
    for k in ('pure','fixed','dynamic'):
        r=one(mat,source='listing',seed='42',n='500',rule='history',assignment='separate',feedback='1',housing=k)
        metric(k,pct(r['high'],r['reference']),'CCHI gap %','channel_matrix')
    rates=read('rates_rate_sensitivity')
    for tag in ('primary','unit_drift_only'):
        r=one(rates,scenario='ssp585',test=tag)
        for label,key in [('retained','CCHI_p50'),('rematched','CCHI_rematched_p50')]:
            value=pct(r[key],one(rates,scenario='baseline',test='primary')[key])
            if tag=='primary':assert isclose(value,m['pure'][0],abs_tol=1e-8)
            else:metric('unit_'+label,value,'CCHI gap %','rates_rate_sensitivity')
    controls=[float(x['contrast']) for x in read('pair_controls') if x['scenario']=='ssp585']
    assert len(controls)==50
    for k,v in [('min',min(controls)),('max',max(controls))]:
        metric('pair_'+k,v,'CCHI gap %','pair_controls')
    emit('assumption_effects',['metric','value','unit','source_stem'],[[k,format(v,'.12g'),u,s] for k,(v,u,s) in m.items()])
    v={k:r[0] for k,r in m.items()}
    lines=[
    ['Catalogue','IBTrACS tracks, study sampling rule','Native, hourly and perturbed tracks (U45–U46)',
     'Wind shares {native:.1f}%, {hourly:.1f}% and {expanded:.1f}%. Omitting the ten highest wind-loss paths leaves {deleted:.1f}%.'],
    ['Wind damage','Mainland fit at 112.8 m/s with assumed class factors','Onset 25.7 m/s tested at 23 and 28.5 m/s (U5, U53)',
     'Wind share {higher_onset:.1f}–{lower_onset:.1f}%. Removing class factors gives {uniform:.1f}% at 25.7 m/s.'],
    ['Flood damage','Tu and Ke rates on affected floors','Earlier rates × 0.176 or × 1 on the same floors (U54)',
     'Wind share {expanded:.1f}% with local rates, {scaled:.1f}% and {raw:.1f}% with earlier rates.'],
    ['Water entry','Study routing and assumed floor height','Two routes and offsets of 0–0.50 m (U55–U56, U69)',
     'Legacy inundation gives {legacy_route:.1f}% wind. All {falls:.0f} declines in the full grid occur at offsets ≥0.30 m.'],
    ['Tidal losses','Offshore tides, study accounting rule','Nine paired phases at common sites (U38)',
     'Wind share {gross_min:.1f}–{gross_max:.1f}% with all water loss, {increment_min:.1f}–{increment_max:.1f}% above background.'],
    ['Unit costs','Tu et al. by use','Low and high costs (U50)',
     'EAL {low_eal:.0f}–{high_eal:,.0f} million CNY. Wind share {low_share:.1f}–{high_share:.1f}%.'],
    ['Interaction','Assumed κ = 0','All κ from 0 to 1, runoff off (U29)',
     'Open EAL rises by {coupling_0:.3f} million CNY, or {coupling_1:.3f} million at +1 m.'],
    ['Defences','Idealised coast and river','81 river settings at +0 and +1 m (U18)',
     'A to C cuts total loss by {cut_total:.2f}% and water loss by {cut_surge:.0f}% at baseline. Total cut at +1 m is {defence_1_total_min:.2f}–{defence_1_total_max:.2f}%.'],
    ['Sea level','AR6 global medians applied locally','+0.20 and +0.23 m with scaled winds (U31)',
     'Open surge EAL reaches {sea_245:.2f} and {sea_585:.2f} times baseline.'],
    ['Climate index','Study weights and feedback','Omit damage or keep hazard alone (U25, U61)',
     'December 2023 CRI falls from {CRI:,.2f} to {without_D:,.2f} or {H_only:.2f}, respectively.'],
    ['Hazard drift','Assumed transfer of warming rates','Multiplier 2 to 1 (§1.6.2, U69)',
     'Gap falls from {pure:.2f}% to {unit_rematched:.2f}% after rematching or {unit_retained:.2f}% with pairs retained.'],
    ['Housing tail','Price only by design','Fixed or changing physical tail (U66)',
     'Gap {pure:.2f}%, {fixed:.2f}% and {dynamic:.2f}% at fixed assignments within each scenario.'],
    ['Pairing','Historical rank {rho_estimate:.3f} used as a target','Five rules including block limits (U21, U64)',
     'Gap {pair_min:.2f}–{pair_max:.2f}% across rules, five seeds and 500 or 1,000 pairs.']]
    emit('table9',['Assumption','Evidence','Alternatives','Effect on estimates'],[[s.format(**v) for s in row] for row in lines])

if __name__=='__main__':
    write(Path(__file__).resolve().parents[1]/'recomputed')


