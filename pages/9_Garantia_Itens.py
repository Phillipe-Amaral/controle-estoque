import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
import streamlit as st
import pandas as pd
from datetime import date
from supabase import create_client
from utils.tema_iuh import aplicar_tema, sidebar_logo, page_header

st.set_page_config(page_title="Garantia de Itens | IUH Digital", page_icon="🔧", layout="wide")
aplicar_tema()

SUPABASE_URL = st.secrets["SUPABASE_URL"]
SUPABASE_KEY = st.secrets["SUPABASE_KEY"]

STATUS_REPARO_OPT = ['Reparado', 'Continua com defeito', 'Garantia não aceita']
COR_STATUS = {
    'Aberto':    '🔴',
    'Em Reparo': '🟡',
    'Concluído': '🟢',
}

@st.cache_resource
def get_sb():
    return create_client(SUPABASE_URL, SUPABASE_KEY)

@st.cache_data(ttl=120)
def load_itens():
    r = get_sb().table('itens').select('id,nome,fabricante').order('nome').execute()
    return r.data or []

@st.cache_data(ttl=300)
def load_parceiros():
    r = get_sb().table('parceiros').select('nome').order('nome').execute()
    return [p['nome'] for p in (r.data or [])]

@st.cache_data(ttl=60)
def load_garantias():
    r = get_sb().table('garantia_itens').select('*').order('created_at', desc=True).execute()
    return pd.DataFrame(r.data or [])

def _reload():
    load_garantias.clear()
    st.rerun()

# ─────────────────────────────────────────────────────────────────────────────
sidebar_logo()
page_header("🔧 Garantia de Itens", "Gestão de materiais com defeito para reparo e garantia")

with st.sidebar:
    st.markdown("---")
    if st.button("🔄 Atualizar dados", use_container_width=True):
        load_garantias.clear()
        st.rerun()
    st.markdown("---")
    visao = st.radio("Visão", ["📋 Painel Geral", "➕ Novo Item com Defeito",
                               "🚚 Gestão Logística"])

sb = get_sb()
itens_list   = load_itens()
parc_list    = load_parceiros()
itens_nomes  = [f"{i['nome']} — {i['fabricante']}" for i in itens_list]
itens_map    = {f"{i['nome']} — {i['fabricante']}": i for i in itens_list}

df = load_garantias()

# ═════════════════════════════════════════════════════════════════════════════
# PAINEL GERAL
# ═════════════════════════════════════════════════════════════════════════════
if visao == "📋 Painel Geral":
    if df.empty:
        st.info("Nenhum item cadastrado ainda. Use '➕ Novo Item com Defeito' para registrar.")
        st.stop()

    # KPIs
    n_aberto   = int((df['status_processo'] == 'Aberto').sum())   if 'status_processo' in df.columns else 0
    n_reparo   = int((df['status_processo'] == 'Em Reparo').sum()) if 'status_processo' in df.columns else 0
    n_conc     = int((df['status_processo'] == 'Concluído').sum()) if 'status_processo' in df.columns else 0

    c1, c2, c3 = st.columns(3)
    c1.metric("🔴 Em Aberto",  n_aberto)
    c2.metric("🟡 Em Reparo",  n_reparo)
    c3.metric("🟢 Concluídos", n_conc)

    # Filtros
    with st.expander("Filtros", expanded=False):
        f_status = st.multiselect("Status", ['Aberto','Em Reparo','Concluído'],
                                  default=['Aberto','Em Reparo'])
        f_parc   = st.multiselect("Parceiro", sorted(df['parceiro'].dropna().unique()) if 'parceiro' in df.columns else [])
        f_fab    = st.multiselect("Fabricante", sorted(df['fabricante'].dropna().unique()) if 'fabricante' in df.columns else [])

    df_f = df.copy()
    if f_status and 'status_processo' in df_f.columns:
        df_f = df_f[df_f['status_processo'].isin(f_status)]
    if f_parc and 'parceiro' in df_f.columns:
        df_f = df_f[df_f['parceiro'].isin(f_parc)]
    if f_fab and 'fabricante' in df_f.columns:
        df_f = df_f[df_f['fabricante'].isin(f_fab)]

    # Exibição
    show_cols = ['id','status_processo','parceiro','item_nome','fabricante',
                 'serial_number','defeito','endereco_coleta','inep',
                 'os_reparo','data_envio','data_retorno','status_reparo']
    show_cols = [c for c in show_cols if c in df_f.columns]

    rename = {
        'id':'#','status_processo':'Status','parceiro':'Parceiro','item_nome':'Item',
        'fabricante':'Fabricante','serial_number':'Serial','defeito':'Defeito',
        'endereco_coleta':'Endereço Coleta','inep':'INEP',
        'os_reparo':'OS Reparo','data_envio':'Dt. Envio',
        'data_retorno':'Dt. Retorno','status_reparo':'Resultado'
    }

    def _cs(v):
        s = str(v)
        if s == 'Aberto':    return 'background-color:#ffe0e0'
        if s == 'Em Reparo': return 'background-color:#fff8cc'
        if s == 'Concluído': return 'background-color:#e0ffe0'
        return ''

    st.dataframe(
        df_f[show_cols].rename(columns=rename)
        .style.map(_cs, subset=['Status']),
        use_container_width=True, hide_index=True, height=500
    )

    st.download_button("⬇️ Exportar (.csv)",
        data=df_f[show_cols].rename(columns=rename).to_csv(index=False).encode('utf-8'),
        file_name="garantia_itens.csv", mime='text/csv')

