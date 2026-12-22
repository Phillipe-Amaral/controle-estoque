import streamlit as st
from supabase import create_client
import pandas as pd
from datetime import date
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
from utils.tema_iuh import aplicar_tema, sidebar_logo, page_header

st.set_page_config(page_title="Transferências", page_icon="🔄", layout="wide")
aplicar_tema()
from utils.auth import requer_login
requer_login("Transferencias")
sidebar_logo("Transferências")

SUPABASE_URL = st.secrets["SUPABASE_URL"]
SUPABASE_KEY = st.secrets["SUPABASE_KEY"]

@st.cache_resource
def get_client():
    return create_client(SUPABASE_URL, SUPABASE_KEY)

sb = get_client()

BASE_UFS = {"AC","AL","AM","AP","BA","CE","DF","ES","GO","MA","MG","MS","MT",
            "PA","PB","PE","PI","PR","RJ","RN","RO","RR","RS","SC","SE","SP","TO"}

FASES = ["4.1", "4.2", "4.2 ADICIONAL", "5.0", "TELEBRAS", "SATÉLITE"]

# ── Helpers ───────────────────────────────────────────────────────────────────
@st.cache_data(ttl=30)
def carregar_parceiros():
    r = sb.table("parceiros").select("id, nome").order("nome").execute()
    return {p["nome"]: p["id"] for p in r.data}

@st.cache_data(ttl=30)
def carregar_itens():
    r = sb.table("itens").select("id, nome, fabricante").order("nome").execute()
    return r.data

@st.cache_data(ttl=600)
def carregar_ufs_disponiveis():
    rows, offset = [], 0
    while True:
        r = sb.table("execucoes").select("uf").range(offset, offset + 999).execute()
        rows.extend(r.data)
        if len(r.data) < 1000: break
        offset += 1000
    ufs_exec = {(row.get("uf") or "").strip().upper() for row in rows if row.get("uf")}
    return sorted(BASE_UFS | ufs_exec)

@st.cache_data(ttl=30)
def carregar_uf_parceiros():
    rp = sb.table("parceiros").select("id, uf").execute().data
    id_to_uf = {p["id"]: (p.get("uf") or "") for p in rp}
    exec_rows, offset = [], 0
    while True:
        r = sb.table("execucoes").select("uf, parceiro_id").range(offset, offset + 999).execute()
        exec_rows.extend(r.data)
        if len(r.data) < 1000: break
        offset += 1000
    from collections import Counter
    freq: dict = {}
    for row in exec_rows:
        pid = row.get("parceiro_id")
        uf  = (row.get("uf") or "").strip().upper()
        if pid and uf:
            freq.setdefault(pid, Counter())[uf] += 1
    for pid, counter in freq.items():
        id_to_uf[pid] = counter.most_common(1)[0][0]
    return id_to_uf

@st.cache_data(ttl=30)
def carregar_transferencias():
    r = (sb.table("transferencias")
         .select("*")
         .order("id", desc=True)
         .execute())
    rp = sb.table("parceiros").select("id, nome").execute()
    ri = sb.table("itens").select("id, nome").execute()
    parc_map = {p["id"]: p["nome"] for p in rp.data}
    item_map = {i["id"]: i["nome"] for i in ri.data}
    uf_map   = carregar_uf_parceiros()

    rows = []
    for t in r.data:
        fo  = t.get("fase_origem") or t.get("fase") or ""
        fd  = t.get("fase_destino") or t.get("fase") or ""
        ufo = t.get("uf_origem") or uf_map.get(t.get("parceiro_origem_id"), "")
        ufd = t.get("uf_destino") or uf_map.get(t.get("parceiro_destino_id"), "")
        rows.append({
            "ID":           t["id"],
            "Origem":       parc_map.get(t["parceiro_origem_id"], ""),
            "UF Origem":    ufo,
            "Fase Origem":  fo,
            "Destino":      parc_map.get(t["parceiro_destino_id"], ""),
            "UF Destino":   ufd,
            "Fase Destino": fd,
            "Item":         item_map.get(t["item_id"], ""),
            "Qtd":          t["qtd"],
            "Motivo":       t["motivo"] or "",
            "Data":         t["data_transferencia"] or "",
            "Status":       t["status"] or "",
            "Data Aceite":  t["data_aceite"] or "",
        })
    colunas = ["ID","Origem","UF Origem","Fase Origem","Destino","UF Destino","Fase Destino",
               "Item","Qtd","Motivo","Data","Status","Data Aceite"]
    return pd.DataFrame(rows, columns=colunas) if rows else pd.DataFrame(columns=colunas)

