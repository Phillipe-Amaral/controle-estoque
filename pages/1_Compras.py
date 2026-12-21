import streamlit as st
from supabase import create_client
import pandas as pd
from datetime import date
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
from utils.tema_iuh import aplicar_tema, sidebar_logo, page_header

st.set_page_config(page_title="Compras", page_icon="🛒", layout="wide")
aplicar_tema()
from utils.auth import requer_login
requer_login("Compras")
sidebar_logo("Compras")

# ── Conexão ───────────────────────────────────────────────────────────────────
SUPABASE_URL = st.secrets["SUPABASE_URL"]
SUPABASE_KEY = st.secrets["SUPABASE_KEY"]

@st.cache_resource
def get_client():
    return create_client(SUPABASE_URL, SUPABASE_KEY)

sb = get_client()

# UFs base do projeto — garante que CE, PI, RN e demais apareçam mesmo sem execuções
BASE_UFS = {"AC","AL","AM","AP","BA","CE","DF","ES","GO","MA","MG","MS","MT",
            "PA","PB","PE","PI","PR","RJ","RN","RO","RR","RS","SC","SE","SP","TO"}

FASES = ["4.1", "4.2", "4.2 ADICIONAL", "5.0", "TELEBRAS"]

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
    rp = sb.table("parceiros").select("id, nome, uf").execute().data
    id_to_nome = {p["id"]: p["nome"] for p in rp}
    id_to_uf_cadastro = {p["id"]: (p.get("uf") or "") for p in rp}

    exec_rows, offset = [], 0
    while True:
        r = sb.table("execucoes").select("uf, parceiro_id").range(offset, offset + 999).execute()
        exec_rows.extend(r.data)
        if len(r.data) < 1000: break
        offset += 1000

    id_to_ufs: dict = {}
    for row in exec_rows:
        pid = row.get("parceiro_id")
        uf  = (row.get("uf") or "").strip().upper()
        if pid and uf:
            id_to_ufs.setdefault(pid, set()).add(uf)
    for pid, uf in id_to_uf_cadastro.items():
        if pid not in id_to_ufs and uf:
            id_to_ufs[pid] = {uf}
    return {pid: ", ".join(sorted(ufs)) for pid, ufs in id_to_ufs.items()}

@st.cache_data(ttl=30)
def carregar_compras():
    r = (sb.table("compras")
         .select("id, parceiro_id, item_id, fornecedor, qtd_pedida, qtd_recebida, valor_unitario, numero_pedido, nf, fase, uf, data_pedido, data_recebimento")
         .order("id", desc=True)
         .execute())
    rp = sb.table("parceiros").select("id, nome").execute()
    ri = sb.table("itens").select("id, nome").execute()
    parc_map = {p["id"]: p["nome"] for p in rp.data}
    item_map = {i["id"]: i["nome"] for i in ri.data}
    uf_map   = carregar_uf_parceiros()

    rows = []
    for c in r.data:
        rows.append({
            "ID":          c["id"],
            "Parceiro":    parc_map.get(c["parceiro_id"], ""),
            "UF":          c.get("uf") or uf_map.get(c["parceiro_id"], ""),
            "Item":        item_map.get(c["item_id"], ""),
            "Fornecedor":  c["fornecedor"] or "",
            "Qtd Pedida":  c["qtd_pedida"],
            "Qtd Recebida":c["qtd_recebida"] or 0,
            "Valor Unit.": c["valor_unitario"] or 0,
            "Nº Pedido":   c["numero_pedido"] or "",
            "NF":          c["nf"] or "",
            "Fase":        c["fase"] or "",
            "Data Pedido": c["data_pedido"] or "",
            "Data Receb.": c["data_recebimento"] or "",
        })
    colunas = ["ID","Parceiro","UF","Item","Fornecedor","Qtd Pedida","Qtd Recebida",
               "Valor Unit.","Nº Pedido","NF","Fase","Data Pedido","Data Receb."]
    return pd.DataFrame(rows, columns=colunas) if rows else pd.DataFrame(columns=colunas)

# ── Título ────────────────────────────────────────────────────────────────────
page_header("🛒 Cadastro de Compras", "Registre novos pedidos e confirme o recebimento de mercadorias")

tab1, tab2, tab3 = st.tabs(["➕ Nova Compra", "✅ Confirmar Recebimento", "📋 Histórico"])

