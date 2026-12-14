import os, sys, time
from datetime import date
import requests, pandas as pd
S = requests.Session(); S.headers['User-Agent'] = 'BIO-INTEL-MOB-KPI-dashboard/1.0 (research; scheduled update)'
TIMEOUT = 180
DATA = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else '_ine_probe/test_out')
KPI_DIR = {1: 'KPI01', 2: 'KPI02', 4: 'KPI04', 15: 'KPI15'}
REPORT = []
def get(url, **kw):
    for i in range(4):
        try:
            r = S.get(url, timeout=TIMEOUT, **kw)
            if r.status_code in (429, 500, 502, 503, 504): raise requests.HTTPError(r.status_code)
            return r
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError):
            if i == 3: raise
            time.sleep(10 * (i + 1))
def store(df, city, kpi, name):
    path = os.path.join(DATA, city, KPI_DIR[kpi], name + '.csv'); os.makedirs(os.path.dirname(path), exist_ok=True)
    df.to_csv(path, index=False); REPORT.append(('UPDATED', name, f'{len(df)} rows'))
def job(fn, *a, label=''):
    try: fn(*a)
    except Exception as e: REPORT.append(('FAILED', label, f'{type(e).__name__}: {e}'))
# ---------------------------------------------------------------- INE Portugal (Statistics Portugal) JSON API - Cascais pilot
# INE refuses some cloud IP ranges; when it does, the job fails and the previous files are kept.
INE = 'https://www.ine.pt/ine/json_indicador/pindica.jsp'
# geography codes depend on the NUTS version of each INE table; the first set that returns data is used
INE_GEO = [{'1A01105': 'Cascais', '1A0': 'Grande Lisboa', 'PT': 'Portugal'},            # NUTS 2024
           {'1701105': 'Cascais', 'PT': 'Portugal'},                                    # NUTS 2013 (170 = AML, not used)
           {'1105': 'Cascais', '1A0': 'Grande Lisboa', 'PT': 'Portugal'},               # Census tables
           {'1711105': 'Cascais', '171': 'Grande Lisboa', 'PT': 'Portugal'}]            # NUTS 2002
INE_FIRST_YEAR = 2005
# (file, kpi, [varcd, ...] oldest table first - later tables win for overlapping years, {dim: code} filters)
INE_JOBS = [
    ('ine_acidentes_com_vitimas', 4, ['0002131', '0008639', '0012774'], {'dim_3': 'T', 'dim_4': 'T'}),
    ('ine_vitimas_acidentes', 4, ['0002132', '0008640', '0012775'], {}),
    ('ine_veiculos_novos_ligeiros_passageiros_1000hab', 1, ['0008464', '0013171'], {'dim_3': '11'}),
    ('ine_populacao_residente', 1, ['0008273', '0012918'], {'dim_3': 'T', 'dim_4': 'T'}),
    ('ine_consumo_combustivel_automovel_hab', 2, ['0008158', '0014459'], {}),
    ('ine_pendular_transporte_individual_pct', 15, ['0009040', '0013346'], {}),
    ('ine_pendular_transporte_publico_pct', 15, ['0009041', '0013347'], {}),
    ('ine_pendular_a_pe_pct', 15, ['0009039', '0013345'], {}),
]
INE_COLS = ['area', 'ano', 'dim_3', 'dim_3_t', 'dim_4', 'dim_4_t', 'valor', 'varcd', 'geocod']

def ine_year(varcd, year, geos):
    r = get(INE, params={'op': '2', 'varcd': varcd, 'Dim1': f'S7A{year}', 'Dim2': ','.join(geos), 'lang': 'PT'})
    if r.status_code != 200:
        raise RuntimeError(f'INE {varcd} HTTP {r.status_code}')
    js = r.json()
    js = js[0] if isinstance(js, list) and js else js
    return (js or {}).get('Dados') if isinstance(js, dict) else None

def ine_table(varcd):
    """All years x the first geography code set that this table accepts -> tidy rows."""
    this_year = date.today().year
    for geo in INE_GEO:
        probe = next((y for y in (this_year - 1, this_year - 2, 2021, 2011) if ine_year(varcd, y, geo)), None)
        if probe: break
    else:
        return []
    rows = []
    for y in range(INE_FIRST_YEAR, this_year + 1):
        dados = ine_year(varcd, y, geo) or {}
        for per, recs in dados.items():
            for x in recs:
                v = str(x.get('valor', '')).strip().replace(',', '.')
                if x.get('geocod') not in geo or v == '': continue
                try: v = float(v)
                except ValueError: continue
                rows.append({'area': geo[x['geocod']], 'ano': int(str(per)[:4]), 'dim_3': x.get('dim_3', ''), 'dim_3_t': x.get('dim_3_t', ''),
                             'dim_4': x.get('dim_4', ''), 'dim_4_t': x.get('dim_4_t', ''), 'valor': v, 'varcd': varcd, 'geocod': x['geocod']})
        time.sleep(0.3)
    return rows

def run_ine():
    for name, kpi, varcds, flt in INE_JOBS:
        def one(name=name, kpi=kpi, varcds=varcds, flt=flt):
            parts = []
            for rank, vc in enumerate(varcds):
                t = pd.DataFrame(ine_table(vc), columns=INE_COLS)
                for k, v in flt.items():
                    # older tables may lack a dimension (e.g. 0002131 has no dim_4): treat a missing dim as the filtered total
                    t = t[t[k].astype(str).isin([v, ''])].copy(); t[k] = v
                t['_rank'] = rank
                parts.append(t)
            d = pd.concat(parts, ignore_index=True)
            if d.empty: raise RuntimeError('no INE rows (blocked or codes changed)')
            # later (newer NUTS) tables win where years overlap
            d = d.sort_values('_rank').drop_duplicates(['area', 'ano', 'dim_3', 'dim_4'], keep='last').drop(columns='_rank')
            d = d.astype({'ano': int}).sort_values(['area', 'dim_3', 'dim_4', 'ano']).reset_index(drop=True)
            store(d, 'Cascais', kpi, name)
        job(one, label=f'Cascais/{name}')


if __name__ == '__main__':
    run_ine()
    for r in REPORT: print(*r, sep=' | ')