def get_transferencia_raw(id_transf):
    r = sb.table("transferencias").select("*").eq("id", int(id_transf)).execute()
    return r.data[0] if r.data else None

# ── Título ────────────────────────────────────────────────────────────────────
page_header("🔄 Transferências entre Parceiros", "Registre e acompanhe movimentações de material entre parceiros")

tab1, tab2, tab3, tab4 = st.tabs(["➕ Nova Transferência", "✅ Confirmar Recebimento", "✏️ Editar Transferência", "📋 Histórico"])

# ══════════════════════════════════════════════════════════════════════════════
# ABA 1 — NOVA TRANSFERÊNCIA
# ══════════════════════════════════════════════════════════════════════════════
with tab1:
    st.subheader("Registrar nova transferência")
    st.info("O parceiro de destino precisará confirmar o recebimento para que o saldo seja atualizado.")

    parceiros = carregar_parceiros()
    itens_lista = carregar_itens()
    itens_dict = {f"{i['nome']} ({i['fabricante'] or 'sem fab.'})": i["id"] for i in itens_lista}
    nomes_parceiros = list(parceiros.keys())
    ufs_disp = carregar_ufs_disponiveis()

    st.markdown("**Origem**")
    col1, col2, col_ufo = st.columns([3, 2, 1])
    with col1:
        origem_sel  = st.selectbox("Parceiro de Origem *", nomes_parceiros, key="orig_parc")
    with col2:
        fase_origem = st.selectbox("Fase de Origem *", FASES, key="orig_fase")
    with col_ufo:
        uf_origem   = st.selectbox("UF Origem", ufs_disp, key="orig_uf")

    st.markdown("**Destino**")
    col3, col4, col_ufd = st.columns([3, 2, 1])
    with col3:
        destino_sel = st.selectbox("Parceiro de Destino *", nomes_parceiros, key="dest_parc")
    with col4:
        fase_destino = st.selectbox("Fase de Destino *", FASES, key="dest_fase")
    with col_ufd:
        uf_destino  = st.selectbox("UF Destino", ufs_disp, key="dest_uf")

    data_transf = st.date_input("Data da Transferência", value=date.today(), key="data_transf")
    motivo_geral = st.text_input("Motivo / Observação", key="motivo_geral")

    if "itens_transf" not in st.session_state:
        st.session_state.itens_transf = [{"item": None, "qtd": 1}]

    st.markdown("**Materiais**")
    itens_opcoes = list(itens_dict.keys())
    remover_idx = None

    for idx, linha in enumerate(st.session_state.itens_transf):
        c1, c2, c3 = st.columns([5, 2, 1])
        with c1:
            item_val = st.selectbox(
                f"Item {idx+1}", itens_opcoes,
                index=itens_opcoes.index(linha["item"]) if linha["item"] in itens_opcoes else 0,
                key=f"item_{idx}",
            )
        with c2:
            qtd_val = st.number_input(f"Qtd {idx+1}", min_value=1, value=linha["qtd"], key=f"qtd_{idx}")
        with c3:
            st.markdown("<br>", unsafe_allow_html=True)
            if len(st.session_state.itens_transf) > 1:
                if st.button("🗑️", key=f"rem_{idx}", help="Remover item"):
                    remover_idx = idx
        st.session_state.itens_transf[idx]["item"] = item_val
        st.session_state.itens_transf[idx]["qtd"]  = int(qtd_val)

    if remover_idx is not None:
        st.session_state.itens_transf.pop(remover_idx)
        st.rerun()

    col_add, col_reg = st.columns([1, 3])
    with col_add:
        if st.button("➕ Adicionar Item", use_container_width=True):
            st.session_state.itens_transf.append({"item": None, "qtd": 1})
            st.rerun()
    with col_reg:
        registrar = st.button("📤 Registrar Transferência", type="primary", use_container_width=True)

    if registrar:
        if origem_sel == destino_sel and fase_origem == fase_destino:
            st.error("Origem e destino não podem ser o mesmo parceiro + fase.")
        else:
            erros = []
            sucessos = 0
            for linha in st.session_state.itens_transf:
                if not linha["item"]:
                    continue
                payload = {
                    "parceiro_origem_id":  parceiros[origem_sel],
                    "parceiro_destino_id": parceiros[destino_sel],
                    "item_id":             itens_dict[linha["item"]],
                    "qtd":                 int(linha["qtd"]),
                    "fase":                fase_origem,
                    "fase_origem":         fase_origem,
                    "fase_destino":        fase_destino,
                    "uf_origem":           uf_origem or None,
                    "uf_destino":          uf_destino or None,
                    "motivo":              motivo_geral or None,
                    "data_transferencia":  str(data_transf),
                    "status":              "pendente",
                }
                try:
                    sb.table("transferencias").insert(payload).execute()
                    sucessos += 1
                except Exception as e:
                    if "uf_origem" in str(e) or "uf_destino" in str(e):
                        payload.pop("uf_origem", None)
                        payload.pop("uf_destino", None)
                        try:
                            sb.table("transferencias").insert(payload).execute()
                            sucessos += 1
                        except Exception as e2:
                            erros.append(f"{linha['item']}: {e2}")
                    else:
                        erros.append(f"{linha['item']}: {e}")

            if sucessos:
                st.success(f"✅ {sucessos} item(ns) registrado(s)! Aguardando confirmação de **{destino_sel}** (fase {fase_destino}).")
                st.session_state.itens_transf = [{"item": None, "qtd": 1}]
                st.cache_data.clear()
                st.rerun()
            for err in erros:
                st.error(err)