# ══════════════════════════════════════════════════════════════════════════════
# ABA 1 — NOVA COMPRA
# ══════════════════════════════════════════════════════════════════════════════
with tab1:
    st.subheader("Registrar novo pedido de compra")

    parceiros = carregar_parceiros()
    itens_lista = carregar_itens()
    itens_dict = {f"{i['nome']} ({i['fabricante'] or 'sem fab.'})": i["id"] for i in itens_lista}
    ufs_disp = carregar_ufs_disponiveis()

    with st.form("form_compra", clear_on_submit=True):
        col1, col2 = st.columns(2)
        with col1:
            parceiro_sel = st.selectbox("Parceiro *", list(parceiros.keys()))
            item_sel     = st.selectbox("Item *", list(itens_dict.keys()))
            fornecedor   = st.text_input("Fornecedor")
            colfa, coluf = st.columns([2, 1])
            with colfa:
                fase     = st.selectbox("Fase / Projeto", FASES)
            with coluf:
                uf_compra = st.selectbox("UF", ufs_disp)
        with col2:
            qtd_pedida   = st.number_input("Qtd Pedida *", min_value=1, value=1)
            valor_unit   = st.number_input("Valor Unitário (R$)", min_value=0.0, value=0.0, format="%.2f")
            num_pedido   = st.text_input("Nº do Pedido")
            data_pedido  = st.date_input("Data do Pedido", value=date.today())

        nf = st.text_input("Nota Fiscal (NF)")

        submitted = st.form_submit_button("💾 Salvar Compra", use_container_width=True, type="primary")

    if submitted:
        payload = {
            "parceiro_id":    parceiros[parceiro_sel],
            "item_id":        itens_dict[item_sel],
            "fornecedor":     fornecedor or None,
            "qtd_pedida":     int(qtd_pedida),
            "qtd_recebida":   0,
            "valor_unitario": float(valor_unit) if valor_unit > 0 else None,
            "numero_pedido":  num_pedido or None,
            "nf":             nf or None,
            "fase":           fase,
            "uf":             uf_compra or None,
            "data_pedido":    str(data_pedido),
        }
        try:
            sb.table("compras").insert(payload).execute()
        except Exception as e:
            if "uf" in str(e) and "column" in str(e).lower():
                payload.pop("uf", None)
                try:
                    sb.table("compras").insert(payload).execute()
                except Exception as e2:
                    st.error(f"Erro ao salvar: {e2}")
                    st.stop()
            else:
                st.error(f"Erro ao salvar: {e}")
                st.stop()
        st.success("✅ Compra registrada com sucesso!")
        st.cache_data.clear()
        st.rerun()

