import sys, pathlib, re, io
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go
from supabase import create_client
from utils.tema_iuh import aplicar_tema, sidebar_logo, page_header
from utils.similares import canonico

def _br(v):
    """Formata número em padrão brasileiro: 1.234.567,89"""
    try:
        if pd.isna(v): return ''
        s = f"{float(v):,.0f}"
        return s.replace(',', 'X').replace('.', ',').replace('X', '.')
    except Exception:
        return str(v)

def _brl(v):
    """Formata valor monetário em padrão brasileiro: R$ 1.234.567"""
    try:
        if pd.isna(v): return ''
        s = f"{float(v):,.0f}"
        return 'R$ ' + s.replace(',', 'X').replace('.', ',').replace('X', '.')
    except Exception:
        return str(v)

def _norm_item_nome(nome):
    """Normaliza nome de item aplicando o canônico do grupo de similares."""
    n = str(nome).strip()
    return canonico(n)  # canonico() retorna upper; similares consolidados

def _to_xlsx(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as writer:
        df.to_excel(writer, index=False)
    return buf.getvalue()

st.set_page_config(page_title="Previsão de Estoque | IUH Digital", page_icon="📦", layout="wide")
aplicar_tema()
from utils.auth import requer_login
requer_login("Previsao_Estoque")

SUPABASE_URL = st.secrets["SUPABASE_URL"]
SUPABASE_KEY = st.secrets["SUPABASE_KEY"]

STATUS_INSTALADO  = {'Ativo', 'Instalado com Pend.', 'Instalado com Pendência'}
STATUS_A_EXECUTAR = {'Atribuído', 'Implantação em andamento', 'Agendado'}
STATUS_SUSPENSO   = {'Impedido', 'Cancelado', 'Suspenso', 'Em Reforma'}

FASE_RAW_EXCLUIR    = {'PROJETO KONEKTA - ESCOLAS MA'}
FABRICANTE_EXCLUIR  = {'BITNET'}

_FASE_MAP_5 = {'4.3','4.4','4.5','4.6','4.7','4.8','4.9'}

def _norm_fase(f):
    f = str(f).strip().upper()
    if 'ADIC' in f: return '4.2 ADICIONAL'
    if '5.0' in f or 'KONEKTA' in f or 'FASE 2' in f or 'FASE 3' in f or 'FASE 4' in f or 'FASE 5' in f: return '5.0'
    if '4.2' in f: return '4.2'
    if '4.1' in f or 'FASE 1' in f: return '4.1'
    if 'SAT' in f: return 'SATÉLITE'
    if any(x in f for x in _FASE_MAP_5): return '5.0'
    return f

# ─────────────────────────────────────────────────────────────────────────────
# CARGA (tudo do Supabase)
# ─────────────────────────────────────────────────────────────────────────────
@st.cache_resource
def get_sb():
    return create_client(SUPABASE_URL, SUPABASE_KEY)

def _load_all(table, select='*'):
    sb = get_sb()
    rows, page, size = [], 0, 1000
    while True:
        r = sb.table(table).select(select).range(page*size, (page+1)*size-1).execute()
        if not r.data: break
        rows.extend(r.data)
        page += 1
    return pd.DataFrame(rows)

@st.cache_data(ttl=600)
def load_circuitos():
    df = _load_all('circuitos_ri')
    if df.empty: return df
    # Excluir Konekta e BITNET
    if 'fase_raw' in df.columns:
        df = df[~df['fase_raw'].str.upper().str.strip().isin(FASE_RAW_EXCLUIR)]
    if 'fabricante' in df.columns:
        df = df[~df['fabricante'].fillna('').str.upper().str.strip().isin(FABRICANTE_EXCLUIR)]
    df['fase'] = df['fase_raw'].apply(_norm_fase)
    for c in ['kit_plan','aps_plan','kit_impl','aps_impl']:
        df[c] = pd.to_numeric(df[c], errors='coerce').fillna(0)
    if 'cabo_metros' not in df.columns:
        df['cabo_metros'] = 0
    df['cabo_metros'] = pd.to_numeric(df['cabo_metros'], errors='coerce').fillna(0)
    return df

@st.cache_data(ttl=3600)
def load_topologia():
    df = _load_all('topologia_kit')
    if df.empty: return df
    df['fase_norm'] = df['fase'].apply(_norm_fase)
    df['qtd'] = pd.to_numeric(df['qtd'], errors='coerce').fillna(0)
    df['kit_num'] = pd.to_numeric(df['kit_num'], errors='coerce')
    return df

@st.cache_data(ttl=600)
def load_baixas_reais():
    """Baixas reais de execucao_itens agrupadas por (fase, uf, item_nome).
    Usa execucoes (fase+inep) + circuitos_ri (inep→uf) para o join."""
    sb = get_sb()
    FASE_ALIAS_C = {'4.2 Adicional': '4.2 ADICIONAL', '4.2 adicional': '4.2 ADICIONAL'}

    # execucoes → {id: (fase, inep)}
    exec_rows, offset = [], 0
    while True:
        r = sb.table("execucoes").select("id,fase,codigo_inep").range(offset, offset+999).execute()
        exec_rows.extend(r.data or []); offset += 1000
        if len(r.data or []) < 1000: break
    exec_map = {e["id"]: (
        FASE_ALIAS_C.get(str(e.get("fase") or "").strip(), str(e.get("fase") or "").strip()),
        str(e.get("codigo_inep") or "").strip()
    ) for e in exec_rows}

    # circuitos_ri → {inep: uf}
    circ_rows, offset = [], 0
    while True:
        r = sb.table("circuitos_ri").select("codigo_inep,uf").range(offset, offset+999).execute()
        circ_rows.extend(r.data or []); offset += 1000
        if len(r.data or []) < 1000: break
    inep_uf = {c.get("codigo_inep","").strip(): str(c.get("uf") or "").strip().upper() for c in circ_rows}

    # itens → {id: nome normalizado}
    itens_r = sb.table("itens").select("id,nome").execute()
    id_to_nome = {i["id"]: _norm_item_nome(i["nome"]) for i in (itens_r.data or [])}

    # execucao_itens
    ei_rows, offset = [], 0
    while True:
        r = sb.table("execucao_itens").select("execucao_id,item_id,qtd").range(offset, offset+999).execute()
        ei_rows.extend(r.data or []); offset += 1000
        if len(r.data or []) < 1000: break

    result: dict = {}
    for ei in ei_rows:
        info = exec_map.get(ei.get("execucao_id"))
        if not info: continue
        fase, inep = info
        uf   = inep_uf.get(inep, "")
        nome = id_to_nome.get(ei.get("item_id"), "OUTRO")
        qtd  = float(ei.get("qtd") or 0)
        key  = (fase, uf, nome)
        result[key] = result.get(key, 0.0) + qtd
    return result

@st.cache_data(ttl=3600)
def load_exec():
    df = _load_all('exec_inep_parceiro')
    if df.empty: return df
    df['fase'] = df['lote'].apply(_norm_fase)
    for c in ['kit_plan','aps_plan']:
        df[c] = pd.to_numeric(df[c], errors='coerce').fillna(0)
    return df

def _item_to_funcao(nome):
    """Normaliza nome do item (vw_saldo) para funcao da topologia."""
    n = str(nome).upper().strip()
    # Fixos estruturais
    if 'NOBREAK' in n:                          return 'NOBREAK'
    if 'RACK OUT' in n:                         return 'RACK OUTDOOR'
    if 'RACK' in n:                             return 'RACK'
    if 'BANDEJA' in n:                          return 'BANDEJA'
    if 'ORGANIZ' in n:                          return 'ORGANIZADOR'
    if 'CABO' in n:                             return 'CABO'
    if 'VENTIL' in n or 'PORCA' in n:           return 'VENTILADORES'
    if 'CONTROLADORA' in n:                     return 'CONTROLADORA'
    if 'SIMET' in n:                            return 'SIMET'
    # Switches (antes de AP/ROTEADOR para evitar falsos positivos)
    if 'SWITCH' in n:                           return 'SWITCH'
    if re.search(r'\bSG\d{4}', n):              return 'SWITCH'   # SG3428MP, SG2016P
    if re.search(r'\bES\d{3}', n):              return 'SWITCH'   # ES210GMP
    if re.search(r'S2[23]\d{2}', n):            return 'SWITCH'   # S2328G-PA, S220-24T4X
    if re.search(r'\bS210\b', n):               return 'SWITCH'   # HUAWEI S210
    if re.search(r'DM\d{4}C', n):              return 'SWITCH'   # DATACOM DM1205C
    # Injetores PoE
    if 'INJETOR' in n:                          return 'INJETOR'
    if re.search(r'POE\d', n):                  return 'INJETOR'  # POE160S
    if 'INTELBRAS POE' == n:                    return 'INJETOR'
    # Roteadores — ROUTER (inglês), ER series TP-Link, AR series Huawei, R3xxx Intelbras
    if 'ROUTER' in n or 'ROTEADOR' in n:        return 'ROTEADOR'
    if re.search(r'\bER\d{4}', n):              return 'ROTEADOR' # ER7206, ER7212PC, ER8411
    if re.search(r'\bR3\d{3}', n):             return 'ROTEADOR' # R3006G-P, R3010G-P, R3006MG, R3005
    if re.search(r'3\.005|3005', n):            return 'ROTEADOR' # INTELBRAS 3.005
    if 'AR280' in n or 'GATEWAY' in n:          return 'ROTEADOR'
    if re.search(r'GT\d{3}', n):               return 'ROTEADOR' # DM-AP GT110 (router Datacom)
    # APs — EAP (TP-Link), RW (Intelbras), modelos específicos, DM-AP
    if re.search(r'\bEAP\d', n):                return 'AP'       # EAP610, EAP613, EAP650
    if 'DM-AP' in n or 'DM AP' in n:           return 'AP'
    if re.search(r'RW\d{4}', n):               return 'AP'       # RW6181, RW6302
    if 'AP361' in n or '3620' in n:             return 'AP'
    if 'AP' in n or 'ACCESS' in n:              return 'AP'
    return n

@st.cache_data(ttl=600)
def load_saldo():
    """Retorna saldo agregado por parceiro × funcao."""
    df = _load_all('vw_saldo')
    if df.empty:
        return df
    df['saldo_atual'] = pd.to_numeric(df.get('saldo_atual', 0), errors='coerce').fillna(0)
    if 'item' not in df.columns:
        return df
    df['funcao'] = df['item'].apply(_item_to_funcao)
    group_cols = ['parceiro','funcao'] + (['fase'] if 'fase' in df.columns else [])
    return df.groupby(group_cols, as_index=False)['saldo_atual'].sum()

# Mapeia funcao da topologia para funcao canônica (consolida similares no planejamento)
FUNCAO_CANONICAL = {
    'RACK 5U': 'RACK',
    'RACK 8U': 'RACK',
}

FUNCOES_VARIAVEIS = {'AP', 'AP OUTDOOR', 'INJETOR', 'CABO'}

@st.cache_data(ttl=600)
def load_compras_ri():
    """Compras recebidas por (fase, uf, item_nome): {qtd, valor, vu_medio}.
    Também retorna fc_mix: {(fase, uf, funcao): {item_nome: qtd}} para distribuição."""
    sb = get_sb()
    itens_r = sb.table('itens').select('id,nome').execute()
    id_to_nome   = {i['id']: _norm_item_nome(i['nome']) for i in (itens_r.data or [])}
    id_to_funcao = {i['id']: FUNCAO_CANONICAL.get(_item_to_funcao(i['nome']), _item_to_funcao(i['nome']))
                    for i in (itens_r.data or [])}

    rows, offset = [], 0
    while True:
        r = sb.table('compras').select('fase,uf,item_id,qtd_recebida,valor_unitario').range(offset, offset+999).execute()
        rows.extend(r.data); offset += 1000
        if len(r.data) < 1000: break

    FASE_ALIAS_C = {'4.2 Adicional': '4.2 ADICIONAL', '4.2 adicional': '4.2 ADICIONAL'}
    agg: dict = {}
    fc_mix: dict = {}  # (fase, uf, funcao) → {item_nome: qtd}

    for rec in rows:
        fase = FASE_ALIAS_C.get(str(rec.get('fase') or '').strip(), str(rec.get('fase') or '').strip())
        uf   = str(rec.get('uf') or '').strip().upper()
        iid  = rec.get('item_id')
        nome = id_to_nome.get(iid, 'OUTRO')
        fc   = id_to_funcao.get(iid, 'OUTRO')
        qtd  = float(rec.get('qtd_recebida') or 0)
        vu   = float(rec.get('valor_unitario') or 0)
        if qtd <= 0: continue

        key = (fase, uf, nome)
        if key not in agg:
            agg[key] = {'qtd': 0.0, 'valor': 0.0, '_vu_sum': 0.0, '_vu_n': 0}
        agg[key]['qtd']   += qtd
        agg[key]['valor'] += qtd * vu
        if vu > 0:
            agg[key]['_vu_sum'] += vu
            agg[key]['_vu_n']   += 1

        fc_key = (fase, uf, fc)
        if fc_key not in fc_mix:
            fc_mix[fc_key] = {}
        fc_mix[fc_key][nome] = fc_mix[fc_key].get(nome, 0.0) + qtd

    for key, d in agg.items():
        d['vu_medio'] = d['_vu_sum'] / d['_vu_n'] if d['_vu_n'] > 0 else 0.0
    return agg, fc_mix


def _topo_to_items(funcao_dict, fase, uf, fc_mix):
    """Distribui quantidades de {funcao: qty} → {item_nome: qty} usando proporções de compras."""
    result = {}
    for fc, qtd in funcao_dict.items():
        fc_canon = FUNCAO_CANONICAL.get(fc, fc)
        proportions = fc_mix.get((fase, uf, fc_canon), {})
        if not proportions:
            # Fallback: qualquer UF para o mesmo fase+funcao
            for (fn, _, fcc), props in fc_mix.items():
                if fn == fase and fcc == fc_canon:
                    proportions = props
                    break
        if not proportions:
            result[fc_canon] = result.get(fc_canon, 0.0) + qtd
            continue
        total = sum(proportions.values())
        if total <= 0:
            result[fc_canon] = result.get(fc_canon, 0.0) + qtd
            continue
        for item_nome, item_qtd in proportions.items():
            result[item_nome] = result.get(item_nome, 0.0) + qtd * (item_qtd / total)
    return result

def _topo_escola(row, df_topo, fase_norm):
    """Retorna {funcao: qtd} para uma escola, usando kit e APs adicionais.
    Usa kit_impl se preenchido, caso contrário kit_plan como fallback."""
    # Prioriza kit real instalado; fallback para planejado
    kit_impl = int(float(row.get('kit_impl') or 0))
    kit_plan = int(float(row.get('kit_plan') or 0))
    kit_n    = kit_impl if kit_impl > 0 else kit_plan
    aps_impl = int(float(row.get('aps_impl') or 0))
    aps_plan = int(float(row.get('aps_plan') or 0))
    aps      = aps_impl if kit_impl > 0 else aps_plan  # usa impl se kit real
    cabo_real = float(row.get('_cabo_real') or 0)       # metros reais da planilha
    uf    = str(row.get('uf') or '').strip().upper()
    fab   = str(row.get('fabricante') or '').strip().upper()
    if kit_n == 0: return {}

    mask = (df_topo['fase_norm'] == fase_norm) & (df_topo['kit_num'] == kit_n)
    sub  = df_topo[mask & df_topo['uf'].str.upper().str.strip().eq(uf)] if uf else pd.DataFrame()
    if sub.empty: sub = df_topo[mask & df_topo['fabricante'].str.upper().eq(fab)] if fab else pd.DataFrame()
    if sub.empty:
        sub = df_topo[mask]
        if not sub.empty:
            sub = sub[sub['uf'] == sub['uf'].iloc[0]]
    if sub.empty: return {}

    result: dict[str, float] = {}
    for _, tr in sub.iterrows():
        fc  = FUNCAO_CANONICAL.get(str(tr['funcao']).strip().upper(), str(tr['funcao']).strip().upper())
        qtd = float(tr['qtd'])
        if fc == 'AP'       and aps > 0: qtd += aps
        elif fc == 'INJETOR' and aps > 0: qtd += aps
        elif fc == 'CABO':
            # Cabo: usa metros reais da planilha se disponível, senão estimativa
            if cabo_real > 0:
                qtd = cabo_real
            elif aps > 0:
                qtd += aps * 30
        result[fc] = result.get(fc, 0.0) + qtd
    return result

def calc_visao_fase_uf(df_circ, df_topo, compras_ri, fc_mix, baixas_reais=None):
    """Visão consolidada fase×uf×item_nome com qtd e valor.
    baixas_reais: dict {(fase,uf,item_nome):qtd} de execucao_itens reais.
    Se fornecido, usa dados reais para escolas instaladas em vez de estimativa."""
    rows_prev  = {}   # (fase, uf, item_nome) → qtd prevista total
    rows_baixa = baixas_reais or {}  # usa baixas reais se disponível
    rows_exec  = {}   # (fase, uf, item_nome) → qtd a executar

    for _, row in df_circ.iterrows():
        fase = str(row.get('fase') or '')
        uf   = str(row.get('uf') or '').strip().upper()
        st   = str(row.get('status') or '')
        if st in STATUS_SUSPENSO: continue

        instalado = st in STATUS_INSTALADO
        a_exec    = st in STATUS_A_EXECUTAR

        topo_kit = dict(row) if instalado else {**dict(row), 'kit_impl': None, 'aps_impl': 0}
        topo_fc  = _topo_escola(topo_kit, df_topo, fase)
        topo     = _topo_to_items(topo_fc, fase, uf, fc_mix)
        for item_nome, qtd in topo.items():
            rows_prev[(fase, uf, item_nome)] = rows_prev.get((fase, uf, item_nome), 0.0) + qtd

        # Se não tiver baixas reais, estima via topologia (comportamento legado)
        if instalado and not baixas_reais:
            cabo_real = float(row.get('cabo_metros') or 0)
            topo_b_fc = _topo_escola({
                'kit_impl': row.get('kit_impl'), 'aps_impl': row.get('aps_impl'),
                'kit_plan': row.get('kit_plan'), 'aps_plan': row.get('aps_plan'),
                'uf': uf, 'fabricante': row.get('fabricante'),
                '_cabo_real': cabo_real,
            }, df_topo, fase)
            topo_b = _topo_to_items(topo_b_fc, fase, uf, fc_mix)
            for item_nome, qtd in topo_b.items():
                rows_baixa[(fase, uf, item_nome)] = rows_baixa.get((fase, uf, item_nome), 0.0) + qtd

        if a_exec:
            topo_e_fc = _topo_escola({'kit_impl': None, 'aps_impl': 0,
                                      'kit_plan': row.get('kit_plan'), 'aps_plan': row.get('aps_plan'),
                                      'uf': uf, 'fabricante': row.get('fabricante')}, df_topo, fase)
            topo_e = _topo_to_items(topo_e_fc, fase, uf, fc_mix)
            for item_nome, qtd in topo_e.items():
                rows_exec[(fase, uf, item_nome)] = rows_exec.get((fase, uf, item_nome), 0.0) + qtd

    all_keys = set(rows_prev) | set(rows_baixa) | set(rows_exec) | set(compras_ri)
    records  = []
    for (fase, uf, item_nome) in sorted(all_keys):
        c   = compras_ri.get((fase, uf, item_nome), {})
        adq = c.get('qtd', 0.0)
        val_adq = c.get('valor', 0.0)
        vu  = c.get('vu_medio', 0.0)

        baixa    = rows_baixa.get((fase, uf, item_nome), 0.0)
        a_exec   = rows_exec.get((fase, uf, item_nome), 0.0)
        prevista = rows_prev.get((fase, uf, item_nome), 0.0)

        saldo_qtd = adq - baixa
        saldo_val = saldo_qtd * vu if vu > 0 else 0.0
        val_baixa = baixa * vu if vu > 0 else 0.0
        val_exec  = a_exec * vu if vu > 0 else 0.0
        final_qtd = saldo_qtd - a_exec
        final_val = final_qtd * vu if vu > 0 else 0.0

        if adq == 0 and prevista == 0: continue

        if final_qtd < 0:                             farol = '🔴 Falta'
        elif a_exec > 0 and final_qtd > a_exec * 0.30: farol = '🟡 Sobra'
        else:                                         farol = '🟢 Adequado'

        records.append({
            'fase': fase, 'uf': uf, 'item_nome': item_nome,
            'qtd_prevista': round(prevista, 0),
            'qtd_adquirida': round(adq, 0),
            'valor_adquirido': round(val_adq, 2),
            'qtd_baixada': round(baixa, 0),
            'valor_baixado': round(val_baixa, 2),
            'saldo_qtd': round(saldo_qtd, 0),
            'saldo_valor': round(saldo_val, 2),
            'qtd_a_executar': round(a_exec, 0),
            'valor_a_executar': round(val_exec, 2),
            'qtd_final': round(final_qtd, 0),
            'valor_final': round(final_val, 2),
            'vu_medio': round(vu, 4),
            'farol': farol,
        })

    df_result = pd.DataFrame(records)

    # Transferir déficit de 4.2 ADICIONAL para 5.0 (quando saldo negativo)
    if not df_result.empty and '4.2 ADICIONAL' in df_result['fase'].values:
        negativos = df_result[(df_result['fase'] == '4.2 ADICIONAL') & (df_result['saldo_qtd'] < 0)].copy()
        for _, nr in negativos.iterrows():
            deficit = abs(nr['saldo_qtd'])
            m50 = (df_result['fase'] == '5.0') & (df_result['uf'] == nr['uf']) & (df_result['item_nome'] == nr['item_nome'])
            m_ad = (df_result['fase'] == '4.2 ADICIONAL') & (df_result['uf'] == nr['uf']) & (df_result['item_nome'] == nr['item_nome'])
            if m50.any():
                df_result.loc[m50, 'qtd_baixada'] = df_result.loc[m50, 'qtd_baixada'] + deficit
                df_result.loc[m50, 'saldo_qtd']   = df_result.loc[m50, 'saldo_qtd']   - deficit
            df_result.loc[m_ad, 'qtd_baixada'] = df_result.loc[m_ad, 'qtd_baixada'] - deficit
            df_result.loc[m_ad, 'saldo_qtd']   = 0.0

    return df_result

# ─────────────────────────────────────────────────────────────────────────────
# CÁLCULOS
# ─────────────────────────────────────────────────────────────────────────────
def calc_desvio(df_circ):
    """σ e bias de desvio entre APs planejados vs. implementados por fase."""
    inst = df_circ[df_circ['status'].isin(STATUS_INSTALADO)].copy()
    inst = inst[(inst['kit_plan'] > 0) & (inst['kit_impl'] > 0)]
    inst['total_plan'] = inst['kit_plan'] + inst['aps_plan']
    inst['total_impl'] = inst['kit_impl'] + inst['aps_impl']
    inst = inst[inst['total_plan'] > 0]
    inst['desvio_pct'] = (inst['total_impl'] - inst['total_plan']) / inst['total_plan']

    result = {}
    for fase, grp in inst.groupby('fase'):
        result[fase] = {
            'bias':  float(grp['desvio_pct'].mean()),
            'sigma': float(grp['desvio_pct'].std()) if len(grp) > 1 else 0.0,
            'n':     len(grp),
        }
    return result

def calc_previsao(df_circ, df_exec, df_topo, desvio):
    """Consumo previsto por parceiro × item para escolas a executar (Atribuído/Agendado/Implantação em andamento)."""
    a_inst = df_circ[df_circ['status'].isin(STATUS_A_EXECUTAR)].copy()

    # Preenche parceiro/kit ausentes com dados da Execução
    faltam = a_inst['parceiro'].isna() | a_inst['parceiro'].str.strip().isin(['','nan'])
    if faltam.any() and not df_exec.empty:
        idx = df_exec.set_index('inep')
        for col in ['parceiro','kit_plan','aps_plan','fabricante']:
            if col in idx.columns:
                mapped = a_inst['inep'].map(idx[col])
                a_inst[col] = a_inst[col].where(~faltam, other=mapped)

    a_inst = a_inst[a_inst['kit_plan'] > 0].dropna(subset=['parceiro'])
    a_inst = a_inst[a_inst['parceiro'].str.strip() != '']

    if a_inst.empty or df_topo.empty:
        return pd.DataFrame()

    records = []
    for _, row in a_inst.iterrows():
        fase  = row['fase']
        fab   = str(row.get('fabricante') or '').strip().upper()
        kit_n = int(row['kit_plan'])
        ad    = int(row['aps_plan'])
        parc  = row['parceiro']
        uf    = str(row.get('uf') or '').strip().upper()

        # Busca topologia: fase_norm × kit_num × UF × fabricante
        mask_base = (df_topo['fase_norm'] == fase) & (df_topo['kit_num'] == kit_n)
        # 1ª tentativa: fase + kit + UF + fabricante
        sub = pd.DataFrame()
        if uf and fab:
            sub = df_topo[mask_base
                          & df_topo['uf'].str.upper().str.strip().eq(uf)
                          & df_topo['fabricante'].str.upper().eq(fab)]
        # 2ª: fase + kit + UF
        if sub.empty and uf:
            sub = df_topo[mask_base & df_topo['uf'].str.upper().str.strip().eq(uf)]
        # 3ª: fase + kit + fabricante
        if sub.empty and fab:
            sub = df_topo[mask_base & df_topo['fabricante'].str.upper().eq(fab)]
        # fallback: apenas fase + kit (pega primeira UF disponível para evitar duplicar)
        if sub.empty:
            sub = df_topo[mask_base]
            if not sub.empty:
                primeira_uf = sub['uf'].iloc[0]
                sub = sub[sub['uf'] == primeira_uf]
        if sub.empty:
            continue

        for _, tr in sub.iterrows():
            if tr['qtd'] == 0: continue
            qtd = float(tr['qtd'])
            fc  = str(tr['funcao']).strip().upper()
            fc  = FUNCAO_CANONICAL.get(fc, fc)  # consolida similares
            if fc == 'AP'        and ad > 0: qtd += ad
            elif fc == 'INJETOR' and ad > 0: qtd += ad
            elif fc == 'CABO'    and ad > 0: qtd += ad * 30
            records.append({'parceiro': parc, 'fase': fase,
                            'funcao': fc, 'qtd_base': qtd})

    if not records:
        return pd.DataFrame()

    df_p = pd.DataFrame(records)
    df_p['bias']  = df_p['fase'].map(lambda f: desvio.get(f,{}).get('bias',  0.0))
    df_p['sigma'] = df_p['fase'].map(lambda f: desvio.get(f,{}).get('sigma', 0.0))
    # Fator estatístico: apenas itens que variam com APs
    df_p['fator'] = df_p.apply(
        lambda r: max(1.0, 1 + r['bias'] + 0.5*r['sigma'])
        if r['funcao'] in FUNCOES_VARIAVEIS else 1.0, axis=1)
    df_p['qtd_prevista'] = (df_p['qtd_base'] * df_p['fator']).round(0)

    return df_p.groupby(['parceiro','fase','funcao'], as_index=False).agg(
        qtd_prevista=('qtd_prevista','sum'),
        fator=('fator','mean'),
        bias=('bias','mean'),
        sigma=('sigma','mean'),
    )

# ─────────────────────────────────────────────────────────────────────────────
# INTERFACE
# ─────────────────────────────────────────────────────────────────────────────
sidebar_logo()
page_header("📦 Previsão de Estoque", "Saldo atual × consumo previsto por parceiro e fase")

with st.sidebar:
    st.markdown("---")
    if st.button("🔄 Atualizar dados", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

with st.spinner("Carregando dados do Supabase..."):
    try:
        df_circ = load_circuitos()
        df_exec = load_exec()
        df_topo = load_topologia()
        df_saldo = load_saldo()
    except Exception as e:
        st.error(f"Erro ao carregar: {e}")
        st.stop()

if df_circ.empty:
    st.warning("Tabela `circuitos_ri` vazia. Execute o ETL `construir_modelo_financeiro.py` para popular.")
    st.stop()

desvio = calc_desvio(df_circ)
df_prev = calc_previsao(df_circ, df_exec, df_topo, desvio)

# ── Carrega compras e calcula visão fase×uf ───────────────────────────────────
with st.spinner("Calculando visão por fase e estado..."):
    try:
        compras_ri, fc_mix = load_compras_ri()
        baixas_reais = load_baixas_reais()
        df_visao = calc_visao_fase_uf(df_circ, df_topo, compras_ri, fc_mix, baixas_reais=baixas_reais)
    except Exception as e:
        df_visao = pd.DataFrame()
        st.warning(f"Visão fase×UF não disponível: {e}")

# ── Filtros ───────────────────────────────────────────────────────────────────
with st.sidebar:
    fases_disp = sorted(df_circ['fase'].dropna().unique())
    parc_disp  = sorted(df_circ['parceiro'].dropna().unique())
    sel_fases  = st.multiselect("Fase", fases_disp, default=fases_disp, key='flt_fase')
    sel_parc   = st.multiselect("Parceiro", parc_disp, default=[], key='flt_parc')
    st.markdown("---")
    sel_status_farol = st.multiselect("Status farol",
        ['🔴 Falta','🟢 Adequado','🟡 Sobra'],
        default=['🔴 Falta','🟢 Adequado','🟡 Sobra'])

df_f = df_circ[df_circ['fase'].isin(sel_fases)] if sel_fases else df_circ
if sel_parc:
    df_f = df_f[df_f['parceiro'].isin(sel_parc)]

# ─────────────────────────────────────────────────────────────────────────────
# BLOCO 0 — VISÃO CONSOLIDADA FASE × ESTADO (ITEM/FUNCAO)
# ─────────────────────────────────────────────────────────────────────────────
st.markdown("## 📊 Estoque por Fase, Estado e Função")
st.caption("Quantidade e valor previsto × adquirido × baixado × saldo × a executar por fase, UF e função de item.")

if not df_visao.empty:
    fases_v  = sorted(df_visao['fase'].dropna().unique())
    ufs_v    = sorted(df_visao['uf'].dropna().unique())
    items_v  = sorted(df_visao['item_nome'].dropna().unique())

    cv1, cv2, cv3 = st.columns(3)
    with cv1:
        sel_fase_v = st.multiselect("Fase", fases_v, default=fases_v, key='v_fase')
    with cv2:
        sel_uf_v   = st.multiselect("UF / Estado", ufs_v, default=[], key='v_uf')
    with cv3:
        sel_item_v = st.multiselect("Part Number / Item", items_v, default=[], key='v_item')

    dv = df_visao.copy()
    if sel_fase_v:  dv = dv[dv['fase'].isin(sel_fase_v)]
    if sel_uf_v:    dv = dv[dv['uf'].isin(sel_uf_v)]
    if sel_item_v:  dv = dv[dv['item_nome'].isin(sel_item_v)]

    # ── Saldo por Fase × Part Number (Pedido 2) ──────────────────────────────
    with st.expander("📦 Saldo por Fase e Part Number", expanded=True):
        num_cols_item = ['qtd_adquirida','valor_adquirido','qtd_baixada','valor_baixado',
                         'qtd_a_executar','valor_a_executar']
        agg_item = dv.groupby(['fase','item_nome'])[num_cols_item].sum().reset_index()
        agg_item['saldo_qtd']   = agg_item['qtd_adquirida'] - agg_item['qtd_baixada']
        agg_item['saldo_valor'] = agg_item['valor_adquirido'] - agg_item['valor_baixado']
        agg_item['farol'] = agg_item.apply(
            lambda r: '🔴 Falta' if r['saldo_qtd'] < 0
            else ('🔴 Falta' if r['saldo_qtd'] < r['qtd_a_executar']
                  else ('🟡 Risco' if r['saldo_qtd'] < r['qtd_a_executar'] * 1.1
                        else '🟢 OK')), axis=1)
        fmt_item = {
            'qtd_adquirida': _br, 'qtd_baixada': _br, 'qtd_a_executar': _br, 'saldo_qtd': _br,
            'valor_adquirido': _brl, 'valor_baixado': _brl,
            'valor_a_executar': _brl, 'saldo_valor': _brl,
        }
        def _fs(val):
            if val == '🔴 Falta': return 'background-color:#ffe0e0'
            if val == '🟡 Risco': return 'background-color:#fff8cc'
            return 'background-color:#e0ffe0'
        tbl_item = agg_item[['fase','item_nome','qtd_adquirida','qtd_baixada','saldo_qtd','qtd_a_executar',
                       'valor_adquirido','valor_baixado','saldo_valor','valor_a_executar','farol']].rename(columns={
                'fase':'Fase','item_nome':'Part Number / Item','qtd_adquirida':'Qtd Adquirida',
                'qtd_baixada':'Qtd Consumida','saldo_qtd':'Saldo Qtd','qtd_a_executar':'A Consumir Qtd',
                'valor_adquirido':'Valor Adquirido','valor_baixado':'Valor Consumido',
                'saldo_valor':'Saldo Valor','valor_a_executar':'A Consumir Valor','farol':'Farol'
            })
        st.dataframe(
            tbl_item.style.format(fmt_item).map(_fs, subset=['Farol']),
            use_container_width=True, hide_index=True, height=500
        )
        st.download_button("⬇️ Exportar saldo por item (.xlsx)",
            data=_to_xlsx(tbl_item),
            file_name="saldo_fase_item.xlsx",
            mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            key='dl_item')

    # Visão resumida por Fase (soma)
    with st.expander("🔎 Resumo por Fase (consolidado)", expanded=False):
        num_cols = ['qtd_prevista','qtd_adquirida','valor_adquirido','qtd_baixada','valor_baixado',
                    'saldo_qtd','saldo_valor','qtd_a_executar','valor_a_executar','qtd_final','valor_final']
        agg_fase = dv.groupby('fase')[num_cols].sum().reset_index()
        agg_fase['farol'] = agg_fase.apply(
            lambda r: '🔴 Falta' if r['qtd_final'] < 0
            else ('🟡 Sobra' if r['qtd_a_executar'] > 0 and r['qtd_final'] > r['qtd_a_executar'] * 0.30
                  else '🟢 Adequado'), axis=1)
        fmt_r = {c: _brl for c in num_cols if 'valor' in c}
        fmt_r.update({c: _br for c in num_cols if 'valor' not in c})
        st.dataframe(
            agg_fase.rename(columns={
                'fase':'Fase','qtd_prevista':'Qtd Prevista','qtd_adquirida':'Qtd Adquirida',
                'valor_adquirido':'Valor Adquirido','qtd_baixada':'Qtd Baixada',
                'valor_baixado':'Valor Baixado','saldo_qtd':'Saldo Qtd','saldo_valor':'Saldo Valor',
                'qtd_a_executar':'A Executar Qtd','valor_a_executar':'A Executar Valor',
                'qtd_final':'Qtd Final','valor_final':'Valor Final','farol':'Farol'
            }).style.format(fmt_r),
            use_container_width=True, hide_index=True
        )

    # Tabela detalhada fase × UF × item_nome
    with st.expander("📋 Detalhe por Fase × UF × Part Number", expanded=False):
        show_dv = dv.rename(columns={
            'fase':'Fase','uf':'UF','item_nome':'Part Number / Item',
            'qtd_prevista':'Qtd Prevista','qtd_adquirida':'Qtd Adquirida',
            'valor_adquirido':'Valor Adquirido','qtd_baixada':'Qtd Baixada',
            'valor_baixado':'Valor Baixado','saldo_qtd':'Saldo Qtd','saldo_valor':'Saldo Valor',
            'qtd_a_executar':'A Exec Qtd','valor_a_executar':'A Exec Valor',
            'qtd_final':'Qtd Final','valor_final':'Valor Final','farol':'Farol',
            'vu_medio':'VU Médio'
        })
        num_dv = {c: _brl for c in ['Valor Adquirido','Valor Baixado','Saldo Valor',
                                              'A Exec Valor','Valor Final']}
        num_dv['VU Médio'] = _brl
        num_dv.update({c: _br for c in ['Qtd Prevista','Qtd Adquirida','Qtd Baixada',
                                                'Saldo Qtd','A Exec Qtd','Qtd Final']})

        def _farol_style(val):
            if val == '🔴 Falta':    return 'background-color:#ffe0e0'
            if val == '🟡 Sobra':    return 'background-color:#fffacc'
            if val == '🟢 Adequado': return 'background-color:#e0ffe0'
            return ''

        st.dataframe(
            show_dv.style.format(num_dv).map(_farol_style, subset=['Farol']),
            use_container_width=True, hide_index=True, height=500
        )
        st.download_button("⬇️ Exportar (.xlsx)",
            data=_to_xlsx(show_dv),
            file_name="visao_fase_uf.xlsx",
            mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
else:
    st.info("Dados de visão fase×UF não disponíveis.")

st.markdown("---")

# ─────────────────────────────────────────────────────────────────────────────
# BLOCO 1 — CONSOLIDADO POR FASE
# ─────────────────────────────────────────────────────────────────────────────
st.markdown("## 🌐 Visão Consolidada por Fase")

cons = []
for fase, grp in df_f.groupby('fase'):
    tot  = len(grp)
    inst = int(grp['status'].isin(STATUS_INSTALADO).sum())
    ains = int(grp['status'].isin(STATUS_A_EXECUTAR).sum())
    susp = int(grp['status'].isin(STATUS_SUSPENSO).sum())
    out  = tot - inst - ains - susp
    cons.append({'Fase': fase, 'Contratadas': tot, 'Instaladas': inst,
                 'A Executar': ains, 'Suspensas': susp, 'Outros': out,
                 '% Executado': round(inst/tot*100,1) if tot else 0})
df_cons = pd.DataFrame(cons).sort_values('Fase')

k1,k2,k3,k4 = st.columns(4)
k1.metric("Total Escolas",  f"{df_cons['Contratadas'].sum():,.0f}".replace(',','.'))
k2.metric("✅ Instaladas",  f"{df_cons['Instaladas'].sum():,.0f}".replace(',','.'),
          f"{df_cons['Instaladas'].sum()/max(df_cons['Contratadas'].sum(),1)*100:.1f}%")
k3.metric("🔧 A Executar",  f"{df_cons['A Executar'].sum():,.0f}".replace(',','.'))
k4.metric("⏸ Suspensas",   f"{df_cons['Suspensas'].sum():,.0f}".replace(',','.'))

st.dataframe(
    df_cons.style
    .format({'% Executado':'{:.1f}%','Contratadas':'{:,.0f}','Instaladas':'{:,.0f}',
             'A Executar':'{:,.0f}','Suspensas':'{:,.0f}','Outros':'{:,.0f}'})
    .background_gradient(subset=['% Executado'], cmap='RdYlGn', vmin=0, vmax=100),
    use_container_width=True, hide_index=True
)

fig_bar = go.Figure()
for col, cor in [('Instaladas','#2ca02c'),('A Executar','#1f77b4'),
                 ('Suspensas','#d62728'),('Outros','#aec7e8')]:
    fig_bar.add_trace(go.Bar(name=col, x=df_cons['Fase'], y=df_cons[col],
                             marker_color=cor, text=df_cons[col], textposition='auto'))
fig_bar.update_layout(barmode='stack', height=320,
                      title='Distribuição de Escolas por Fase',
                      xaxis_type='category',
                      legend=dict(orientation='h', y=-0.25),
                      margin=dict(t=40,b=0,l=0,r=0))
st.plotly_chart(fig_bar, use_container_width=True)

# ─────────────────────────────────────────────────────────────────────────────
# BLOCO 2 — PARÂMETROS ESTATÍSTICOS
# ─────────────────────────────────────────────────────────────────────────────
st.markdown("## 📊 Parâmetros Estatísticos de Desvio")
st.caption("Desvio entre APs planejados × implementados nas escolas já instaladas. "
           "Fator = (1 + bias + 0,5σ) aplicado sobre itens variáveis (AP, injetor, cabo) na previsão.")

dev_rows = []
for fase, d in sorted(desvio.items()):
    fator = max(1.0, 1 + d['bias'] + 0.5*d['sigma'])
    dev_rows.append({
        'Fase': fase,
        'N amostras': d['n'],
        'Desvio médio (bias)': f"{d['bias']*100:+.1f}%",
        'Desvio padrão (σ)':   f"{d['sigma']*100:.1f}%",
        'Fator aplicado':      f"{fator:.3f}×",
        '⚠️': '⚠️ Alto desvio' if abs(d['bias']) > 0.15 else '',
    })
if dev_rows:
    st.dataframe(pd.DataFrame(dev_rows), use_container_width=True, hide_index=True)
else:
    st.info("Sem dados de desvio — necessário KIT planejado e implementado preenchidos em `circuitos_ri`.")

# ─────────────────────────────────────────────────────────────────────────────
# BLOCO 3 — FAROL DE ESTOQUE
# ─────────────────────────────────────────────────────────────────────────────
st.markdown("## 🚦 Farol de Estoque por Parceiro × Item")

if df_prev.empty:
    st.warning("Previsão vazia. Verifique se `circuitos_ri` e `topologia_kit` estão populadas.")
else:
    df_pf = df_prev.copy()
    if sel_fases: df_pf = df_pf[df_pf['fase'].isin(sel_fases)]
    if sel_parc:  df_pf = df_pf[df_pf['parceiro'].isin(sel_parc)]

    # Saldo por parceiro × funcao (vw_saldo.item mapeado para funcao)
    if not df_saldo.empty and 'funcao' in df_saldo.columns:
        # Se vw_saldo tiver coluna 'fase', filtra por ela também
        if 'fase' in df_saldo.columns:
            sal_agg = df_saldo.groupby(['parceiro','fase','funcao'], as_index=False)['saldo_atual'].sum()
            merge_keys = ['parceiro','fase','funcao']
        else:
            sal_agg = df_saldo[['parceiro','funcao','saldo_atual']]
            merge_keys = ['parceiro','funcao']
    else:
        sal_agg = pd.DataFrame(columns=['parceiro','funcao','saldo_atual'])
        merge_keys = ['parceiro','funcao']

    prev_agg = df_pf.groupby(['parceiro','fase','funcao'], as_index=False).agg(
        qtd_prevista=('qtd_prevista','sum'),
        fator=('fator','first'),
        bias=('bias','first'),
        sigma=('sigma','first'),
    )

    farol = prev_agg.merge(sal_agg, on=merge_keys, how='left')
    farol['saldo_atual']  = farol['saldo_atual'].fillna(0)
    farol['saldo_liquido'] = farol['saldo_atual'] - farol['qtd_prevista']

    def _status(r):
        l, p = r['saldo_liquido'], r['qtd_prevista']
        if l < 0:                        return '🔴 Falta'
        if p > 0 and l > p * 0.30:      return '🟡 Sobra'
        return '🟢 Adequado'

    farol['Status'] = farol.apply(_status, axis=1)

    n_f = int((farol['Status']=='🔴 Falta').sum())
    n_a = int((farol['Status']=='🟢 Adequado').sum())
    n_s = int((farol['Status']=='🟡 Sobra').sum())
    c1,c2,c3 = st.columns(3)
    c1.metric("🔴 Com falta", n_f)
    c2.metric("🟢 Adequado",  n_a)
    c3.metric("🟡 Com sobra", n_s)

    farol_show = farol[farol['Status'].isin(sel_status_farol)] if sel_status_farol else farol

    rename = {
        'parceiro':'Parceiro','fase':'Fase','funcao':'Tipo de Item',
        'saldo_atual':'Saldo Atual','qtd_prevista':'Prev. Consumo',
        'saldo_liquido':'Saldo Líquido','fator':'Fator σ','Status':'Status'
    }
    cols = [c for c in ['parceiro','fase','funcao','saldo_atual',
                        'qtd_prevista','saldo_liquido','fator','Status']
            if c in farol_show.columns]

    def _cs(v):
        if '🔴' in str(v): return 'background-color:#ffcccc;color:#900'
        if '🟡' in str(v): return 'background-color:#fff3cc;color:#760'
        if '🟢' in str(v): return 'background-color:#ccffcc;color:#060'
        return ''
    def _cl(v):
        try:
            return 'color:#cc0000;font-weight:bold' if float(v)<0 else 'color:#006600'
        except: return ''

    st.dataframe(
        farol_show[cols].rename(columns=rename).style
        .map(_cs, subset=['Status'])
        .map(_cl, subset=['Saldo Líquido'])
        .format({'Saldo Atual':'{:,.0f}','Prev. Consumo':'{:,.0f}',
                 'Saldo Líquido':'{:,.0f}','Fator σ':'{:.3f}×'}),
        use_container_width=True, hide_index=True, height=480,
    )

    _prev_df = farol_show[cols].rename(columns=rename)
    st.download_button("⬇️ Exportar (.xlsx)",
        data=_to_xlsx(_prev_df),
        file_name="previsao_estoque.xlsx",
        mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    # Top déficits
    faltas = farol[farol['Status']=='🔴 Falta'].copy()
    if not faltas.empty:
        st.markdown("### 🔴 Top déficits")
        faltas['deficit'] = (-faltas['saldo_liquido']).round(0)
        top = (faltas.groupby(['funcao','parceiro'],as_index=False)['deficit']
               .sum().sort_values('deficit',ascending=False).head(20))
        fig_f = px.bar(top, x='deficit', y='funcao', color='parceiro', orientation='h',
                       height=400, labels={'deficit':'Déficit (un)','funcao':'Tipo de Item'},
                       title='Top 20 — maior déficit de estoque',
                       color_discrete_sequence=px.colors.qualitative.Set2)
        fig_f.update_layout(margin=dict(t=40,b=0,l=0,r=0))
        st.plotly_chart(fig_f, use_container_width=True)

    # Resumo por parceiro
    st.markdown("### 📋 Resumo por Parceiro")
    rp = farol.groupby('parceiro').agg(
        total=('funcao','count'),
        falta=('Status', lambda x: (x=='🔴 Falta').sum()),
        ok=('Status',   lambda x: (x=='🟢 Adequado').sum()),
        sobra=('Status',lambda x: (x=='🟡 Sobra').sum()),
    ).reset_index()
    rp['% Crítico'] = (rp['falta']/rp['total'].replace(0,1)*100).round(1)
    rp = rp.sort_values('falta', ascending=False)
    st.dataframe(
        rp.rename(columns={'parceiro':'Parceiro','total':'Total',
                            'falta':'🔴 Falta','ok':'🟢 Adequado',
                            'sobra':'🟡 Sobra'})
        .style.format({'% Crítico':'{:.1f}%'})
        .background_gradient(subset=['% Crítico'], cmap='RdYlGn_r', vmin=0, vmax=100),
        use_container_width=True, hide_index=True)

# ─────────────────────────────────────────────────────────────────────────────
# BLOCO 4 — ESCOLAS A EXECUTAR
# ─────────────────────────────────────────────────────────────────────────────
st.markdown("## 🏫 Escolas a Executar por Parceiro")

df_ai = df_f[df_f['status'].isin(STATUS_A_EXECUTAR)].copy()
if sel_parc: df_ai = df_ai[df_ai['parceiro'].isin(sel_parc)]

if df_ai.empty:
    st.info("Nenhuma escola a executar com os filtros selecionados.")
else:
    pivot = (df_ai.groupby(['parceiro','fase','status'])
             .size().reset_index(name='N')
             .pivot_table(index=['parceiro','fase'], columns='status', values='N', fill_value=0)
             .reset_index())
    pivot.columns.name = None
    pivot['Total'] = pivot.drop(columns=['parceiro','fase'], errors='ignore').sum(axis=1)
    pivot = pivot.sort_values(['parceiro','Total'], ascending=[True,False])
    st.dataframe(pivot, use_container_width=True, hide_index=True)
    st.caption(f"Total: {len(df_ai):,} escolas a executar | {df_ai['parceiro'].nunique()} parceiros")