# ══════════════════════════════════════════════════════════════════════════════
# ABA 2 — CONFIRMAR RECEBIMENTO
# ══════════════════════════════════════════════════════════════════════════════
with tab2:
    st.subheader("Confirmar ou rejeitar transferências pendentes")

    df_transf = carregar_transferencias()
    df_pend = df_transf[df_transf["Status"] == "pendente"].copy().reset_index(drop=True)

    if df_pend.empty:
        st.success("✅ Nenhuma transferência aguardando confirmação!")
    else:
        st.warning(f"⏳ **{len(df_pend)} transferência(s) aguardando confirmação**")

        COLS_PEND = ["ID","Origem","UF Origem","Fase Origem","Destino","UF Destino","Fase Destino","Item","Qtd","Motivo","Data"]

        # ── Tabela com seleção múltipla ───────────────────────────────────────
        evento = st.dataframe(
            df_pend[COLS_PEND],
            use_container_width=True,
            hide_index=True,
            selection_mode="multi-row",
            on_select="rerun",
            key="df_pend_sel",
        )

        linhas_sel = evento.selection.rows if hasattr(evento, "selection") else []
        linhas_sel = [i for i in linhas_sel if i < len(df_pend)]
        ids_sel = df_pend.iloc[linhas_sel]["ID"].tolist() if linhas_sel else []

        # ── Aceite em lote ────────────────────────────────────────────────────
        if ids_sel:
            st.markdown(f"**{len(ids_sel)} linha(s) selecionada(s):** {ids_sel}")
            c_btn, c_dt = st.columns([3, 1])
            with c_dt:
                data_lote = st.date_input("Data do aceite em lote", value=date.today(), key="dt_lote")
            with c_btn:
                if st.button(f"✅ Aceitar Total — {len(ids_sel)} transferência(s)", type="primary", use_container_width=True):
                    ok_lote, erros_lote = 0, []
                    for tid in ids_sel:
                        try:
                            sb.table("transferencias").update({
                                "status":      "aceito",
                                "data_aceite": str(data_lote),
                            }).eq("id", int(tid)).execute()
                            ok_lote += 1
                        except Exception as e:
                            erros_lote.append(f"#{tid}: {e}")
                    if ok_lote:
                        st.success(f"✅ {ok_lote} transferência(s) aceita(s)!")
                        st.cache_data.clear()
                        st.session_state.pop("df_pend_sel", None)
                        st.rerun()
                    for err in erros_lote:
                        st.error(err)

        st.markdown("---")
        st.markdown("**Registrar decisão individual:**")

        col1, col2, col3 = st.columns(3)
        with col1:
            id_sel = st.number_input("ID da Transferência", min_value=1, step=1, key="id_aceite")
        with col2:
            decisao = st.selectbox("Decisão", ["aceito", "aceito parcial", "rejeitado"], key="dec_aceite",
                help="'aceito parcial': registra o que chegou e mantém o saldo restante pendente")
        with col3:
            data_aceite = st.date_input("Data", value=date.today(), key="dt_aceite")

        # ── Preview automático ao digitar o ID ───────────────────────────────
        transf_raw = get_transferencia_raw(int(id_sel)) if id_sel else None
        qtd_original = transf_raw["qtd"] if transf_raw else 1

        if transf_raw:
            row_preview = df_pend[df_pend["ID"] == int(id_sel)]
            if not row_preview.empty:
                r = row_preview.iloc[0]
                st.info(
                    f"**#{int(id_sel)}** · {r['Origem']} ({r['UF Origem']} / {r['Fase Origem']}) "
                    f"→ {r['Destino']} ({r['UF Destino']} / {r['Fase Destino']}) · "
                    f"**{r['Item']}** · Qtd original: **{int(qtd_original)}**"
                )
            else:
                st.warning(f"⚠️ Transferência #{int(id_sel)} não está pendente (pode já ter sido processada).")
        elif id_sel:
            st.error(f"Transferência #{int(id_sel)} não encontrada.")

        if decisao == "aceito parcial":
            col_qtd, col_obs = st.columns([1, 2])
            with col_qtd:
                qtd_aceita = st.number_input(
                    "Qtd efetivamente recebida",
                    min_value=1,
                    max_value=int(qtd_original),
                    value=int(qtd_original),
                    step=1,
                    key="qtd_aceita",
                    help=f"Qtd original: {qtd_original}",
                )
            with col_obs:
                obs_aceite = st.text_input("Observação (opcional)", key="obs_aceite_parc")

            qtd_restante = int(qtd_original) - int(qtd_aceita)
            if qtd_restante > 0:
                st.info(f"📦 Serão aceitas **{qtd_aceita}** unidades. As **{qtd_restante}** restantes ficarão **pendentes**.")
            else:
                st.warning("Quantidade igual ao total — use 'aceito' para aceite completo.")

        elif decisao == "aceito":
            col_qtd2, col_obs2 = st.columns([1, 2])
            with col_qtd2:
                qtd_aceita_full = st.number_input(
                    "Qtd recebida",
                    min_value=1,
                    value=int(qtd_original),
                    step=1,
                    key="qtd_aceita_full",
                    help=f"Pré-preenchido com a qtd original ({qtd_original}). Ajuste se divergir.",
                )
            with col_obs2:
                obs_aceite = st.text_input("Observação (opcional)", key="obs_aceite_full")
        else:
            obs_aceite = st.text_input("Motivo da rejeição (opcional)", key="obs_rejeito")

        if st.button("✅ Confirmar Decisão", type="primary", use_container_width=True):
            if not transf_raw:
                st.error(f"Transferência #{id_sel} não encontrada.")
            else:
                try:
                    if decisao == "aceito":
                        qtd_rec = int(qtd_aceita_full)
                        update_data = {"status": "aceito", "data_aceite": str(data_aceite)}
                        if qtd_rec != int(qtd_original):
                            update_data["qtd"] = qtd_rec
                        if obs_aceite:
                            motivo_atual = transf_raw.get("motivo") or ""
                            update_data["motivo"] = (motivo_atual + f" | Obs aceite: {obs_aceite}").strip(" |")
                        sb.table("transferencias").update(update_data).eq("id", int(id_sel)).execute()
                        st.success(f"✅ Transferência #{id_sel} aceita com {qtd_rec} unidade(s).")

                    elif decisao == "aceito parcial":
                        qtd_ac   = int(qtd_aceita)
                        qtd_rest = int(qtd_original) - qtd_ac
                        if qtd_rest <= 0:
                            st.error("Para aceite total, use a opção 'aceito'.")
                        else:
                            motivo_orig = transf_raw.get("motivo") or ""
                            obs_str = f" | Aceite parcial: {qtd_ac}/{qtd_original}"
                            if obs_aceite:
                                obs_str += f" | {obs_aceite}"
                            sb.table("transferencias").update({
                                "status":      "aceito",
                                "qtd":         qtd_ac,
                                "data_aceite": str(data_aceite),
                                "motivo":      (motivo_orig + obs_str).strip(" |"),
                            }).eq("id", int(id_sel)).execute()
                            novo = {k: transf_raw[k] for k in transf_raw if k not in ("id", "criado_em", "status", "data_aceite")}
                            novo["qtd"]    = qtd_rest
                            novo["status"] = "pendente"
                            novo["motivo"] = f"[SALDO PARCIAL de #{id_sel}] {motivo_orig}".strip()
                            sb.table("transferencias").insert(novo).execute()
                            st.success(f"✅ Aceite parcial: **{qtd_ac}** aceitas, **{qtd_rest}** ficam pendentes.")

                    else:
                        update_data = {"status": "rejeitado", "data_aceite": str(data_aceite)}
                        if obs_aceite:
                            motivo_atual = transf_raw.get("motivo") or ""
                            update_data["motivo"] = (motivo_atual + f" | Motivo rejeição: {obs_aceite}").strip(" |")
                        sb.table("transferencias").update(update_data).eq("id", int(id_sel)).execute()
                        st.success(f"❌ Transferência #{id_sel} rejeitada.")

                    st.cache_data.clear()
                    st.rerun()
                except Exception as e:
                    st.error(f"Erro: {e}")

