import sys, pathlib, re
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go
from supabase import create_client
from utils.tema_iuh import aplicar_tema, sidebar_logo, page_header

st.set_page_config(page_title="Previsão de Estoque | IUH Digital", page_icon="📦", layout="wide")
aplicar_tema()

SUPABASE_URL = st.secrets["SUPABASE_URL"]
SUPABASE_KEY = st.secrets["SUPABASE_KEY"]

STATUS_INSTALADO  = {'Ativo', 'Instalado com Pend.', 'Instalado com Pendência'}
STATUS_A_EXECUTAR = {'Circuito com Contrato Fechado', 'Atribuído',
                     'Implantação em andamento', 'Agendado'}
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
    return df

@st.cache_data(ttl=3600)
def load_topologia():
    df = _load_all('topologia_kit')
    if df.empty: return df
    df['fase_norm'] = df['fase'].apply(_norm_fase)
    df['qtd'] = pd.to_numeric(df['qtd'], errors='coerce').fillna(0)
    df['kit_num'] = pd.to_numeric(df['kit_num'], errors='coerce')
    return df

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
    if 'RACK 5U' in n or 'RACK 8U' in n:       return 'RACK'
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

# Mapeia funcao da topologia para funcao canônica (consolida similares no planejamento)
FUNCAO_CANONICAL = {
    'RACK 5U': 'RACK',
    'RACK 8U': 'RACK',
}

FUNCOES_VARIAVEIS = {'AP', 'AP OUTDOOR', 'INJETOR', 'CABO'}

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

    st.download_button("⬇️ Exportar (.csv)",
        data=farol_show[cols].rename(columns=rename).to_csv(index=False).encode('utf-8'),
        file_name="previsao_estoque.csv", mime='text/csv')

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
