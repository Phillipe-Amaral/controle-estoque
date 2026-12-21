"""Dashboards Board EACE — acompanhamento executivo por fase."""
import sys, pathlib, re
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
import streamlit as st
from supabase import create_client
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from utils.tema_iuh import aplicar_tema, sidebar_logo, page_header

st.set_page_config(page_title="Dashboards Board | IUH Digital", page_icon="📊", layout="wide")
aplicar_tema()
from utils.auth import requer_login
requer_login("Dashboards")

SUPABASE_URL = st.secrets["SUPABASE_URL"]
SUPABASE_KEY = st.secrets["SUPABASE_KEY"]

# ── Paleta IUH ────────────────────────────────────────────────────────────────
TEAL    = "#0C6679"
ACCENT  = "#2EDBA0"
DARK    = "#0a4a5a"
SLATE   = "#64748b"
VERDE   = "#38A169"
ROJO    = "#E53E3E"
AZUL    = "#3182CE"

EXCEL_RE_PATH = r"C:\Users\Usuário\OneDrive - IUH DIGITAL LTDA\Corporativo - 6.01 Compras_e_Contratações\Rede Externa\FASE 4.2 e 5.0- PLANILHA GERAL DE COMPRAS.xlsx"

FASE_ORDER  = ["4.1", "4.2", "4.2 ADICIONAL", "5.0"]
FASE_LABELS = {"4.1": "Fase 4.1", "4.2": "Fase 4.2", "4.2 ADICIONAL": "Fase 4.2 Ad.", "5.0": "Fase 5.0"}
FASE_CORES  = {"4.1": TEAL, "4.2": ACCENT, "4.2 ADICIONAL": AZUL, "5.0": DARK}

# ESTOQUE calculado dinamicamente via compras (atualizado automaticamente)

# Scatter: média de AP's instalados × cabo consumido por AP (m)
SCATTER = {
    "Fase 4.1":           {"aps": 3.67, "cabo_por_ap": 35.1, "escolas": 1_417},
    "Fase 4.2":           {"aps": 3.81, "cabo_por_ap": 26.0, "escolas": 1_252},
    "Fase 4.2 Adicional": {"aps": 3.59, "cabo_por_ap": 29.1, "escolas":   169},
    "Fase 5.0":           {"aps": 6.36, "cabo_por_ap": 40.4, "escolas": 1_145},
}

# Transportes 2026 (TRANSPORTES 2026 — TABELA FINANCEIRA)
TRANSPORTES = {
    "FLEX CARGO LTDA ME":           65,
    "BRASPRESS TRANSPORTES":        13,
    "LOGGO SOLUÇÕES LOGÍSTICAS":    12,
    "EAGLE SOLUÇÕES LOGÍSTICAS":    10,
    "L4B LOGÍSTICA LTDA":            9,
    "FLEX CARGO LTDA":               8,
    "BRINGER DO BRASIL":             4,
    "A. R. T. TÁXI AÉREO":           1,
    "GUERINO SEISCENTO":             1,
    "RODOVIÁRIO CAMILO DOS SANTOS":  1,
    "UNIÃO TRANSPORTE DE ENCOM.":    1,
    "VITA AIR CARGO":                1,
}

# ── Supabase ──────────────────────────────────────────────────────────────────
@st.cache_resource
def get_client():
    return create_client(SUPABASE_URL, SUPABASE_KEY)

sb = get_client()

FASE_ALIAS = {"4.2 Adicional": "4.2 ADICIONAL", "4.2 adicional": "4.2 ADICIONAL", "4.2 MA": "4.2 MA"}
FASE_TO_LABEL = {"4.1": "Fase 4.1", "4.2": "Fase 4.2", "4.2 ADICIONAL": "Fase 4.2 Ad.", "5.0": "Fase 5.0"}

# Aliases de parceiros — consolida nomes alternativos do mesmo fornecedor
_PARCEIRO_ALIAS_MAP = {
    'ATTEND':                 'AXIONTECH',
    'HT2':                    'AXIONTECH',
    'AXIONTECH':              'AXIONTECH',
    'IUH! NORDESTE':          'NUHDIGITAL',
    'INOVASERVICE':           'NUHDIGITAL',
    'NUHDIGITAL LTDA':        'NUHDIGITAL',
    'NUH DIGITAL':            'NUHDIGITAL',
    'NUH! DIGITAL':           'NUHDIGITAL',
    'NUHDIGITAL':             'NUHDIGITAL',
}

def _norm_parceiro(nome: str) -> str:
    n = str(nome or '').strip()
    nu = n.upper()
    for k, v in _PARCEIRO_ALIAS_MAP.items():
        if k.upper() in nu:
            return v
    return n or 'Sem Parceiro'

_CONSUMO_IDS: set | None = None
_CONSUMO_KEYWORDS = {"CABO", "ORGANIZADOR", "BANDEJA"}

def _get_consumo_ids():
    global _CONSUMO_IDS
    if _CONSUMO_IDS is None:
        r = sb.table("itens").select("id,nome").execute()
        _CONSUMO_IDS = {
            i["id"] for i in (r.data or [])
            if any(k in str(i.get("nome","")).upper() for k in _CONSUMO_KEYWORDS)
        }
    return _CONSUMO_IDS

@st.cache_data(ttl=600)
def carregar_estoque_ri():
    """Retorna {label: {'consumo': float, 'revenda': float, 'total': float}} por fase."""
    consumo_ids = _get_consumo_ids()
    rows, offset = [], 0
    while True:
        r = sb.table("compras").select("fase,item_id,qtd_recebida,valor_unitario").range(offset, offset+999).execute()
        rows.extend(r.data)
        if len(r.data) < 1000: break
        offset += 1000
    result: dict[str, dict] = {}
    for rec in rows:
        fase = str(rec.get("fase") or "").strip()
        fase = FASE_ALIAS.get(fase, fase)
        label = FASE_TO_LABEL.get(fase)
        if not label: continue
        try:
            qtd = float(rec.get("qtd_recebida") or 0)
            vu  = float(rec.get("valor_unitario") or 0)
            if qtd > 0 and vu > 0:
                val = qtd * vu
                if label not in result:
                    result[label] = {"consumo": 0.0, "revenda": 0.0, "total": 0.0}
                if rec.get("item_id") in consumo_ids:
                    result[label]["consumo"] += val
                else:
                    result[label]["revenda"] += val
                result[label]["total"] += val
        except: pass
    return result

def _status_re_excluido(s: str) -> bool:
    """Retorna True para status que indicam escola não será instalada."""
    s = s.lower().strip()
    return any(kw in s for kw in ("cancelado", "suspenso", "em reforma", "inviável",
                                   "inviavel", "reprovado", "impedido", "devolvido"))

@st.cache_data(ttl=3600)

def carregar_dados_re_supabase():
    """Carrega dados de análise RE do Supabase (financeiro_inep)."""
    cols = "inep,uf,municipio,fase,custo_mensal_re_real,custo_inst_re_real,custo_24m_re_real,classificacao_re,fornecedor_re,velocidade_re,localizacao_re,status_contratacao_re"
    # inep já está incluído acima para o override de fase via escolas
    rows_all, offset = [], 0
    while True:
        r = sb.table("financeiro_inep").select(cols).range(offset, offset + 999).execute()
        rows_all.extend(r.data)
        if len(r.data) < 1000: break
        offset += 1000
    rows = []
    for rec in rows_all:
        custo = rec.get("custo_mensal_re_real")
        uf    = rec.get("uf")
        if not uf or not custo or not isinstance(custo, (int, float)) or custo <= 0:
            continue
        vel_num = rec.get("velocidade_re") or 0
        try: vel_num = float(vel_num)
        except: vel_num = 0
        if vel_num <= 50:     vel_faixa = "≤50 Mbps"
        elif vel_num <= 100:  vel_faixa = "51-100 Mbps"
        elif vel_num <= 200:  vel_faixa = "101-200 Mbps"
        elif vel_num <= 500:  vel_faixa = "201-500 Mbps"
        else:                 vel_faixa = ">500 Mbps"
        clf = str(rec.get("classificacao_re") or "").strip().title() or "Não informado"
        loc = str(rec.get("localizacao_re") or "").strip().upper() or "NÃO INFORMADO"
        status_re = str(rec.get("status_contratacao_re") or "").strip().lower()
        fase_raw = str(rec.get("fase") or "").strip()
        rows.append({
            "inep":         str(rec.get("inep") or "").strip(),
            "fase":         fase_raw,
            "uf":           str(uf).strip(),
            "municipio":    str(rec.get("municipio") or "").strip(),
            "velocidade":   vel_num,
            "vel_faixa":    vel_faixa,
            "classificacao": clf,
            "fornecedor":   str(rec.get("fornecedor_re") or "").strip(),
            "mensalidade":  float(custo),
            "instalacao":   float(rec.get("custo_inst_re_real") or 0),
            "custo_24m":    float(rec.get("custo_24m_re_real") or 0),
            "localizacao":  loc,
            "status_re":    status_re,
        })
    df_re = pd.DataFrame(rows)
    if not df_re.empty:
        esc_fase = _carregar_escolas_fase()
        df_re["fase"] = df_re["inep"].astype(str).map(esc_fase).fillna(df_re["fase"]) if "inep" in df_re.columns else df_re["fase"]
        df_re["fase"] = df_re["fase"].map(lambda f: FASE_ALIAS.get(f, f))
    return df_re

# Colunas usadas pelo dashboard — evitar select("*") que causa RemoteProtocolError
_COLS_FINANCEIRO = ",".join([
    "inep", "fase", "uf", "municipio",
    "data_inst_ri", "data_inst_re", "data_rdo",
    "aps_ad_impl",
    "receita_parcial", "custo_parcial", "margem_parcial",
    "classificacao_re", "fornecedor_re", "localizacao_re",
    "custo_mensal_re_orc", "custo_mensal_re_real",
    "custo_inst_re_orc",  "custo_inst_re_real",
    "custo_24m_re_orc",   "custo_24m_re_real",
    "rec_serv_ri_real", "rec_equip_ri_real",
    "custo_serv_ri", "custo_equip_cmv",
    "rec_mens_re_24m",
    "velocidade_re",
])

@st.cache_data(ttl=600)
def _carregar_escolas_fase() -> dict:
    """Retorna {codigo_inep: fase_instalacao} da tabela escolas (fonte autoritativa de fase)."""
    rows, offset = [], 0
    while True:
        r = sb.table("escolas").select("codigo_inep,fase_instalacao").range(offset, offset + 999).execute()
        if not r.data: break
        rows.extend(r.data)
        if len(r.data) < 1000: break
        offset += 1000
    return {str(row["codigo_inep"]).strip(): row["fase_instalacao"] for row in rows}