# ═════════════════════════════════════════════════════════════════════════════
# NOVO ITEM COM DEFEITO
# ═════════════════════════════════════════════════════════════════════════════
elif visao == "➕ Novo Item com Defeito":
    st.markdown("### Registrar Item com Defeito")
    st.caption("Preencha as informações do equipamento. A equipe de logística completará os dados de envio.")

    with st.form("form_novo_defeito", clear_on_submit=True):
        c1, c2 = st.columns(2)
        with c1:
            parceiro = st.selectbox("Parceiro *", [""] + parc_list)
            item_sel = st.selectbox("Item *", [""] + itens_nomes,
                                    help="Selecione o equipamento com defeito")
            serial   = st.text_input("Serial Number",
                                     help="Informe o serial number do equipamento")
        with c2:
            inep     = st.text_input("INEP (opcional)", placeholder="Ex.: 33062455")
            endereco = st.text_area("Endereço de Coleta *",
                                    help="Endereço completo onde o item deve ser recolhido",
                                    height=100)

        defeito = st.text_area("Descrição do Defeito *",
                               help="Descreva com detalhes: equipamento travado, queimado, não aceita configuração, avaria física etc.",
                               height=120, placeholder="Ex.: Equipamento travado, não responde ao ping após reinicialização...")

        sub = st.form_submit_button("✅ Registrar Item com Defeito", type="primary",
                                    use_container_width=True)

    if sub:
        erros = []
        if not parceiro:   erros.append("Parceiro obrigatório")
        if not item_sel:   erros.append("Item obrigatório")
        if not endereco.strip(): erros.append("Endereço de coleta obrigatório")
        if not defeito.strip():  erros.append("Descrição do defeito obrigatória")

        if erros:
            for e in erros: st.error(e)
        else:
            item_obj  = itens_map.get(item_sel, {})
            payload = {
                'parceiro':        parceiro,
                'item_nome':       item_obj.get('nome', item_sel),
                'item_id':         item_obj.get('id'),
                'fabricante':      item_obj.get('fabricante', ''),
                'serial_number':   serial.strip() or None,
                'defeito':         defeito.strip(),
                'endereco_coleta': endereco.strip(),
                'inep':            inep.strip() or None,
            }
            try:
                sb.table('garantia_itens').insert(payload).execute()
                st.success("✅ Item registrado com sucesso! A logística será notificada.")
                _reload()
            except Exception as e:
                st.error(f"Erro ao salvar: {e}")