# ══════════════════════════════════════════════════════════════════════════════
# ABA 3 — EDITAR TRANSFERÊNCIA
# ══════════════════════════════════════════════════════════════════════════════
with tab3:
    st.subheader("Editar dados de uma transferência")
    st.caption("Use para corrigir parceiro de origem/destino, fases ou UFs informados incorretamente.")

    parceiros_edit = carregar_parceiros()
    nomes_parc_edit = list(parceiros_edit.keys())
    id_para_nome_parc = {v: k for k, v in parceiros_edit.items()}
    ufs_edit = carregar_ufs_disponiveis()

    id_edit = st.number_input("ID da Transferência a editar", min_value=1, step=1, key="id_edit_transf")

    if st.button("🔍 Carregar dados", key="btn_carregar_edit"):
        st.session_state["transf_edit_data"] = get_transferencia_raw(int(id_edit))

    t_edit = st.session_state.get("transf_edit_data")

    if t_edit:
        st.markdown(f"**Transferência #{t_edit['id']}** — Status: `{t_edit.get('status','')}`")

        orig_nome  = id_para_nome_parc.get(t_edit.get("parceiro_origem_id"), nomes_parc_edit[0])
        dest_nome  = id_para_nome_parc.get(t_edit.get("parceiro_destino_id"), nomes_parc_edit[0])
        fo_atual   = t_edit.get("fase_origem") or t_edit.get("fase") or FASES[0]
        fd_atual   = t_edit.get("fase_destino") or t_edit.get("fase") or FASES[0]
        ufo_atual  = t_edit.get("uf_origem") or ""
        ufd_atual  = t_edit.get("uf_destino") or ""

        st.markdown("**Origem**")
        c1, c2, c3 = st.columns([3, 2, 1])
        with c1:
            orig_edit = st.selectbox("Parceiro de Origem", nomes_parc_edit,
                                     index=nomes_parc_edit.index(orig_nome) if orig_nome in nomes_parc_edit else 0,
                                     key="edit_orig")
        with c2:
            fo_edit = st.selectbox("Fase de Origem", FASES,
                                   index=FASES.index(fo_atual) if fo_atual in FASES else 0,
                                   key="edit_fo")
        with c3:
            ufo_edit = st.selectbox("UF Origem", ufs_edit,
                                    index=ufs_edit.index(ufo_atual) if ufo_atual in ufs_edit else 0,
                                    key="edit_ufo")

        st.markdown("**Destino**")
        c4, c5, c6 = st.columns([3, 2, 1])
        with c4:
            dest_edit = st.selectbox("Parceiro de Destino", nomes_parc_edit,
                                     index=nomes_parc_edit.index(dest_nome) if dest_nome in nomes_parc_edit else 0,
                                     key="edit_dest")
        with c5:
            fd_edit = st.selectbox("Fase de Destino", FASES,
                                   index=FASES.index(fd_atual) if fd_atual in FASES else 0,
                                   key="edit_fd")
        with c6:
            ufd_edit = st.selectbox("UF Destino", ufs_edit,
                                    index=ufs_edit.index(ufd_atual) if ufd_atual in ufs_edit else 0,
                                    key="edit_ufd")

        motivo_edit = st.text_input("Motivo / Observação", value=t_edit.get("motivo") or "", key="edit_motivo")

        if st.button("💾 Salvar Alterações", type="primary", use_container_width=True):
            try:
                payload_edit = {
                    "parceiro_origem_id":  parceiros_edit[orig_edit],
                    "parceiro_destino_id": parceiros_edit[dest_edit],
                    "fase":                fo_edit,
                    "fase_origem":         fo_edit,
                    "fase_destino":        fd_edit,
                    "uf_origem":           ufo_edit or None,
                    "uf_destino":          ufd_edit or None,
                    "motivo":              motivo_edit or None,
                }
                sb.table("transferencias").update(payload_edit).eq("id", int(t_edit["id"])).execute()
                st.success(f"✅ Transferência #{t_edit['id']} atualizada!")
                st.session_state.pop("transf_edit_data", None)
                st.cache_data.clear()
                st.rerun()
            except Exception as e:
                st.error(f"Erro: {e}")
    elif "transf_edit_data" in st.session_state:
        st.error(f"Transferência #{id_edit} não encontrada.")