@st.cache_data(ttl=600)
def carregar_financeiro():
    rows, page, size = [], 0, 1000
    while True:
        r = (sb.table("financeiro_inep")
               .select(_COLS_FINANCEIRO)
               .range(page * size, (page + 1) * size - 1)
               .execute())
        if not r.data:
            break
        rows.extend(r.data)
        page += 1
    df = pd.DataFrame(rows)
    str_cols = {"inep", "uf", "municipio", "fase",
                "classificacao_re", "fornecedor_re", "localizacao_re",
                "data_inst_ri", "data_inst_re", "data_rdo"}
    for c in df.columns:
        if c not in str_cols:
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    df["fase"] = df["fase"].fillna("").str.strip()
    # Substituir fase pela fase autoritativa de escolas (onde disponível)
    esc_fase = _carregar_escolas_fase()
    df["fase"] = df["inep"].astype(str).map(esc_fase).fillna(df["fase"])
    df["fase"] = df["fase"].map(lambda f: FASE_ALIAS.get(f, f))
    for col in ["data_inst_ri", "data_inst_re", "data_rdo"]:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors="coerce")
    return df

_STATUS_INST_RI  = {'Ativo', 'Instalado com Pend.', 'Instalado com Pendência'}
_STATUS_EXEC_RI  = {'Atribuído', 'Implantação em andamento', 'Agendado'}
_STATUS_SUSP_RI  = {'Impedido', 'Cancelado', 'Suspenso', 'Em Reforma'}

_FUNCOES_REVENDA  = {'AP', 'ROTEADOR', 'SWITCH', 'NOBREAK', 'RACK', 'INJETOR'}
_FUNCOES_CONSUMO  = {'CABO', 'ORGANIZADOR', 'BANDEJA'}
_FUNCAO_CANON_RI  = {'RACK 5U': 'RACK', 'RACK 8U': 'RACK'}
_FASE_EXC_RI      = {'PROJETO KONEKTA - ESCOLAS MA'}
_FAB_EXC_RI       = {'BITNET'}
_FASE_ALIAS_C     = {'4.2 Adicional': '4.2 ADICIONAL', '4.2 adicional': '4.2 ADICIONAL'}

def _item_to_funcao_dash(nome):
    n = str(nome).upper().strip()
    if 'NOBREAK' in n:                            return 'NOBREAK'
    if 'RACK 5U' in n or 'RACK 8U' in n:         return 'RACK'
    if 'RACK OUT' in n:                           return 'RACK OUTDOOR'
    if 'BANDEJA' in n:                            return 'BANDEJA'
    if 'ORGANIZ' in n:                            return 'ORGANIZADOR'
    if 'CABO' in n:                               return 'CABO'
    if 'VENTIL' in n or 'PORCA' in n:             return 'VENTILADORES'
    if 'CONTROLADORA' in n:                       return 'CONTROLADORA'
    if 'SIMET' in n:                              return 'SIMET'
    if 'SWITCH' in n or re.search(r'\bSG\d', n) or re.search(r'\bES\d{3}', n): return 'SWITCH'
    if 'INJETOR' in n or re.search(r'POE\d', n): return 'INJETOR'
    if 'ROUTER' in n or 'ROTEADOR' in n or re.search(r'\bER\d{4}', n) or re.search(r'\bR3\d{3}', n): return 'ROTEADOR'
    if re.search(r'\bEAP\d', n) or 'DM-AP' in n or re.search(r'RW\d{4}', n) or 'AP' in n: return 'AP'
    return n

@st.cache_data(ttl=600)
def carregar_total_aps() -> int:
    """Conta o total de APs instalados a partir das baixas (execucao_itens)."""
    _sb = get_client()
    itens_r = _sb.table('itens').select('id,nome').execute().data or []
    ids_ap = [i['id'] for i in itens_r if _item_to_funcao_dash(i['nome']) == 'AP']
    if not ids_ap:
        return 0
    total, offset = 0, 0
    while True:
        rows = _sb.table('execucao_itens').select('qtd').in_('item_id', ids_ap).range(offset, offset + 999).execute().data
        total += sum(float(r.get('qtd') or 0) for r in rows)
        if len(rows) < 1000:
            break
        offset += 1000
    return int(total)

@st.cache_data(ttl=600)
def carregar_equipamentos_fifo():
    """FIFO para Equipamentos RI: adquirido e consumido por fase (apenas itens revenda).
    Consumo baseado em execucao_itens × escolas.fase_instalacao (fonte real, alinhada ao Painel Estoque).
    """
    _sb = get_client()
    from collections import defaultdict

    # 1. Itens id→funcao (canonizado)
    itens_r = _sb.table('itens').select('id,nome').execute()
    id_to_fc: dict = {}
    ids_revenda: list = []
    for i in (itens_r.data or []):
        fc = _FUNCAO_CANON_RI.get(_item_to_funcao_dash(i['nome']), _item_to_funcao_dash(i['nome']))
        id_to_fc[i['id']] = fc
        if fc in _FUNCOES_REVENDA:
            ids_revenda.append(i['id'])

    # 2. Compras: FIFO global por funcao (sorted by data_pedido, oldest first)
    comp_rows = []
    offset = 0
    while True:
        r = _sb.table('compras').select(
            'fase,item_id,qtd_recebida,valor_unitario,data_pedido'
        ).order('data_pedido').range(offset, offset + 999).execute()
        comp_rows.extend(r.data)
        if len(r.data) < 1000: break
        offset += 1000

    fifo_fc: dict[str, list] = defaultdict(list)
    adq_fase: dict[str, float] = defaultdict(float)

    for rec in comp_rows:
        fase = str(rec.get('fase') or '').strip()
        fase = _FASE_ALIAS_C.get(fase, fase)
        if fase not in ('4.1', '4.2', '4.2 ADICIONAL', '5.0'): continue
        iid = rec.get('item_id')
        fc  = id_to_fc.get(iid, 'OUTRO')
        if fc not in _FUNCOES_REVENDA: continue
        qtd = float(rec.get('qtd_recebida') or 0)
        vu  = float(rec.get('valor_unitario') or 0)
        if qtd <= 0 or vu <= 0: continue
        adq_fase[fase] += qtd * vu
        fifo_fc[fc].append([qtd, vu])

    # 3. Escolas: inep→fase autoritativa
    esc_rows: list = []
    offset = 0
    while True:
        r = _sb.table('escolas').select('codigo_inep,fase_instalacao').range(offset, offset + 999).execute()
        if not r.data: break
        esc_rows.extend(r.data)
        if len(r.data) < 1000: break
        offset += 1000
    _ESC_ALIAS = {'4.2 Adicional': '4.2 ADICIONAL', '4.2 adicional': '4.2 ADICIONAL'}
    inep_to_fase = {
        str(e['codigo_inep']).strip(): _ESC_ALIAS.get(e['fase_instalacao'], e['fase_instalacao'])
        for e in esc_rows
    }

    # 4. Consumo real: execucao_itens (via execucoes.codigo_inep) → quantidade por (fase, funcao)
    cons_fc_fase: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    FASES_RI = ('4.1', '4.2', '4.2 ADICIONAL', '5.0')

    # 4a. Mapa execucao_id → inep (via tabela execucoes)
    exec_rows: list = []
    offset = 0
    while True:
        r = _sb.table('execucoes').select('id,codigo_inep').range(offset, offset + 999).execute()
        if not r.data: break
        exec_rows.extend(r.data)
        if len(r.data) < 1000: break
        offset += 1000
    execid_to_fase = {
        str(e['id']): inep_to_fase.get(str(e.get('codigo_inep') or '').strip())
        for e in exec_rows
    }

    # 4b. execucao_itens em lotes por item_id (apenas itens revenda)
    BATCH = 80
    for i in range(0, len(ids_revenda), BATCH):
        batch = ids_revenda[i:i + BATCH]
        offset = 0
        while True:
            r = _sb.table('execucao_itens').select('item_id,execucao_id,qtd').in_('item_id', batch).range(offset, offset + 999).execute()
            if not r.data: break
            for row in r.data:
                fase = execid_to_fase.get(str(row.get('execucao_id') or ''))
                if not fase or fase not in FASES_RI: continue
                fc = id_to_fc.get(row.get('item_id'), 'OUTRO')
                if fc not in _FUNCOES_REVENDA: continue
                cons_fc_fase[fase][fc] += float(row.get('qtd') or 0)
            if len(r.data) < 1000: break
            offset += 1000

    # 5. Aplicar FIFO em ordem cronológica de fases: 4.1 → 4.2 → 4.2 ADICIONAL → 5.0
    fifo_snap = {fc: list(slots) for fc, slots in fifo_fc.items()}
    cons_fase: dict[str, float] = {}

    for fase_target in FASES_RI:
        total_cons = 0.0
        for fc, qtd_cons in cons_fc_fase.get(fase_target, {}).items():
            remaining = qtd_cons
            for slot in fifo_snap.get(fc, []):
                if remaining <= 0: break
                used = min(remaining, slot[0])
                total_cons += used * slot[1]
                slot[0] -= used
                remaining -= used
        cons_fase[fase_target] = total_cons

    return dict(adq_fase), cons_fase

@st.cache_data(ttl=600)
def carregar_consumo_cabo_parceiro():
    """Metros de cabo UTP consumidos por parceiro de instalação × fase."""
    _sb = get_client()
    _FASES_RI = ('4.1', '4.2', '4.2 ADICIONAL', '5.0')

    # IDs de itens CABO (exclui organizador e bandeja)
    itens_r = _sb.table('itens').select('id,nome').execute().data or []
    ids_cabo = [
        i['id'] for i in itens_r
        if 'CABO' in str(i.get('nome', '')).upper()
        and 'ORGANIZ' not in str(i.get('nome', '')).upper()
        and 'BANDEJA' not in str(i.get('nome', '')).upper()
    ]
    if not ids_cabo:
        return pd.DataFrame()

    # Parceiros id→nome
    parc_r = _sb.table('parceiros').select('id,nome').execute().data or []
    id_to_parc = {p['id']: p['nome'] for p in parc_r}

    # execucoes: id → (parceiro_nome, fase)
    exec_rows, offset = [], 0
    while True:
        r = _sb.table('execucoes').select('id,parceiro_id,fase').range(offset, offset + 999).execute()
        if not r.data: break
        exec_rows.extend(r.data)
        if len(r.data) < 1000: break
        offset += 1000
    execid_to_info = {
        str(e['id']): (
            _norm_parceiro(id_to_parc.get(e.get('parceiro_id'), '')),
            _FASE_ALIAS_C.get(str(e.get('fase') or '').strip(), str(e.get('fase') or '').strip()),
        )
        for e in exec_rows
    }

    # execucao_itens: apenas itens CABO
    records = []
    BATCH = 80
    for i in range(0, len(ids_cabo), BATCH):
        batch = ids_cabo[i:i + BATCH]
        offset = 0
        while True:
            r = _sb.table('execucao_itens').select('execucao_id,qtd').in_('item_id', batch).range(offset, offset + 999).execute()
            if not r.data: break
            for row in r.data:
                parc, fase = execid_to_info.get(str(row.get('execucao_id') or ''), ('Sem Parceiro', ''))
                if fase not in _FASES_RI: continue
                records.append({'parceiro': parc, 'fase': fase, 'metros': float(row.get('qtd') or 0)})
            if len(r.data) < 1000: break
            offset += 1000

    if not records:
        return pd.DataFrame()
    df = pd.DataFrame(records)
    return df.groupby(['parceiro', 'fase'])['metros'].sum().reset_index()