# ═════════════════════════════════════════════════════════════════════════════
# GESTÃO LOGÍSTICA
# ═════════════════════════════════════════════════════════════════════════════
elif visao == "🚚 Gestão Logística":
    st.markdown("### Gestão de Envio e Retorno")
    st.caption("Preencha os dados logísticos para cada item. O status muda para 'Concluído' ao informar a data de retorno.")

    if df.empty:
        st.info("Nenhum item cadastrado.")
        st.stop()

    # Filtrar somente abertos e em reparo por padrão
    df_log = df[df['status_processo'].isin(['Aberto','Em Reparo'])].copy() if 'status_processo' in df.columns else df.copy()

    mostrar_conc = st.checkbox("Mostrar concluídos também", value=False)
    if mostrar_conc:
        df_log = df.copy()

    if df_log.empty:
        st.success("🎉 Nenhum item pendente!")
        st.stop()

    # Selecionar item para editar
    opt_ids = df_log['id'].tolist()
    opt_labels = [
        f"#{r['id']} — {r.get('item_nome','')} | {r.get('parceiro','')} | S/N: {r.get('serial_number','—')} | {r.get('status_processo','')}"
        for _, r in df_log.iterrows()
    ]
    sel_idx = st.selectbox("Selecionar item", range(len(opt_ids)), format_func=lambda i: opt_labels[i])
    row = df_log.iloc[sel_idx]
    rid = int(row['id'])

    st.markdown(f"""
    **Item:** {row.get('item_nome','—')} — {row.get('fabricante','—')}
    **Parceiro:** {row.get('parceiro','—')} | **Serial:** {row.get('serial_number','—')}
    **Defeito:** {row.get('defeito','—')}
    **Endereço Coleta:** {row.get('endereco_coleta','—')}
    **INEP:** {row.get('inep','—')}
    """)
    st.markdown("---")

    with st.form(f"form_log_{rid}"):
        c1, c2 = st.columns(2)
        with c1:
            end_env   = st.text_input("Endereço de Envio para Reparo",
                                      value=row.get('endereco_envio') or '')
            os_rep    = st.text_input("OS de Reparo",
                                      value=row.get('os_reparo') or '')
            resp      = st.text_input("Responsável pela OS",
                                      value=row.get('responsavel') or '')
        with c2:
            nf_env    = st.text_input("NF de Envio (opcional)",
                                      value=row.get('nf_envio') or '')
            dt_env_v  = row.get('data_envio')
            dt_env    = st.date_input("Data de Envio",
                                      value=date.fromisoformat(dt_env_v) if dt_env_v else None)
            dt_ret_v  = row.get('data_retorno')
            dt_ret    = st.date_input("Data de Retorno (conclui o processo)",
                                      value=date.fromisoformat(dt_ret_v) if dt_ret_v else None)

        st_rep_opts = [''] + STATUS_REPARO_OPT
        cur_st = row.get('status_reparo') or ''
        st_rep_idx = st_rep_opts.index(cur_st) if cur_st in st_rep_opts else 0
        status_rep = st.selectbox("Resultado do Reparo", st_rep_opts, index=st_rep_idx)

        salvar = st.form_submit_button("💾 Salvar dados logísticos", type="primary",
                                       use_container_width=True)

    if salvar:
        payload = {
            'endereco_envio': end_env.strip() or None,
            'os_reparo':      os_rep.strip() or None,
            'responsavel':    resp.strip() or None,
            'nf_envio':       nf_env.strip() or None,
            'data_envio':     dt_env.isoformat() if dt_env else None,
            'data_retorno':   dt_ret.isoformat() if dt_ret else None,
            'status_reparo':  status_rep or None,
        }
        try:
            sb.table('garantia_itens').update(payload).eq('id', rid).execute()
            st.success("✅ Dados atualizados!")
            _reload()
        except Exception as e:
            st.error(f"Erro: {e}")