# ══════════════════════════════════════════════════════════════════════════════
# ABA 4 — HISTÓRICO
# ══════════════════════════════════════════════════════════════════════════════
with tab4:
    st.subheader("Histórico de transferências")

    df_hist = carregar_transferencias()

    col1, col2, col3, col4, col5 = st.columns(5)
    with col1:
        parc_f = st.selectbox("Parceiro", ["Todos"] + sorted(
            set(df_hist["Origem"].unique().tolist() + df_hist["Destino"].unique().tolist())
        ), key="h_parc")
    with col2:
        fases_hist = sorted(set(
            df_hist["Fase Origem"].dropna().unique().tolist() +
            df_hist["Fase Destino"].dropna().unique().tolist()
        ))
        fase_f = st.selectbox("Fase (origem ou destino)", ["Todas"] + fases_hist, key="h_fase")
    with col3:
        all_ufs_hist = sorted(set(
            df_hist["UF Origem"].dropna().unique().tolist() +
            df_hist["UF Destino"].dropna().unique().tolist()
        ))
        uf_f = st.selectbox("UF (origem ou destino)", ["Todas"] + all_ufs_hist, key="h_uf")
    with col4:
        status_f = st.selectbox("Status", ["Todos", "aceito", "pendente", "rejeitado"], key="h_status")
    with col5:
        cross_fase = st.checkbox("Somente entre fases diferentes", key="h_cross")

    df_view = df_hist.copy()
    if parc_f != "Todos":
        df_view = df_view[(df_view["Origem"] == parc_f) | (df_view["Destino"] == parc_f)]
    if fase_f != "Todas":
        df_view = df_view[(df_view["Fase Origem"] == fase_f) | (df_view["Fase Destino"] == fase_f)]
    if uf_f != "Todas":
        df_view = df_view[(df_view["UF Origem"] == uf_f) | (df_view["UF Destino"] == uf_f)]
    if status_f != "Todos":
        df_view = df_view[df_view["Status"] == status_f]
    if cross_fase:
        df_view = df_view[df_view["Fase Origem"] != df_view["Fase Destino"]]

    def colorir_status(val):
        if val == "aceito":    return "background-color:#d4edda; color:#155724"
        if val == "pendente":  return "background-color:#fff3cd; color:#856404"
        if val == "rejeitado": return "background-color:#f8d7da; color:#721c24"
        return ""

    st.dataframe(
        df_view.style.map(colorir_status, subset=["Status"]),
        use_container_width=True, hide_index=True, height=500
    )

    col_a, col_b = st.columns(2)
    col_a.metric("Total de transferências", len(df_view))
    col_b.metric("Qtd total movimentada", int(df_view["Qtd"].sum()) if not df_view.empty else 0)

    st.download_button(
        "⬇️ Exportar (.csv)",
        data=df_view.to_csv(index=False).encode("utf-8"),
        file_name="historico_transferencias.csv",
        mime="text/csv",
    )