def _norm_fase_ri(f):
    f = str(f).strip().upper()
    if 'ADIC' in f: return '4.2 ADICIONAL'
    if '5.0' in f or 'FASE 2' in f or 'FASE 3' in f or 'FASE 4' in f or 'FASE 5' in f: return '5.0'
    if '4.2' in f: return '4.2'
    if '4.1' in f or 'FASE 1' in f: return '4.1'
    return f

@st.cache_data(ttl=600)
def carregar_aps_ri():
    """AP previsto × instalado × a instalar por escola (circuitos_ri + topologia_kit).
    Fase determinada por escolas.fase_instalacao (fonte autoritativa).
    """
    _sb = get_client()
    _FAB_EXC = {'BITNET'}
    _FASE_EXC = {'PROJETO KONEKTA - ESCOLAS MA'}

    rows, page = [], 0
    while True:
        r = _sb.table('circuitos_ri').select(
            'codigo_inep,fase_raw,uf,fabricante,status,kit_plan,aps_plan,kit_impl,aps_impl'
        ).range(page * 1000, (page + 1) * 1000 - 1).execute()
        if not r.data: break
        rows.extend(r.data); page += 1

    df_c = pd.DataFrame(rows)
    if df_c.empty: return pd.DataFrame()
    df_c = df_c[~df_c['fase_raw'].str.upper().str.strip().isin(_FASE_EXC)]
    df_c = df_c[~df_c['fabricante'].fillna('').str.upper().str.strip().isin(_FAB_EXC)]
    # Fase autoritativa de escolas (fallback para _norm_fase_ri quando INEP não encontrado)
    _esc_fase = _carregar_escolas_fase()
    _ESC_ALIAS_AP = {'4.2 Adicional': '4.2 ADICIONAL', '4.2 adicional': '4.2 ADICIONAL'}
    def _fase_autoritativa(row):
        inep = str(row.get('codigo_inep') or '').strip()
        if inep and inep in _esc_fase:
            f = _esc_fase[inep]
            return _ESC_ALIAS_AP.get(f, f)
        return _norm_fase_ri(row.get('fase_raw', ''))
    df_c['fase'] = df_c.apply(_fase_autoritativa, axis=1)
    for c in ['kit_plan', 'aps_plan', 'kit_impl', 'aps_impl']:
        df_c[c] = pd.to_numeric(df_c[c], errors='coerce').fillna(0)

    # Topologia: contagem de APs por (fase_norm, uf, kit_num)
    topo_rows, page = [], 0
    while True:
        r = _sb.table('topologia_kit').select('fase,uf,kit_num,funcao,qtd').range(page * 1000, (page + 1) * 1000 - 1).execute()
        if not r.data: break
        topo_rows.extend(r.data); page += 1

    topo_map: dict = {}
    for tr in topo_rows:
        fc = str(tr.get('funcao') or '').strip().upper()
        if fc != 'AP': continue
        fn = _norm_fase_ri(tr['fase'])
        uf_t = str(tr.get('uf') or '').strip().upper()
        kn = int(float(tr['kit_num'])) if tr.get('kit_num') is not None else 0
        topo_map.setdefault((fn, uf_t, kn), 0)
        topo_map[(fn, uf_t, kn)] += float(tr.get('qtd') or 0)

    def _ap_kit(fase, uf, kit):
        if kit <= 0: return 0
        kit = int(kit)
        if (fase, uf, kit) in topo_map: return topo_map[(fase, uf, kit)]
        # fallback: qualquer UF para o mesmo kit/fase
        for (fn, _, kn), v in topo_map.items():
            if fn == fase and kn == kit: return v
        return 0

    records = []
    for _, row in df_c.iterrows():
        st_val = str(row.get('status') or '')
        if st_val in _STATUS_SUSP_RI: continue
        fase = row['fase']
        uf   = str(row.get('uf') or '').strip().upper()
        inst  = st_val in _STATUS_INST_RI
        exec_ = st_val in _STATUS_EXEC_RI

        kp = int(row['kit_plan'])
        ki = int(row['kit_impl']) if row['kit_impl'] > 0 else 0
        ap_p = int(row['aps_plan'])
        ap_i = int(row['aps_impl'])

        # 1. AP previsto total na fase (kit_plan de TODAS as escolas ativas/a executar)
        ap_prev_total = _ap_kit(fase, uf, kp) + ap_p

        # 2. AP previsto dentre instaladas (kit_plan das escolas já instaladas)
        ap_prev_inst = (_ap_kit(fase, uf, kp) + ap_p) if inst else 0

        # 3. AP real dentre instaladas (kit_impl ou kit_plan fallback + aps_impl)
        if inst:
            kit_real = ki if ki > 0 else kp
            ap_real_inst = _ap_kit(fase, uf, kit_real) + ap_i
        else:
            ap_real_inst = 0

        # 4. AP ainda a instalar (escolas com status a executar, pelo kit_plan)
        ap_a_instalar = (_ap_kit(fase, uf, kp) + ap_p) if exec_ else 0

        records.append({
            'fase': fase, 'uf': uf,
            'n_inst': 1 if inst else 0,
            'n_exec': 1 if exec_ else 0,
            'ap_prev_total':   ap_prev_total,
            'ap_prev_inst':    ap_prev_inst,
            'ap_real_inst':    ap_real_inst,
            'ap_a_instalar':   ap_a_instalar,
        })

    return pd.DataFrame(records)

# ── Header ────────────────────────────────────────────────────────────────────
page_header(
    "Dashboards Board — EACE",
    "Panorama de contratações, investimentos e eficiência operacional · Fases 4.1 a 5.0",
)

df_all = carregar_financeiro()
if df_all.empty:
    st.error("Sem dados em financeiro_inep.")
    st.stop()

# ── Sidebar ───────────────────────────────────────────────────────────────────
sidebar_logo("Dashboards Board")
with st.sidebar:
    st.markdown("### Filtros")
    fases_disp = [f for f in FASE_ORDER if f in df_all["fase"].unique()]
    fases_sel  = st.multiselect("Fase", fases_disp, default=fases_disp)
    ufs_disp   = sorted(df_all["uf"].dropna().unique())
    ufs_sel    = st.multiselect("UF", ufs_disp, default=ufs_disp)

df = df_all[df_all["fase"].isin(fases_sel) & df_all["uf"].isin(ufs_sel)].copy()

# ── Helpers ───────────────────────────────────────────────────────────────────
def brl(v, milhoes=False):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    v = float(v)
    if milhoes and abs(v) >= 1e6:
        return f"R$ {v/1e6:.1f}M"
    if abs(v) >= 1e3:
        return "R$ " + f"{v:,.0f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {v:.0f}"

def base_layout(fig, title="", height=380, showlegend=True):
    fig.update_layout(
        title=dict(text=title, font=dict(size=13, color=DARK, family="Segoe UI"),
                   x=0, xanchor="left", pad=dict(b=8)),
        paper_bgcolor="white",
        plot_bgcolor="white",
        font=dict(family="Segoe UI, Arial", color="#334155", size=11),
        height=height,
        margin=dict(l=12, r=12, t=44, b=12),
        showlegend=showlegend,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1,
                    font=dict(size=10)),
    )
    fig.update_xaxes(showgrid=False, showline=True, linecolor="#e2e8f0", tickfont=dict(size=10))
    fig.update_yaxes(showgrid=True, gridcolor="#f0f4f8", showline=False, tickfont=dict(size=10))
    return fig