# ══════════════════════════════════════════════════════════════════════════════
# ABA 2 — CONFIRMAR RECEBIMENTO
# ══════════════════════════════════════════════════════════════════════════════
with tab2:
    st.subheader("Confirmar recebimento de mercadoria")

    df_compras = carregar_compras()
    df_pendentes = df_compras[df_compras["Qtd Recebida"] < df_compras["Qtd Pedida"]].copy()

    if df_pendentes.empty:
        st.info("✅ Nenhum pedido pendente de recebimento!")
    else:
        st.caption(f"{len(df_pendentes)} pedido(s) aguardando recebimento")
        st.dataframe(df_pendentes[["ID","Parceiro","UF","Item","Fornecedor","Qtd Pedida","Qtd Recebida","NF","Data Pedido"]],
                     use_container_width=True, hide_index=True)

        st.markdown("---")

        acao = st.radio(
            "Ação",
            ["✅ Confirmar Recebimento", "📦 Encerrar com recebimento parcial", "🚫 Cancelar / Recusar Pedido"],
            horizontal=True, key="acao_tab2",
            help="'Encerrar com recebimento parcial': registra que o restante não será entregue, sem apagar o que foi recebido."
        )

        col1, col2, col3 = st.columns(3)
        with col1:
            id_sel = st.number_input("ID da Compra", min_value=1, step=1)

        # Buscar qtd pedida e recebida atuais para o ID informado
        compra_atual = None
        if id_sel:
            r_compra = sb.table("compras").select("id,qtd_pedida,qtd_recebida").eq("id", int(id_sel)).execute()
            if r_compra.data:
                compra_atual = r_compra.data[0]

        if acao == "✅ Confirmar Recebimento":
            with col2:
                qtd_rec = st.number_input("Qtd Recebida", min_value=1, step=1,
                                          value=int(compra_atual["qtd_pedida"]) if compra_atual else 1)
            with col3:
                data_rec = st.date_input("Data de Recebimento", value=date.today())

            nf_rec = st.text_input("Nota Fiscal (NF)", key="nf_rec")

            if compra_atual:
                qtd_ped = compra_atual["qtd_pedida"]
                qtd_ant = compra_atual["qtd_recebida"] or 0
                if int(qtd_rec) < int(qtd_ped):
                    st.info(f"📦 Pedido #{id_sel}: {qtd_ped} pedidas, {qtd_ant} já recebidas. Ao confirmar {int(qtd_rec)}, restará **{int(qtd_ped) - int(qtd_rec)}** pendente.")

            if st.button("✅ Confirmar Recebimento", type="primary", use_container_width=True):
                try:
                    update_data = {
                        "qtd_recebida":     int(qtd_rec),
                        "data_recebimento": str(data_rec),
                    }
                    if nf_rec:
                        update_data["nf"] = nf_rec
                    sb.table("compras").update(update_data).eq("id", int(id_sel)).execute()
                    st.success(f"✅ Recebimento da compra #{id_sel} confirmado!")
                    st.cache_data.clear()
                    st.rerun()
                except Exception as e:
                    st.error(f"Erro: {e}")

        elif acao == "📦 Encerrar com recebimento parcial":
            if compra_atual:
                qtd_ped = int(compra_atual["qtd_pedida"])
                qtd_rec_atual = int(compra_atual["qtd_recebida"] or 0)
                qtd_nao_entregue = qtd_ped - qtd_rec_atual

                if qtd_rec_atual == 0:
                    st.warning(f"⚠️ A compra #{id_sel} não tem nenhuma unidade recebida ainda. Use 'Confirmar Recebimento' antes, ou 'Cancelar / Recusar Pedido' para cancelar totalmente.")
                elif qtd_nao_entregue <= 0:
                    st.info(f"✅ A compra #{id_sel} já está totalmente recebida ({qtd_rec_atual}/{qtd_ped}).")
                else:
                    st.warning(
                        f"📦 Compra #{id_sel}: **{qtd_rec_atual}** unidades recebidas de **{qtd_ped}** pedidas. "
                        f"As **{qtd_nao_entregue}** restantes serão descartadas — o fornecedor não irá entregar o restante."
                    )
                    motivo_enc = st.text_input("Motivo (opcional)", key="motivo_enc_parc",
                                               placeholder="Ex: fornecedor confirmou que não irá entregar o saldo")
                    confirmar_enc = st.checkbox(
                        f"Confirmo que as {qtd_nao_entregue} unidades restantes do pedido #{int(id_sel)} NÃO serão entregues",
                        key="chk_enc"
                    )
                    if st.button("📦 Encerrar recebimento parcial", type="primary", use_container_width=True):
                        if not confirmar_enc:
                            st.warning("Marque a caixa de confirmação antes de encerrar.")
                        else:
                            try:
                                # Define qtd_pedida = qtd_recebida para fechar o pendente
                                sb.table("compras").update({
                                    "qtd_pedida": qtd_rec_atual,
                                }).eq("id", int(id_sel)).execute()
                                st.success(
                                    f"✅ Pedido #{id_sel} encerrado com recebimento parcial. "
                                    f"{qtd_rec_atual} unidades mantidas no estoque; {qtd_nao_entregue} canceladas."
                                )
                                if motivo_enc:
                                    st.info(f"Motivo: {motivo_enc}")
                                st.cache_data.clear()
                                st.rerun()
                            except Exception as e:
                                st.error(f"Erro: {e}")
            else:
                st.info("Informe o ID da compra acima.")

        else:  # Cancelar / Recusar
            motivo_cancel = st.text_input("Motivo do cancelamento / recusa", key="motivo_cancel")
            confirmar = st.checkbox(f"Confirmo que desejo cancelar/excluir o pedido #{int(id_sel)}", key="chk_cancel")

            if st.button("🚫 Cancelar / Recusar Pedido", type="secondary", use_container_width=True):
                if not confirmar:
                    st.warning("Marque a caixa de confirmação antes de cancelar.")
                else:
                    try:
                        sb.table("compras").delete().eq("id", int(id_sel)).execute()
                        st.success(f"🗑️ Pedido #{id_sel} cancelado e removido do sistema.")
                        if motivo_cancel:
                            st.info(f"Motivo registrado: {motivo_cancel}")
                        st.cache_data.clear()
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao cancelar: {e}")

# ══════════════════════════════════════════════════════════════════════════════
# ABA 3 — HISTÓRICO
# ══════════════════════════════════════════════════════════════════════════════
with tab3:
    st.subheader("Histórico de compras")

    df_compras2 = carregar_compras()

    col1, col2, col3 = st.columns(3)
    with col1:
        parc_filtro = st.selectbox("Filtrar por Parceiro", ["Todos"] + sorted(df_compras2["Parceiro"].unique().tolist()), key="hist_parc")
    with col2:
        fase_filtro = st.selectbox("Filtrar por Fase", ["Todas"] + sorted(df_compras2["Fase"].unique().tolist()), key="hist_fase")
    with col3:
        all_ufs = sorted(df_compras2["UF"].dropna().unique().tolist())
        uf_filtro = st.selectbox("Filtrar por UF", ["Todas"] + all_ufs, key="hist_uf")

    df_hist = df_compras2.copy()
    if parc_filtro != "Todos":
        df_hist = df_hist[df_hist["Parceiro"] == parc_filtro]
    if fase_filtro != "Todas":
        df_hist = df_hist[df_hist["Fase"] == fase_filtro]
    if uf_filtro != "Todas":
        df_hist = df_hist[df_hist["UF"] == uf_filtro]

    st.dataframe(df_hist, use_container_width=True, hide_index=True, height=500)

    st.download_button(
        "⬇️ Exportar (.csv)",
        data=df_hist.to_csv(index=False).encode("utf-8"),
        file_name="historico_compras.csv",
        mime="text/csv",
    )