# ── TABS ──────────────────────────────────────────────────────────────────────
tab_geral, tab_re, tab_ri, tab_log = st.tabs([
    "📊 Visão Geral",
    "🌐 Rede Externa",
    "📡 Rede Interna",
    "🚚 Logística",
])

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 1 — VISÃO GERAL
# ═══════════════════════════════════════════════════════════════════════════════
with tab_geral:

    # ── KPIs ──────────────────────────────────────────────────────────────────
    ri_inst  = int(df["data_inst_ri"].notna().sum()) if "data_inst_ri" in df else 0
    re_inst  = int(df["data_inst_re"].notna().sum()) if "data_inst_re" in df else 0
    aps_tot  = carregar_total_aps()
    rec_parc = float(df["receita_parcial"].sum())
    cst_parc = float(df["custo_parcial"].sum())
    mrg_parc = float(df["margem_parcial"].sum())

    kc1, kc2, kc3, kc4, kc5, kc6 = st.columns(6)
    kc1.metric("RI's Instaladas", f"{ri_inst:,}".replace(",", "."))
    kc2.metric("RE's Instaladas", f"{re_inst:,}".replace(",", "."))
    kc3.metric("AP's Instalados", f"{aps_tot:,}".replace(",", "."))
    kc4.metric("Receita Parcial", brl(rec_parc, milhoes=True))
    kc5.metric("Custo Parcial",   brl(cst_parc, milhoes=True))
    kc6.metric("Margem Parcial",  brl(mrg_parc, milhoes=True))

    st.markdown("---")
    col_a, col_b = st.columns(2)

    # ── Mix de Contratação RE por Fase (%) ────────────────────────────────────
    with col_a:
        df_mix = (
            df[df["classificacao_re"].notna() & (df["classificacao_re"] != "")]
            .groupby(["fase", "classificacao_re"])
            .size()
            .reset_index(name="qtd")
        )
        df_mix["fase_label"] = df_mix["fase"].map(lambda f: FASE_LABELS.get(f, f))
        df_mix["total"] = df_mix.groupby("fase")["qtd"].transform("sum")
        df_mix["pct"] = df_mix["qtd"] / df_mix["total"] * 100

        fig_mix = go.Figure()
        cores_class = {"Broker": TEAL, "Provedor": ACCENT, "Operadora": AZUL}
        for cls, cor in cores_class.items():
            sub = df_mix[df_mix["classificacao_re"] == cls].sort_values("fase")
            labels = [FASE_LABELS.get(f, f) for f in sub["fase"]]
            pcts   = sub["pct"].round(1).tolist()
            fig_mix.add_bar(
                name=cls,
                x=labels,
                y=pcts,
                marker_color=cor,
                text=[f"{v:.0f}%" for v in pcts],
                textposition="inside",
                textfont=dict(color="white", size=11, family="Segoe UI"),
            )
        fig_mix.update_layout(barmode="stack")
        base_layout(fig_mix, "Mix de Contratação de RE por Fase (%)", height=340)
        fig_mix.update_yaxes(range=[0, 105], ticksuffix="%")
        st.plotly_chart(fig_mix, use_container_width=True)

    # ── Investimento em Estoque RI por Fase ───────────────────────────────────
    with col_b:
        estoque_ri = carregar_estoque_ri()
        label_order = ["Fase 4.1", "Fase 4.2", "Fase 4.2 Ad.", "Fase 5.0"]
        fase_sel_labels = {FASE_TO_LABEL.get(f, f) for f in fases_sel}
        fase_sel_labels.add("Fase 4.2 Ad.") if "4.2 ADICIONAL" in fases_sel else None
        fases_est = [k for k in label_order if k in estoque_ri and k in fase_sel_labels]
        vals_consumo = [estoque_ri[k]["consumo"] for k in fases_est]
        vals_revenda  = [estoque_ri[k]["revenda"]  for k in fases_est]
        vals_total    = [estoque_ri[k]["total"]    for k in fases_est]

        fig_est = go.Figure()
        fig_est.add_bar(
            name="Consumo (cabo, org., bandeja)",
            x=fases_est, y=vals_consumo,
            marker_color="#78909C",
            text=[brl(v, milhoes=True) for v in vals_consumo],
            textposition="inside",
            textfont=dict(size=10, color="white", family="Segoe UI"),
        )
        fig_est.add_bar(
            name="Revenda (AP, roteador, switch...)",
            x=fases_est, y=vals_revenda,
            marker_color=TEAL,
            text=[brl(v, milhoes=True) for v in vals_revenda],
            textposition="inside",
            textfont=dict(size=10, color="white", family="Segoe UI"),
        )
        # Anotação com total no topo de cada barra
        for lbl, tot in zip(fases_est, vals_total):
            fig_est.add_annotation(
                x=lbl, y=tot,
                text=f"<b>{brl(tot, milhoes=True)}</b>",
                showarrow=False,
                yshift=8,
                font=dict(size=11, family="Segoe UI"),
            )
        fig_est.update_layout(barmode="stack")
        base_layout(fig_est, "Investimento em Estoque de RI por Fase", height=360)
        fig_est.update_yaxes(tickformat=".2s", tickprefix="R$ ")
        fig_est.add_annotation(
            text="Fonte: compras recebidas × valor unitário · atualizado em tempo real",
            xref="paper", yref="paper", x=1, y=-0.10,
            showarrow=False, font=dict(size=9, color=SLATE), xanchor="right",
        )
        st.plotly_chart(fig_est, use_container_width=True)

    # ── Progresso de instalação por fase ─────────────────────────────────────
    st.markdown("#### Progresso de instalação por fase")
    prog_cols = st.columns(len(fases_sel) if fases_sel else 1)
    for i, fase in enumerate(fases_sel):
        dff = df[df["fase"] == fase]
        total   = len(dff)
        ri_ok   = int(dff["data_inst_ri"].notna().sum()) if "data_inst_ri" in dff else 0
        re_ok   = int(dff["data_inst_re"].notna().sum()) if "data_inst_re" in dff else 0
        with prog_cols[i]:
            pct_ri = ri_ok / total * 100 if total > 0 else 0
            pct_re = re_ok / total * 100 if total > 0 else 0
            st.markdown(
                f"""<div style="background:white;border-radius:10px;padding:.9rem 1rem;
                border-left:4px solid {FASE_CORES.get(fase,TEAL)};
                box-shadow:0 1px 6px rgba(0,0,0,.07);margin-bottom:.4rem;">
                <div style="font-size:.65rem;font-weight:700;text-transform:uppercase;
                letter-spacing:.05em;color:{SLATE};margin-bottom:.5rem;">
                {FASE_LABELS.get(fase,fase)} · {total:,} escolas</div>
                <div style="font-size:.78rem;color:{DARK};font-weight:600">RI instalada</div>
                <div style="background:#e2e8f0;border-radius:4px;height:8px;margin:.25rem 0 .4rem;">
                <div style="background:{FASE_CORES.get(fase,TEAL)};width:{pct_ri:.0f}%;
                height:8px;border-radius:4px;"></div></div>
                <div style="font-size:.78rem;color:{DARK};font-weight:600">RE instalada</div>
                <div style="background:#e2e8f0;border-radius:4px;height:8px;margin:.25rem 0 .4rem;">
                <div style="background:{ACCENT};width:{pct_re:.0f}%;height:8px;border-radius:4px;">
                </div></div>
                <div style="font-size:.72rem;color:{SLATE};">
                RI {ri_ok:,} ({pct_ri:.0f}%) · RE {re_ok:,} ({pct_re:.0f}%)
                </div></div>""",
                unsafe_allow_html=True,
            )

    # ── Dashboard: Receita × Custo RI por Fase ───────────────────────────────
    st.markdown("---")
    st.markdown("#### Receita × Custo — Rede Interna por Fase")

    _FASE_IDX = {f: i for i, f in enumerate(FASE_ORDER)}

    # Receita × Custo usa dados de financeiro_inep (mesmo universo de escolas faturadas)
    # FIFO é carregado aqui para o gráfico de Equipamentos RI abaixo
    _adq_rc_fifo, _cons_rc_fifo = carregar_equipamentos_fifo()

    df_rc = (
        df[(df["rec_serv_ri_real"] > 0) | (df["rec_equip_ri_real"] > 0)]
        .groupby("fase")
        .agg(
            rec_servico      = ("rec_serv_ri_real", "sum"),
            rec_mercadoria   = ("rec_equip_ri_real", "sum"),
            custo_servico    = ("custo_serv_ri",     "sum"),
            custo_mercadoria = ("custo_equip_cmv",   "sum"),
        )
        .reset_index()
    )
    df_rc = (df_rc[df_rc["fase"].isin(FASE_ORDER)]
             .sort_values("fase", key=lambda s: s.map(_FASE_IDX))
             .copy())
    df_rc["fase_label"]       = df_rc["fase"].map(FASE_LABELS)
    df_rc["margem_servico"]   = df_rc["rec_servico"]    - df_rc["custo_servico"]
    df_rc["margem_mercadoria"]= df_rc["rec_mercadoria"] - df_rc["custo_mercadoria"]

    rc1, rc2 = st.columns(2)

    with rc1:
        fig_rc = go.Figure()
        for nome, col_y, cor in [
            ("Receita Serviço",     "rec_servico",     TEAL),
            ("Custo Serviço",       "custo_servico",   ROJO),
            ("Receita Mercadoria",  "rec_mercadoria",  ACCENT),
            ("Custo Mercadoria",    "custo_mercadoria", AZUL),
        ]:
            vals = df_rc[col_y] / 1e6
            fig_rc.add_bar(
                name=nome, x=df_rc["fase_label"], y=vals,
                marker_color=cor,
                text=[f"R$ {v:.1f}M" for v in vals],
                textposition="outside", textfont=dict(size=9),
            )
        fig_rc.update_layout(barmode="group")
        base_layout(fig_rc, "Receita × Custo RI por Fase (R$ milhões)", height=360)
        fig_rc.update_yaxes(ticksuffix="M", tickprefix="R$ ")
        st.plotly_chart(fig_rc, use_container_width=True)

    with rc2:
        fig_mg = go.Figure()
        for nome, col_y, cor in [
            ("Margem Serviço",     "margem_servico",    TEAL),
            ("Margem Mercadoria",  "margem_mercadoria", ACCENT),
        ]:
            vals = df_rc[col_y] / 1e6
            fig_mg.add_bar(
                name=nome, x=df_rc["fase_label"], y=vals,
                marker_color=cor,
                text=[f"R$ {v:.1f}M" for v in vals],
                textposition="outside", textfont=dict(size=9),
            )
        base_layout(fig_mg, "Margem RI por Fase — Serviço e Mercadoria (R$ milhões)", height=360)
        fig_mg.update_yaxes(ticksuffix="M", tickprefix="R$ ")
        st.plotly_chart(fig_mg, use_container_width=True)

    # ── Dashboard: Adquirido × Consumido × A instalar (FIFO) ─────────────────
    st.markdown("---")
    st.markdown("#### Equipamentos RI — Adquirido × Consumido × A instalar")

    # Reutiliza valores já carregados no gráfico de Receita × Custo acima
    _adq_fase_fifo, _cons_fase_fifo = _adq_rc_fifo, _cons_rc_fifo

    fases_eq = [f for f in FASE_ORDER if f in fases_sel]
    _rows_eq = []
    for _fase in fases_eq:
        _adq  = _adq_fase_fifo.get(_fase, 0)
        _cons = _cons_fase_fifo.get(_fase, 0)
        _saldo = _adq - _cons
        _rows_eq.append({
            "fase":      FASE_LABELS.get(_fase, _fase),
            "adquirido": _adq,
            "consumido": _cons,
            "saldo":     _saldo,
            "negativo":  _saldo < 0,
        })
    df_eq = pd.DataFrame(_rows_eq)

    _adq_tot  = df_eq["adquirido"].sum()
    _cons_tot = df_eq["consumido"].sum()
    _saldo_tot = _adq_tot - _cons_tot
    _pct_cons = _cons_tot / _adq_tot * 100 if _adq_tot > 0 else 0

    eq1, eq2, eq3 = st.columns(3)
    eq1.metric("Adquirido (revenda)",   brl(_adq_tot,   milhoes=True))
    eq2.metric("Consumido FIFO",        brl(_cons_tot,  milhoes=True),
               delta=f"{_pct_cons:.0f}% do adquirido")
    eq3.metric("Saldo disponível",      brl(_saldo_tot, milhoes=True),
               delta=f"{100-_pct_cons:.0f}% do adquirido",
               delta_color="normal" if _saldo_tot >= 0 else "inverse")

    fig_eq = go.Figure()
    # Consumido (empilhado)
    fig_eq.add_bar(
        name="Consumido (FIFO)",
        x=df_eq["fase"], y=df_eq["consumido"] / 1e6,
        marker_color=TEAL,
        text=[f"R$ {v:.1f}M" for v in df_eq["consumido"] / 1e6],
        textposition="inside", textfont=dict(color="white", size=10),
    )
    # Saldo — vermelho se negativo (consumido > adquirido)
    saldo_cores = [ROJO if neg else ACCENT for neg in df_eq["negativo"]]
    saldo_abs   = df_eq["saldo"].abs() / 1e6
    saldo_labels = [
        f"🔴 −R$ {v:.1f}M" if neg else f"R$ {v:.1f}M"
        for v, neg in zip(saldo_abs, df_eq["negativo"])
    ]
    fig_eq.add_bar(
        name="Saldo / Excesso",
        x=df_eq["fase"], y=saldo_abs,
        marker_color=saldo_cores,
        text=saldo_labels,
        textposition="inside", textfont=dict(color="white", size=10),
    )
    fig_eq.update_layout(barmode="stack")
    base_layout(fig_eq, "Equipamentos RI — Adquirido × Consumido (FIFO) por Fase (R$ M)", height=360)
    fig_eq.update_yaxes(ticksuffix="M", tickprefix="R$ ")
    fig_eq.add_annotation(
        text="Consumido = FIFO por função (AP, Rack, Switch…) × escolas instaladas · 🔴 = consumido > adquirido",
        xref="paper", yref="paper", x=1, y=-0.08,
        showarrow=False, font=dict(size=9, color=SLATE), xanchor="right",
    )
    st.plotly_chart(fig_eq, use_container_width=True)

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 2 — REDE EXTERNA
# ═══════════════════════════════════════════════════════════════════════════════
with tab_re:
    col_c, col_d = st.columns(2)

    # ── Concentração de Fornecedores RE ───────────────────────────────────────
    with col_c:
        df_forn = (
            df[df["fornecedor_re"].notna() & (df["fornecedor_re"] != "")]
            .groupby("fornecedor_re")
            .size()
            .reset_index(name="contratos")
            .sort_values("contratos", ascending=False)
        )
        top_n = 8
        top   = df_forn.head(top_n).copy()
        resto = df_forn.iloc[top_n:]
        if len(resto) > 0:
            demais = pd.DataFrame({"fornecedor_re": [f"Demais ({len(resto)} fornecedores)"],
                                   "contratos": [resto["contratos"].sum()]})
            top = pd.concat([top, demais], ignore_index=True)
        top = top.sort_values("contratos")  # ascending p/ horizontal

        cores_bar = [SLATE if "Demais" in str(r["fornecedor_re"]) else TEAL
                     for _, r in top.iterrows()]
        fig_forn = go.Figure(go.Bar(
            y=top["fornecedor_re"],
            x=top["contratos"],
            orientation="h",
            marker_color=cores_bar,
            text=top["contratos"].astype(int),
            textposition="outside",
            textfont=dict(size=10),
        ))
        base_layout(fig_forn, "Contratos de RE por Fornecedor (Top 8 + Demais)",
                    height=400, showlegend=False)
        fig_forn.update_xaxes(showgrid=True, gridcolor="#f0f4f8")
        fig_forn.update_yaxes(showgrid=False, showline=False)
        st.plotly_chart(fig_forn, use_container_width=True)

    # ── Target vs. Real — Fase 4.2 ────────────────────────────────────────────
    with col_d:
        df_42 = df[
            (df["fase"] == "4.2") &
            (df["custo_mensal_re_orc"] > 0) &
            (df["custo_mensal_re_real"] > 0)
        ]
        if df_42.empty:
            st.info("Sem dados de custo RE orçado × real para Fase 4.2.")
        else:
            df_tv = (
                df_42.groupby("uf")
                .agg(target=("custo_mensal_re_orc", "mean"),
                     real=("custo_mensal_re_real", "mean"))
                .reset_index()
                .sort_values("target", ascending=False)
            )
            fig_tv = go.Figure()
            fig_tv.add_bar(name="Target orçado", x=df_tv["uf"], y=df_tv["target"],
                           marker_color=SLATE, text=df_tv["target"].round(0).astype(int),
                           textposition="outside", textfont=dict(size=9))
            fig_tv.add_bar(name="Real contratado", x=df_tv["uf"], y=df_tv["real"],
                           marker_color=TEAL, text=df_tv["real"].round(0).astype(int),
                           textposition="outside", textfont=dict(size=9))
            fig_tv.update_layout(barmode="group")
            base_layout(fig_tv, "Target vs. Real — RE Mensal Fase 4.2 (R$/escola)", height=400)
            fig_tv.update_yaxes(tickprefix="R$ ")
            st.plotly_chart(fig_tv, use_container_width=True)

    # ── Impacto Financeiro por UF — RE 24 meses ───────────────────────────────
    st.markdown("#### Impacto financeiro de RE em 24 meses (Real − Orçado por UF)")

    df_imp = df[
        df["data_inst_re"].notna() &           # apenas escolas com RE instalada
        (df["custo_24m_re_real"] > 0) &
        (df["custo_24m_re_orc"] > 0) &
        (df["custo_24m_re_real"] < 1_000_000)  # sanidade: máx R$1M por escola
    ].copy()
    df_imp["delta"] = df_imp["custo_24m_re_real"] - df_imp["custo_24m_re_orc"]

    df_imp_uf = (
        df_imp.groupby(["uf", "fase"])["delta"]
        .sum()
        .reset_index()
        .sort_values("delta", ascending=False)
    )

    if df_imp_uf.empty:
        st.info("Sem dados de impacto financeiro com os filtros atuais.")
    else:
        df_imp_uf["cor"]    = df_imp_uf["delta"].apply(lambda v: ROJO if v > 0 else VERDE)
        df_imp_uf["tipo"]   = df_imp_uf["delta"].apply(lambda v: "Sobre-custo" if v > 0 else "Economia")
        df_imp_uf["label_uf"] = df_imp_uf["uf"] + " · " + df_imp_uf["fase"]
        df_imp_uf = df_imp_uf.sort_values("delta", ascending=True)

        fig_imp = go.Figure()
        for tipo, cor in [("Sobre-custo", ROJO), ("Economia", VERDE)]:
            sub = df_imp_uf[df_imp_uf["tipo"] == tipo]
            fig_imp.add_bar(
                name=tipo,
                y=sub["label_uf"],
                x=sub["delta"],
                orientation="h",
                marker_color=cor,
                text=sub["delta"].apply(lambda v: brl(abs(v), milhoes=True)),
                textposition="outside",
                textfont=dict(size=9),
            )

        total_econ   = df_imp_uf[df_imp_uf["delta"] < 0]["delta"].sum()
        total_sobre  = df_imp_uf[df_imp_uf["delta"] > 0]["delta"].sum()
        net          = total_econ + total_sobre

        ic1, ic2, ic3 = st.columns(3)
        ic1.metric("Sobre-custo total 24M", brl(total_sobre, milhoes=True))
        ic2.metric("Economia total 24M",    brl(abs(total_econ), milhoes=True))
        ic3.metric("Impacto líquido 24M",   brl(abs(net), milhoes=True),
                   delta=("▼ economia" if net < 0 else "▲ sobre-custo"),
                   delta_color=("normal" if net < 0 else "inverse"))

        base_layout(fig_imp, "Impacto Financeiro de RE por UF × Fase (R$, 24 meses)",
                    height=max(340, len(df_imp_uf) * 22 + 60), showlegend=True)
        fig_imp.update_xaxes(tickprefix="R$ ", zeroline=True, zerolinecolor="#e2e8f0",
                              zerolinewidth=2)
        fig_imp.update_yaxes(showgrid=False)
        st.plotly_chart(fig_imp, use_container_width=True)

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 3 — REDE INTERNA
# ═══════════════════════════════════════════════════════════════════════════════
with tab_ri:
    col_e, col_f = st.columns(2)

    # ── Custo médio de instalação por AP ─────────────────────────────────────
    with col_e:
        df_ri_custo = (
            df[df["aps_ad_impl"] > 0]
            .groupby("fase")
            .agg(custo=("custo_serv_ri", "sum"), aps=("aps_ad_impl", "sum"))
            .reset_index()
        )
        df_ri_custo["custo_por_ap"] = (df_ri_custo["custo"] / df_ri_custo["aps"]).round(2)
        df_ri_custo = df_ri_custo[df_ri_custo["fase"].isin(FASE_ORDER)]
        df_ri_custo["ordem"] = df_ri_custo["fase"].map(
            {f: i for i, f in enumerate(FASE_ORDER)})
        df_ri_custo = df_ri_custo.sort_values("ordem")
        df_ri_custo["label"] = df_ri_custo["fase"].map(lambda f: FASE_LABELS.get(f, f))

        fig_ap = go.Figure(go.Bar(
            x=df_ri_custo["label"],
            y=df_ri_custo["custo_por_ap"],
            marker_color=[FASE_CORES.get(f, TEAL) for f in df_ri_custo["fase"]],
            text=["R$ " + f"{v:,.0f}".replace(",", "X").replace(".", ",").replace("X", ".")
                  for v in df_ri_custo["custo_por_ap"]],
            textposition="outside",
            textfont=dict(size=11),
        ))
        base_layout(fig_ap, "Custo Médio de Instalação de RI por AP", height=380, showlegend=False)
        fig_ap.update_yaxes(tickprefix="R$ ")

        if len(df_ri_custo) >= 2:
            v0 = df_ri_custo["custo_por_ap"].iloc[0]
            vl = df_ri_custo["custo_por_ap"].iloc[-1]
            delta_pct = (vl - v0) / v0 * 100 if v0 > 0 else 0
            fig_ap.add_annotation(
                text=f"Variação {FASE_LABELS.get(df_ri_custo['fase'].iloc[0],'4.1')} → "
                     f"{FASE_LABELS.get(df_ri_custo['fase'].iloc[-1],'5.0')}: "
                     f"{delta_pct:+.0f}%",
                xref="paper", yref="paper", x=0.5, y=-0.1,
                showarrow=False, font=dict(size=10, color=SLATE), xanchor="center",
            )
        st.plotly_chart(fig_ap, use_container_width=True)

    # ── Scatter: Média de AP's × Cabo por AP ─────────────────────────────────
    with col_f:
        sc_rows = []
        for label, vals in SCATTER.items():
            fase_key = next(
                (f for f in FASE_ORDER if f in label.replace("Adicional", "ADICIONAL")),
                None,
            )
            sc_rows.append({
                "Fase": label,
                "Avg APs por escola": vals["aps"],
                "Cabo por AP (m)":    vals["cabo_por_ap"],
                "Escolas":            vals["escolas"],
                "cor":                FASE_CORES.get(fase_key, TEAL),
            })
        df_sc = pd.DataFrame(sc_rows)

        fig_sc = go.Figure()
        for _, row in df_sc.iterrows():
            fig_sc.add_scatter(
                x=[row["Avg APs por escola"]],
                y=[row["Cabo por AP (m)"]],
                mode="markers+text",
                name=row["Fase"],
                marker=dict(size=row["Escolas"] / 35, color=row["cor"],
                            line=dict(width=1.5, color="white"),
                            sizemode="area", sizemin=12),
                text=[row["Fase"]],
                textposition="top center",
                textfont=dict(size=9, family="Segoe UI"),
            )
        base_layout(fig_sc, "Média de AP's Instalados × Cabo Consumido por AP (m)", height=380)
        fig_sc.update_xaxes(title_text="Média de AP's por escola", range=[2.5, 8])
        fig_sc.update_yaxes(title_text="Cabo consumido por AP (m)", range=[18, 50])
        fig_sc.add_annotation(
            text="Tamanho do círculo proporcional ao nº de escolas · Fonte: TABELA FINANCEIRA 17/08/2026",
            xref="paper", yref="paper", x=0.5, y=-0.1,
            showarrow=False, font=dict(size=9, color=SLATE), xanchor="center",
        )
        st.plotly_chart(fig_sc, use_container_width=True)

    # ── Receita e Custo médio por AP ──────────────────────────────────────────
    st.markdown("#### Receita e custo médio por AP instalado — por fase")
    df_kpi_ap = (
        df[df["aps_ad_impl"] > 0]
        .groupby("fase")
        .agg(
            rec_serv=("rec_serv_ri_real", "sum"),
            rec_equip=("rec_equip_ri_real", "sum"),
            custo_serv=("custo_serv_ri", "sum"),
            custo_equip=("custo_equip_cmv", "sum"),
            aps=("aps_ad_impl", "sum"),
        )
        .reset_index()
    )
    df_kpi_ap["rec_por_ap"]  = (df_kpi_ap["rec_serv"] + df_kpi_ap["rec_equip"]) / df_kpi_ap["aps"]
    df_kpi_ap["custo_por_ap"] = (df_kpi_ap["custo_serv"] + df_kpi_ap["custo_equip"]) / df_kpi_ap["aps"]
    df_kpi_ap["margem_por_ap"] = df_kpi_ap["rec_por_ap"] - df_kpi_ap["custo_por_ap"]
    df_kpi_ap = df_kpi_ap[df_kpi_ap["fase"].isin(FASE_ORDER)]

    fig_rc = go.Figure()
    df_kpi_ap = df_kpi_ap.sort_values("fase")
    labels_ap = df_kpi_ap["fase"].map(lambda f: FASE_LABELS.get(f, f))
    fig_rc.add_bar(name="Receita/AP", x=labels_ap, y=df_kpi_ap["rec_por_ap"],
                   marker_color=ACCENT, text=df_kpi_ap["rec_por_ap"].round(0).astype(int),
                   textposition="outside", textfont=dict(size=10))
    fig_rc.add_bar(name="Custo/AP", x=labels_ap, y=df_kpi_ap["custo_por_ap"],
                   marker_color=TEAL, text=df_kpi_ap["custo_por_ap"].round(0).astype(int),
                   textposition="outside", textfont=dict(size=10))
    fig_rc.update_layout(barmode="group")
    base_layout(fig_rc, "Receita e Custo Médio por AP Instalado (R$)", height=340)
    fig_rc.update_yaxes(tickprefix="R$ ")
    fig_rc.update_traces(textposition="outside", textfont_size=10)
    fig_rc.update_layout(uniformtext_minsize=9, uniformtext_mode="hide",
                          xaxis_type="category")
    st.plotly_chart(fig_rc, use_container_width=True)

    # ── AP Previsto × Instalado × A Instalar ─────────────────────────────────
    st.markdown("---")
    st.markdown("#### 📶 APs: Previsto × Instalado × A Instalar")
    st.caption("Topologia × escolas ativas por circuito RI. Exclui suspensas, impedidas e canceladas.")

    df_aps_raw = carregar_aps_ri()

    if not df_aps_raw.empty:
        df_aps = df_aps_raw.copy()
        if fases_sel: df_aps = df_aps[df_aps['fase'].isin(fases_sel)]
        if ufs_sel:   df_aps = df_aps[df_aps['uf'].isin(ufs_sel)]

        agg_ap = df_aps.groupby('fase').agg(
            n_escolas=('n_inst', 'count'),
            n_inst=('n_inst', 'sum'),
            n_exec=('n_exec', 'sum'),
            ap_prev_total=('ap_prev_total', 'sum'),
            ap_prev_inst=('ap_prev_inst', 'sum'),
            ap_real_inst=('ap_real_inst', 'sum'),
            ap_a_instalar=('ap_a_instalar', 'sum'),
        ).reset_index()
        agg_ap = agg_ap[agg_ap['fase'].isin(FASE_ORDER)].sort_values(
            'fase', key=lambda s: s.map({f: i for i, f in enumerate(FASE_ORDER)}))

        def _fmt(n): return f"{int(n):,}".replace(',','.')

        ka1, ka2, ka3, ka4 = st.columns(4)
        ka1.metric("APs previstos na fase",          _fmt(agg_ap['ap_prev_total'].sum()))
        ka2.metric("APs previstos (escolas inst.)",  _fmt(agg_ap['ap_prev_inst'].sum()))
        ka3.metric("APs reais instalados",           _fmt(agg_ap['ap_real_inst'].sum()))
        ka4.metric("APs ainda a instalar",           _fmt(agg_ap['ap_a_instalar'].sum()))

        labels_ap = agg_ap['fase'].map(lambda f: FASE_LABELS.get(f, f))
        fig_aps = go.Figure()
        fig_aps.add_bar(name="Previsto na fase", x=labels_ap, y=agg_ap['ap_prev_total'],
                        marker_color=SLATE,
                        text=agg_ap['ap_prev_total'].astype(int), textposition='outside',
                        textfont=dict(size=10))
        fig_aps.add_bar(name="Previsto (inst.)", x=labels_ap, y=agg_ap['ap_prev_inst'],
                        marker_color="#8FA8C8",
                        text=agg_ap['ap_prev_inst'].astype(int), textposition='outside',
                        textfont=dict(size=10))
        fig_aps.add_bar(name="Real instalado", x=labels_ap, y=agg_ap['ap_real_inst'],
                        marker_color=ACCENT,
                        text=agg_ap['ap_real_inst'].astype(int), textposition='outside',
                        textfont=dict(size=10))
        fig_aps.add_bar(name="A instalar", x=labels_ap, y=agg_ap['ap_a_instalar'],
                        marker_color=AZUL,
                        text=agg_ap['ap_a_instalar'].astype(int), textposition='outside',
                        textfont=dict(size=10))
        fig_aps.update_layout(barmode='group', xaxis_type='category')
        base_layout(fig_aps, "APs por Fase: Previsto × Real Instalado × A Instalar", height=380)
        st.plotly_chart(fig_aps, use_container_width=True)

        # Tabela por Fase × UF
        agg_uf = df_aps.groupby(['fase', 'uf']).agg(
            n_inst=('n_inst', 'sum'),
            ap_prev_total=('ap_prev_total', 'sum'),
            ap_prev_inst=('ap_prev_inst', 'sum'),
            ap_real_inst=('ap_real_inst', 'sum'),
            ap_a_instalar=('ap_a_instalar', 'sum'),
        ).reset_index()
        st.dataframe(
            agg_uf.rename(columns={
                'fase': 'Fase', 'uf': 'UF', 'n_inst': 'Escolas Inst.',
                'ap_prev_total': 'AP Prev. Fase', 'ap_prev_inst': 'AP Prev. (inst.)',
                'ap_real_inst': 'AP Real Inst.', 'ap_a_instalar': 'A Instalar',
            }).style.format({
                'AP Prev. Fase': '{:,.0f}', 'AP Prev. (inst.)': '{:,.0f}',
                'AP Real Inst.': '{:,.0f}', 'A Instalar': '{:,.0f}',
            }),
            use_container_width=True, hide_index=True, height=350
        )
        st.caption("Previsto fase = todos ativas+a executar (kit_plan) · Previsto inst. = escolas instaladas (kit_plan) · Real = kit_impl ou kit_plan fallback + APs adicionais · A instalar = escolas a executar (kit_plan)")
    else:
        st.info("Dados de APs RI não disponíveis.")

    # ── Consumo de Cabo por Parceiro ──────────────────────────────────────────
    st.markdown("---")
    st.markdown("#### Consumo de Cabo UTP por Parceiro de Instalação (m)")
    df_cabo = carregar_consumo_cabo_parceiro()
    if not df_cabo.empty:
        df_cabo_f = df_cabo[df_cabo['fase'].isin(fases_sel)] if fases_sel else df_cabo
        df_cabo_parc = (
            df_cabo_f.groupby('parceiro')['metros']
            .sum()
            .reset_index()
            .sort_values('metros', ascending=True)
        )
        total_cabo = df_cabo_parc['metros'].sum()
        fig_cabo = go.Figure(go.Bar(
            y=df_cabo_parc['parceiro'],
            x=df_cabo_parc['metros'],
            orientation='h',
            marker_color=TEAL,
            text=df_cabo_parc['metros'].apply(lambda v: f"{v:,.0f} m".replace(",", ".")),
            textposition='outside',
            textfont=dict(size=10, family="Segoe UI"),
        ))
        base_layout(
            fig_cabo,
            f"Cabo UTP Consumido por Parceiro — Total {total_cabo:,.0f} m".replace(",", "."),
            height=max(300, len(df_cabo_parc) * 44),
            showlegend=False,
        )
        fig_cabo.update_xaxes(ticksuffix=" m", showgrid=True, gridcolor="#f0f4f8")
        fig_cabo.update_yaxes(showgrid=False, showline=False)
        fig_cabo.add_annotation(
            text="ATTEND = HT2 = AXIONTECH · IUH! NORDESTE = INOVASERVICE = NUHDIGITAL · Fonte: execucao_itens (itens CABO)",
            xref="paper", yref="paper", x=1, y=-0.08,
            showarrow=False, font=dict(size=9, color=SLATE), xanchor="right",
        )
        st.plotly_chart(fig_cabo, use_container_width=True)
    else:
        st.info("Sem dados de consumo de cabo registrados.")

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 4 — LOGÍSTICA
# ═══════════════════════════════════════════════════════════════════════════════
with tab_log:
    col_g, col_h = st.columns(2)

    # ── Contratações de transporte ────────────────────────────────────────────
    with col_g:
        df_tr = (
            pd.DataFrame(list(TRANSPORTES.items()), columns=["Transportadora", "Contratações"])
            .sort_values("Contratações")
        )
        total_tr = df_tr["Contratações"].sum()
        cores_tr = [TEAL if v >= 10 else (ACCENT if v >= 4 else SLATE)
                    for v in df_tr["Contratações"]]
        fig_tr = go.Figure(go.Bar(
            y=df_tr["Transportadora"],
            x=df_tr["Contratações"],
            orientation="h",
            marker_color=cores_tr,
            text=df_tr["Contratações"].astype(int),
            textposition="outside",
            textfont=dict(size=10),
        ))
        base_layout(fig_tr,
                    f"Contratações de Transporte por Transportadora 2026 (Total: {total_tr})",
                    height=420, showlegend=False)
        fig_tr.update_xaxes(showgrid=True)
        fig_tr.update_yaxes(showgrid=False)
        fig_tr.add_annotation(
            text="Fonte: TABELA FINANCEIRA · 17/08/2026",
            xref="paper", yref="paper", x=1, y=-0.08,
            showarrow=False, font=dict(size=9, color=SLATE), xanchor="right",
        )
        st.plotly_chart(fig_tr, use_container_width=True)

    # ── Valor por transportadora ──────────────────────────────────────────────
    with col_h:
        VALORES_TR = {
            "FLEX CARGO LTDA ME":           232_011,
            "EAGLE SOLUÇÕES LOGÍSTICAS":     67_054,
            "LOGGO SOLUÇÕES LOGÍSTICAS":     55_502,
            "FLEX CARGO LTDA":              39_698,
            "BRASPRESS TRANSPORTES":         12_407,
            "A. R. T. TÁXI AÉREO":          23_000,
            "BRINGER DO BRASIL":             1_276,
            "L4B LOGÍSTICA LTDA":              226,
            "GUERINO SEISCENTO":               130,
            "UNIAO TRANSPORTE DE ENCOM.":    1_850,
            "VITA AIR CARGO":                    0,
            "RODOVIÁRIO CAMILO DOS SANTOS":    428,
        }
        df_vtr = (
            pd.DataFrame(list(VALORES_TR.items()), columns=["Transportadora", "Valor"])
            .sort_values("Valor")
        )
        fig_vtr = go.Figure(go.Bar(
            y=df_vtr["Transportadora"],
            x=df_vtr["Valor"],
            orientation="h",
            marker_color=TEAL,
            text=[brl(v) for v in df_vtr["Valor"]],
            textposition="outside",
            textfont=dict(size=9),
        ))
        base_layout(fig_vtr, f"Valor Total por Transportadora 2026 (R$ {433_582:,.0f})".replace(",", "."),
                    height=420, showlegend=False)
        fig_vtr.update_xaxes(tickprefix="R$ ", tickformat=".0f")
        fig_vtr.update_yaxes(showgrid=False)
        st.plotly_chart(fig_vtr, use_container_width=True)

    # ── Custo RE Instaladas 24M por fase (da tabela) ──────────────────────────
    st.markdown("---")
    st.markdown("#### Síntese financeira de RE em 24 meses")

    fin_re = (
        df[df["rec_mens_re_24m"] > 0]
        .groupby("fase")
        .agg(
            receita_24m=("rec_mens_re_24m", "sum"),
            custo_24m=("custo_24m_re_real", "sum"),
            custo_orc=("custo_24m_re_orc", "sum"),
            escolas=("inep", "count"),
        )
        .reset_index()
        .sort_values("fase")
    )
    fin_re["margem_24m"] = fin_re["receita_24m"] - fin_re["custo_24m"]
    fin_re["label"] = fin_re["fase"].map(lambda f: FASE_LABELS.get(f, f))

    if not fin_re.empty:
        fc1, fc2, fc3 = st.columns(3)
        fig_r24 = go.Figure()
        fig_r24.add_bar(name="Receita 24M", x=fin_re["label"], y=fin_re["receita_24m"],
                        marker_color=ACCENT)
        fig_r24.add_bar(name="Custo Real 24M", x=fin_re["label"], y=fin_re["custo_24m"],
                        marker_color=TEAL)
        fig_r24.add_bar(name="Custo Orç. 24M", x=fin_re["label"], y=fin_re["custo_orc"],
                        marker_color=SLATE)
        fig_r24.update_layout(barmode="group")
        base_layout(fig_r24, "Receita × Custo de RE 24 Meses (R$)", height=320)
        fig_r24.update_yaxes(tickformat=".2s", tickprefix="R$ ")
        st.plotly_chart(fig_r24, use_container_width=True)

# ═══════════════════════════════════════════════════════════════════════════════
# TAB 2 — continuação: ANÁLISE DE REDUÇÃO DE CUSTOS RE
# ═══════════════════════════════════════════════════════════════════════════════
with tab_re:
    st.markdown("---")
    st.markdown("### 📊 Análise de Custos de Mensalidade RE — GERAL COMPRA 4.2")
    st.caption("Base: Custo Mensalidade Real (Coluna T) · Fase 4.2 · Fonte: PLANILHA GERAL DE COMPRAS")

    df_re = carregar_dados_re_supabase()

    if df_re.empty:
        st.warning("Planilha GERAL COMPRA 4.2 não encontrada ou sem dados.")
    else:
        # ── Filtros específicos da análise RE ─────────────────────────────────
        with st.expander("🔽 Filtros da análise", expanded=True):
            fa1, fa2, fa3, fa4 = st.columns(4)
            with fa1:
                ufs_re_disp = sorted(df_re["uf"].unique())
                ufs_re_sel  = st.multiselect("UF", ufs_re_disp, default=ufs_re_disp, key="re_uf")
            with fa2:
                clfs_disp = sorted(df_re[df_re["classificacao"] != ""]["classificacao"].unique())
                clfs_sel  = st.multiselect("Classificação", clfs_disp, default=clfs_disp, key="re_clf")
            with fa3:
                locs_disp = sorted(df_re["localizacao"].unique())
                locs_sel  = st.multiselect("Localização", locs_disp, default=locs_disp, key="re_loc")
            with fa4:
                VEL_ORDER = ["≤50 Mbps", "51-100 Mbps", "101-200 Mbps", "201-500 Mbps", ">500 Mbps"]
                faixas_disp = [v for v in VEL_ORDER if v in df_re["vel_faixa"].unique()]
                faixas_sel  = st.multiselect("Faixa de Velocidade", faixas_disp, default=faixas_disp, key="re_vel")

        df_rf = df_re[
            df_re["uf"].isin(ufs_re_sel) &
            df_re["classificacao"].isin(clfs_sel) &
            df_re["localizacao"].isin(locs_sel) &
            df_re["vel_faixa"].isin(faixas_sel)
        ].copy()

        total_linhas = len(df_rf)
        media_geral  = df_rf["mensalidade"].mean() if total_linhas > 0 else 0
        mediana_geral = df_rf["mensalidade"].median() if total_linhas > 0 else 0

        kre1, kre2, kre3, kre4 = st.columns(4)
        kre1.metric("Contratos selecionados", f"{total_linhas:,}".replace(",", "."))
        kre2.metric("Mensalidade Média", brl(media_geral))
        kre3.metric("Mensalidade Mediana", brl(mediana_geral))
        kre4.metric("Custo Total 24M", brl(df_rf["custo_24m"].sum(), milhoes=True))

        st.markdown("---")

        # ── ROW 1: Média por UF + Média por Classificação ────────────────────
        r1c1, r1c2 = st.columns(2)

        with r1c1:
            df_uf = (
                df_rf.groupby("uf")
                .agg(media=("mensalidade", "mean"), count=("mensalidade", "count"))
                .reset_index()
                .sort_values("media", ascending=True)
            )
            fig_uf = go.Figure(go.Bar(
                y=df_uf["uf"],
                x=df_uf["media"],
                orientation="h",
                marker_color=[
                    ROJO if v > media_geral * 1.1 else (VERDE if v < media_geral * 0.9 else TEAL)
                    for v in df_uf["media"]
                ],
                text=[f"R$ {v:,.0f}  ({n} escolas)".replace(",", ".") for v, n in zip(df_uf["media"], df_uf["count"])],
                textposition="outside",
                textfont=dict(size=9),
            ))
            fig_uf.add_vline(x=media_geral, line_dash="dash", line_color=SLATE,
                             annotation_text=f"Média geral: {brl(media_geral)}",
                             annotation_position="top right",
                             annotation_font_size=9)
            base_layout(fig_uf, "Mensalidade Média por UF (R$)", height=max(380, len(df_uf)*24+60), showlegend=False)
            fig_uf.update_xaxes(tickprefix="R$ ", showgrid=True)
            fig_uf.update_yaxes(showgrid=False)
            st.plotly_chart(fig_uf, use_container_width=True)

        with r1c2:
            df_clf = (
                df_rf[df_rf["classificacao"] != ""]
                .groupby("classificacao")
                .agg(media=("mensalidade", "mean"), count=("mensalidade", "count"))
                .reset_index()
                .sort_values("media", ascending=False)
            )
            CORES_CLF = {"Broker": TEAL, "Provedor": ACCENT, "Operadora": AZUL}
            fig_clf = go.Figure(go.Bar(
                x=df_clf["classificacao"],
                y=df_clf["media"],
                marker_color=[CORES_CLF.get(c, SLATE) for c in df_clf["classificacao"]],
                text=[f"R$ {v:,.0f}<br>({n} contratos)".replace(",", ".") for v, n in zip(df_clf["media"], df_clf["count"])],
                textposition="outside",
                textfont=dict(size=11),
            ))
            fig_clf.add_hline(y=media_geral, line_dash="dash", line_color=SLATE,
                              annotation_text=f"Média geral: {brl(media_geral)}",
                              annotation_position="top right", annotation_font_size=9)
            base_layout(fig_clf, "Mensalidade Média por Classificação do Fornecedor (R$)",
                        height=380, showlegend=False)
            fig_clf.update_yaxes(tickprefix="R$ ")
            st.plotly_chart(fig_clf, use_container_width=True)

        # ── ROW 1b: Mensalidade por Fase × Classificação + Mix por Fase ────────
        st.markdown("---")
        rb1, rb2 = st.columns(2)

        with rb1:
            FASE_ORDER_RE = ["4.1", "4.2", "5.0"]
            # Exclui escolas canceladas/impedidas/suspensas/em reforma
            df_rf_ativo = df_rf[~df_rf["status_re"].apply(_status_re_excluido)].copy()

            df_fase_clf = (
                df_rf_ativo[df_rf_ativo["classificacao"].isin(["Broker", "Provedor", "Operadora"]) &
                            df_rf_ativo["fase"].notna() & (df_rf_ativo["fase"] != "")]
                .groupby(["fase", "classificacao"])
                .agg(media=("mensalidade", "mean"), count=("mensalidade", "count"))
                .reset_index()
            )
            df_fase_clf = df_fase_clf[df_fase_clf["fase"].isin(FASE_ORDER_RE)]
            df_fase_clf["fase_label"] = "Fase " + df_fase_clf["fase"]

            # Média geral por fase (todas as classificações, escolas ativas)
            df_media_fase = (
                df_rf_ativo[df_rf_ativo["fase"].isin(FASE_ORDER_RE) &
                            df_rf_ativo["fase"].notna() & (df_rf_ativo["fase"] != "")]
                .groupby("fase")["mensalidade"].mean()
                .reset_index()
                .rename(columns={"mensalidade": "media_geral"})
            )
            df_media_fase["fase_label"] = "Fase " + df_media_fase["fase"]

            fig_fase_clf = go.Figure()
            for cls, cor in [("Broker", TEAL), ("Provedor", ACCENT), ("Operadora", AZUL)]:
                sub = df_fase_clf[df_fase_clf["classificacao"] == cls].sort_values("fase")
                if sub.empty:
                    continue
                fig_fase_clf.add_bar(
                    name=cls,
                    x=sub["fase_label"],
                    y=sub["media"],
                    marker_color=cor,
                    text=[f"R$ {v:,.0f}".replace(",", ".") for v in sub["media"]],
                    textposition="outside",
                    textfont=dict(size=10),
                )
            # Linha de média geral por fase
            if not df_media_fase.empty:
                fig_fase_clf.add_scatter(
                    name="Média geral",
                    x=df_media_fase["fase_label"],
                    y=df_media_fase["media_geral"],
                    mode="lines+markers+text",
                    line=dict(color=SLATE, width=2.5, dash="dot"),
                    marker=dict(size=10, color=SLATE, symbol="diamond",
                                line=dict(width=2, color="white")),
                    text=[f"R$ {v:,.0f}".replace(",", ".") for v in df_media_fase["media_geral"]],
                    textposition="top center",
                    textfont=dict(size=10, color=SLATE),
                )
            fig_fase_clf.update_layout(barmode="group")
            base_layout(fig_fase_clf, "Mensalidade Média por Fase × Classificação (R$)", height=400)
            fig_fase_clf.update_yaxes(tickprefix="R$ ")
            st.plotly_chart(fig_fase_clf, use_container_width=True)

        with rb2:
            df_mix_fase = (
                df_rf_ativo[df_rf_ativo["classificacao"].isin(["Broker", "Provedor", "Operadora"]) &
                            df_rf_ativo["fase"].notna() & (df_rf_ativo["fase"] != "")]
                .groupby(["fase", "classificacao"])
                .size()
                .reset_index(name="qtd")
            )
            df_mix_fase = df_mix_fase[df_mix_fase["fase"].isin(FASE_ORDER_RE)]
            totais_fase = df_mix_fase.groupby("fase")["qtd"].transform("sum")
            df_mix_fase["pct"] = (df_mix_fase["qtd"] / totais_fase * 100).round(1)
            df_mix_fase["fase_label"] = "Fase " + df_mix_fase["fase"]

            fig_mix_fase = go.Figure()
            for cls, cor in [("Broker", TEAL), ("Provedor", ACCENT), ("Operadora", AZUL)]:
                sub = df_mix_fase[df_mix_fase["classificacao"] == cls].sort_values("fase")
                if sub.empty:
                    continue
                fig_mix_fase.add_bar(
                    name=cls,
                    x=sub["fase_label"],
                    y=sub["pct"],
                    marker_color=cor,
                    text=[f"{p:.0f}%<br>({n:,})".replace(",", ".") for p, n in
                          zip(sub["pct"], sub["qtd"])],
                    textposition="inside",
                    textfont=dict(color="white", size=10),
                )
            fig_mix_fase.update_layout(barmode="stack")
            base_layout(fig_mix_fase, "Mix Contratado por Fase: Qtd e % (Broker / Provedor / Operadora)",
                        height=380)
            fig_mix_fase.update_yaxes(range=[0, 105], ticksuffix="%", showgrid=True)
            st.plotly_chart(fig_mix_fase, use_container_width=True)

        # ── ROW 2: Média por Velocidade + Média por Localização ───────────────
        r2c1, r2c2 = st.columns(2)

        with r2c1:
            df_vel = (
                df_rf.groupby("vel_faixa")
                .agg(media=("mensalidade", "mean"), count=("mensalidade", "count"),
                     mediana=("mensalidade", "median"))
                .reset_index()
            )
            df_vel["ordem"] = df_vel["vel_faixa"].map(
                {v: i for i, v in enumerate(VEL_ORDER)})
            df_vel = df_vel.sort_values("ordem")

            fig_vel = go.Figure()
            fig_vel.add_bar(
                name="Média",
                x=df_vel["vel_faixa"],
                y=df_vel["media"],
                marker_color=TEAL,
                text=[f"R$ {v:,.0f}".replace(",", ".") for v in df_vel["media"]],
                textposition="outside",
                textfont=dict(size=10),
            )
            fig_vel.add_scatter(
                name="Mediana",
                x=df_vel["vel_faixa"],
                y=df_vel["mediana"],
                mode="markers+lines",
                marker=dict(size=10, color=ACCENT, line=dict(width=2, color="white")),
                line=dict(color=ACCENT, width=2, dash="dot"),
            )
            # Anotação com nº de contratos
            for _, row_v in df_vel.iterrows():
                fig_vel.add_annotation(
                    x=row_v["vel_faixa"], y=0,
                    text=f"{row_v['count']} contratos",
                    showarrow=False,
                    font=dict(size=8, color=SLATE),
                    yshift=-18, xanchor="center",
                )
            base_layout(fig_vel, "Mensalidade Média e Mediana por Faixa de Velocidade (R$)", height=380)
            fig_vel.update_yaxes(tickprefix="R$ ")
            st.plotly_chart(fig_vel, use_container_width=True)

        with r2c2:
            df_loc = (
                df_rf[df_rf["localizacao"].isin(["RURAL", "URBANA"])]
                .groupby("localizacao")
                .agg(media=("mensalidade", "mean"), count=("mensalidade", "count"),
                     total_24m=("custo_24m", "sum"))
                .reset_index()
            )
            CORES_LOC = {"RURAL": "#D97706", "URBANA": AZUL}
            fig_loc = go.Figure(go.Bar(
                x=df_loc["localizacao"],
                y=df_loc["media"],
                marker_color=[CORES_LOC.get(l, SLATE) for l in df_loc["localizacao"]],
                text=[f"R$ {v:,.0f}<br>({n} escolas)".replace(",", ".") for v, n in zip(df_loc["media"], df_loc["count"])],
                textposition="outside",
                textfont=dict(size=12),
            ))
            if len(df_loc) == 2:
                v_rural = df_loc[df_loc["localizacao"] == "RURAL"]["media"].values
                v_urban = df_loc[df_loc["localizacao"] == "URBANA"]["media"].values
                if len(v_rural) and len(v_urban):
                    premium = (v_rural[0] - v_urban[0]) / v_urban[0] * 100
                    fig_loc.add_annotation(
                        text=f"Premium Rural: +{premium:.1f}%" if premium > 0 else f"Rural: {premium:.1f}% vs Urbana",
                        xref="paper", yref="paper", x=0.5, y=1.12,
                        showarrow=False,
                        font=dict(size=12, color="#D97706" if premium > 0 else VERDE, family="Segoe UI"),
                        xanchor="center",
                    )
            base_layout(fig_loc, "Mensalidade Média por Localização (R$)", height=380, showlegend=False)
            fig_loc.update_yaxes(tickprefix="R$ ")
            st.plotly_chart(fig_loc, use_container_width=True)

        # ── ROW 3: Cruzamento Velocidade × Localização (premium rural por banda) ──
        st.markdown("#### Custo médio por banda e localização — rural vs. urbana")
        st.caption("Mostra se o alegado sobre-custo rural é consistente em todas as velocidades.")

        df_cross = (
            df_rf[df_rf["localizacao"].isin(["RURAL", "URBANA"])]
            .groupby(["vel_faixa", "localizacao"])
            .agg(media=("mensalidade", "mean"), count=("mensalidade", "count"))
            .reset_index()
        )
        df_cross["ordem"] = df_cross["vel_faixa"].map({v: i for i, v in enumerate(VEL_ORDER)})
        df_cross = df_cross.sort_values("ordem")

        fig_cross = go.Figure()
        for loc, cor in [("RURAL", "#D97706"), ("URBANA", AZUL)]:
            sub = df_cross[df_cross["localizacao"] == loc]
            fig_cross.add_bar(
                name=loc.title(),
                x=sub["vel_faixa"],
                y=sub["media"],
                marker_color=cor,
                text=[f"R$ {v:,.0f}".replace(",", ".") for v in sub["media"]],
                textposition="outside",
                textfont=dict(size=9),
            )
        fig_cross.update_layout(barmode="group")
        base_layout(fig_cross, "Mensalidade Média: Rural vs. Urbana por Faixa de Velocidade", height=360)
        fig_cross.update_yaxes(tickprefix="R$ ")
        st.plotly_chart(fig_cross, use_container_width=True)

        # ── ROW 4: Custo por Classificação × Velocidade (barras) + linhas Urbano/Rural ──
        st.markdown("#### Custo médio por fornecedor × velocidade")
        st.caption("Barras = média geral · Linhas = média Urbana e Rural por classificação")

        df_clf_vel_base = df_rf[df_rf["classificacao"] != ""].copy()
        df_clf_vel = (
            df_clf_vel_base
            .groupby(["vel_faixa", "classificacao"])
            .agg(media=("mensalidade", "mean"), count=("mensalidade", "count"))
            .reset_index()
        )
        df_clf_vel["ordem"] = df_clf_vel["vel_faixa"].map({v: i for i, v in enumerate(VEL_ORDER)})
        df_clf_vel = df_clf_vel.sort_values("ordem")

        # Médias por classificação × velocidade × localização (para as linhas)
        df_clf_vel_loc = (
            df_clf_vel_base[df_clf_vel_base["localizacao"].isin(["RURAL", "URBANA"])]
            .groupby(["vel_faixa", "classificacao", "localizacao"])
            .agg(media=("mensalidade", "mean"))
            .reset_index()
        )
        df_clf_vel_loc["ordem"] = df_clf_vel_loc["vel_faixa"].map({v: i for i, v in enumerate(VEL_ORDER)})
        df_clf_vel_loc = df_clf_vel_loc.sort_values(["classificacao", "ordem"])

        CORES_CLF_CV = {"Broker": TEAL, "Provedor": ACCENT, "Operadora": AZUL}
        DASH_LOC = {"URBANA": "dash", "RURAL": "dot"}
        MARKER_LOC = {"URBANA": "circle", "RURAL": "diamond"}

        fig_cv = go.Figure()

        # Barras (média geral por classificação × velocidade)
        for cls, cor in [("Broker", TEAL), ("Provedor", ACCENT), ("Operadora", AZUL)]:
            sub = df_clf_vel[df_clf_vel["classificacao"] == cls]
            if not sub.empty:
                fig_cv.add_bar(
                    name=cls,
                    x=sub["vel_faixa"],
                    y=sub["media"],
                    marker_color=cor,
                    opacity=0.75,
                    text=[f"R$ {v:,.0f}".replace(",", ".") for v in sub["media"]],
                    textposition="outside",
                    textfont=dict(size=9),
                    legendgroup=cls,
                )

        # Linhas (Urbana e Rural) por classificação
        for cls, cor in [("Broker", TEAL), ("Provedor", ACCENT), ("Operadora", AZUL)]:
            for loc in ["URBANA", "RURAL"]:
                sub = df_clf_vel_loc[
                    (df_clf_vel_loc["classificacao"] == cls) &
                    (df_clf_vel_loc["localizacao"] == loc)
                ].sort_values("ordem")
                if sub.empty:
                    continue
                fig_cv.add_scatter(
                    name=f"{cls} {loc.title()}",
                    x=sub["vel_faixa"],
                    y=sub["media"],
                    mode="lines+markers",
                    line=dict(color=cor, width=2, dash=DASH_LOC[loc]),
                    marker=dict(symbol=MARKER_LOC[loc], size=9, color=cor,
                                line=dict(width=1.5, color="white")),
                    legendgroup=cls,
                    showlegend=True,
                )

        fig_cv.update_layout(barmode="group")
        base_layout(fig_cv, "Mensalidade Média por Classificação × Faixa de Velocidade", height=420)
        fig_cv.update_yaxes(tickprefix="R$ ")
        fig_cv.update_layout(legend=dict(
            orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1,
            font=dict(size=9),
        ))
        st.plotly_chart(fig_cv, use_container_width=True)

        # ── Exportar dados detalhados ──────────────────────────────────────────
        st.markdown("---")
        st.markdown("**Exportar dados filtrados:**")

        df_export = df_rf[["fase","uf","municipio","velocidade","vel_faixa","classificacao",
                            "fornecedor","mensalidade","instalacao","custo_24m","localizacao"]].copy()
        df_export.columns = ["Fase","UF","Município","Velocidade (Mbps)","Faixa Velocidade",
                              "Classificação","Fornecedor","Mensalidade Real (R$)",
                              "Instalação Real (R$)","Custo 24M (R$)","Localização"]

        csv_re = df_export.to_csv(index=False).encode("utf-8")
        st.download_button(
            "⬇️ Exportar análise de custos RE (.csv)",
            data=csv_re,
            file_name="analise_custos_RE_mensalidade.csv",
            mime="text/csv",
            use_container_width=True,
        )
