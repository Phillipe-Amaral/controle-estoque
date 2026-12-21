import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
import streamlit as st
import pandas as pd
from datetime import datetime, date
import hashlib
from supabase import create_client
from utils.tema_iuh import aplicar_tema, sidebar_logo, page_header
from utils.auth import requer_login, MODULOS, MODULOS_LABELS, _hash, _log, logout

st.set_page_config(page_title="Gestão de Acesso | IUH Digital", page_icon="🔐", layout="wide")
aplicar_tema()
requer_login("Gestao_Acesso")

SUPABASE_URL = st.secrets["SUPABASE_URL"]
SUPABASE_KEY = st.secrets["SUPABASE_KEY"]

@st.cache_resource
def get_sb():
    return create_client(SUPABASE_URL, SUPABASE_KEY)

@st.cache_data(ttl=30)
def load_usuarios():
    r = get_sb().table("usuarios").select("*").order("nome").execute()
    return pd.DataFrame(r.data or [])

@st.cache_data(ttl=30)
def load_acessos():
    r = get_sb().table("modulos_acesso").select("*").order("created_at", desc=True).execute()
    return pd.DataFrame(r.data or [])

@st.cache_data(ttl=30)
def load_historico():
    r = get_sb().table("historico_acessos").select("*").order("created_at", desc=True).limit(500).execute()
    return pd.DataFrame(r.data or [])

def _reload():
    load_usuarios.clear()
    load_acessos.clear()
    load_historico.clear()
    st.rerun()

# ─────────────────────────────────────────────────────────────────────────────
sidebar_logo()
page_header("🔐 Gestão de Acesso", "Usuários, roles e permissões por módulo")

admin_atual = st.session_state.get("email", "")

with st.sidebar:
    st.markdown("---")
    visao = st.radio("Visão", [
        "👥 Usuários",
        "🔑 Permissões por Módulo",
        "📋 Solicitações Pendentes",
        "📜 Histórico de Acessos",
    ])
    st.markdown("---")
    st.caption(f"Logado como: **{st.session_state.get('nome','')}**")
    if st.button("🚪 Sair", use_container_width=True):
        logout()

sb = get_sb()
df_usr  = load_usuarios()
df_acs  = load_acessos()
df_hist = load_historico()

# ═════════════════════════════════════════════════════════════════════════════
# USUÁRIOS
# ═════════════════════════════════════════════════════════════════════════════
if visao == "👥 Usuários":
    st.markdown("### Usuários cadastrados")

    # KPIs
    n_total  = len(df_usr)
    n_ativo  = int(df_usr["ativo"].sum()) if "ativo" in df_usr.columns else 0
    n_admin  = int((df_usr["role"] == "admin").sum()) if "role" in df_usr.columns else 0
    c1, c2, c3 = st.columns(3)
    c1.metric("Total", n_total)
    c2.metric("✅ Ativos", n_ativo)
    c3.metric("👑 Admins", n_admin)

    # Lista
    show = ["nome", "email", "role", "ativo", "ultimo_acesso", "criado_por", "created_at"]
    show = [c for c in show if c in df_usr.columns]
    rename = {"nome":"Nome","email":"E-mail","role":"Role","ativo":"Ativo",
              "ultimo_acesso":"Último acesso","criado_por":"Criado por","created_at":"Criado em"}

    def _style_role(v):
        if v == "admin": return "background-color:#fef3c7;font-weight:bold"
        return ""

    df_show = df_usr[show].rename(columns=rename).copy()
    if "Ativo" in df_show.columns:
        df_show["Ativo"] = df_show["Ativo"].map({True: "✅", False: "❌"})
    st.dataframe(df_show, use_container_width=True, hide_index=True, height=350)

    st.markdown("---")
    # ── Novo usuário ──────────────────────────────────────────────────────────
    with st.expander("➕ Criar novo usuário", expanded=False):
        with st.form("form_novo_usr"):
            c1, c2 = st.columns(2)
            with c1:
                novo_nome  = st.text_input("Nome completo *")
                novo_email = st.text_input("E-mail *")
            with c2:
                novo_role  = st.selectbox("Role", ["viewer", "admin"])
                novo_senha = st.text_input("Senha inicial *", type="password",
                                           help="O usuário deve trocar após o primeiro acesso")
                novo_ativo = st.checkbox("Usuário ativo", value=True)

            # Módulos liberados de imediato
            st.markdown("**Módulos liberados na criação** (opcional — pode configurar depois)")
            cols_mod = st.columns(4)
            mods_sel = []
            for i, mod in enumerate(MODULOS):
                if mod == "Gestao_Acesso" and novo_role != "admin":
                    continue
                with cols_mod[i % 4]:
                    if st.checkbox(MODULOS_LABELS[mod], key=f"new_mod_{mod}"):
                        mods_sel.append(mod)

            criar = st.form_submit_button("✅ Criar usuário", type="primary")

        if criar:
            erros = []
            if not novo_nome.strip(): erros.append("Nome obrigatório")
            if not novo_email.strip(): erros.append("E-mail obrigatório")
            if not novo_senha.strip(): erros.append("Senha obrigatória")
            # Verifica duplicidade
            if not df_usr.empty and novo_email.lower().strip() in df_usr.get("email", pd.Series()).str.lower().values:
                erros.append("E-mail já cadastrado")

            if erros:
                for e in erros: st.error(e)
            else:
                try:
                    h = _hash(novo_senha)
                    r = sb.table("usuarios").insert({
                        "nome":        novo_nome.strip(),
                        "email":       novo_email.lower().strip(),
                        "senha_hash":  h,
                        "role":        novo_role,
                        "ativo":       novo_ativo,
                        "criado_por":  admin_atual,
                    }).execute()
                    uid = r.data[0]["id"]
                    # Liberar módulos selecionados
                    for mod in mods_sel:
                        sb.table("modulos_acesso").insert({
                            "usuario_id":   uid,
                            "modulo":       mod,
                            "status":       "aprovado",
                            "aprovado_por": admin_atual,
                            "aprovado_em":  datetime.utcnow().isoformat(),
                        }).execute()
                    _log(uid, novo_email, "usuario_criado", f"por={admin_atual}")
                    st.success(f"✅ Usuário {novo_nome} criado!")
                    _reload()
                except Exception as e:
                    st.error(f"Erro: {e}")

    st.markdown("---")
    # ── Editar usuário ────────────────────────────────────────────────────────
    with st.expander("✏️ Editar / desativar usuário", expanded=False):
        if df_usr.empty:
            st.info("Nenhum usuário.")
        else:
            usr_opts = {f"{r['nome']} <{r['email']}>": r for _, r in df_usr.iterrows()}
            sel_lbl  = st.selectbox("Selecionar", list(usr_opts.keys()))
            usr_sel  = usr_opts[sel_lbl]
            uid_sel  = usr_sel["id"]

            with st.form("form_edit_usr"):
                c1, c2 = st.columns(2)
                with c1:
                    ed_nome  = st.text_input("Nome", value=usr_sel.get("nome",""))
                    ed_role  = st.selectbox("Role", ["viewer","admin"],
                                            index=0 if usr_sel.get("role")=="viewer" else 1)
                with c2:
                    ed_ativo = st.checkbox("Ativo", value=bool(usr_sel.get("ativo", True)))
                    nova_senha = st.text_input("Nova senha (deixe em branco para não alterar)", type="password")
                salvar = st.form_submit_button("💾 Salvar alterações")

            if salvar:
                payload = {"nome": ed_nome.strip(), "role": ed_role, "ativo": ed_ativo}
                if nova_senha.strip():
                    payload["senha_hash"] = _hash(nova_senha)
                try:
                    sb.table("usuarios").update(payload).eq("id", uid_sel).execute()
                    _log(uid_sel, usr_sel.get("email"), "usuario_editado", f"por={admin_atual}")
                    st.success("✅ Usuário atualizado!")
                    _reload()
                except Exception as e:
                    st.error(f"Erro: {e}")

# ═════════════════════════════════════════════════════════════════════════════
# PERMISSÕES POR MÓDULO
# ═════════════════════════════════════════════════════════════════════════════
elif visao == "🔑 Permissões por Módulo":
    st.markdown("### Permissões por usuário × módulo")
    st.caption("🟢 Aprovado · 🟡 Solicitado · 🔴 Negado · ⬜ Sem registro")

    if df_usr.empty:
        st.info("Nenhum usuário cadastrado.")
        st.stop()

    # Pivot: usuário × módulo
    if not df_acs.empty:
        pivot = df_acs.pivot_table(index="usuario_id", columns="modulo",
                                   values="status", aggfunc="first")
    else:
        pivot = pd.DataFrame()

    # Adiciona nomes
    id_to_nome = df_usr.set_index("id")["nome"].to_dict()
    id_to_role = df_usr.set_index("id")["role"].to_dict()
    id_to_ativo = df_usr.set_index("id")["ativo"].to_dict()

    STATUS_ICON = {"aprovado": "🟢", "solicitado": "🟡", "negado": "🔴"}

    rows = []
    for _, usr in df_usr.iterrows():
        uid   = usr["id"]
        role  = usr.get("role","viewer")
        ativo = usr.get("ativo", True)
        row   = {"Usuário": usr.get("nome",""), "Role": role, "Ativo": "✅" if ativo else "❌"}
        for mod in MODULOS:
            if role == "admin":
                row[MODULOS_LABELS[mod]] = "👑"
            elif not pivot.empty and uid in pivot.index and mod in pivot.columns:
                s = pivot.loc[uid, mod] if not pd.isna(pivot.loc[uid, mod]) else None
                row[MODULOS_LABELS[mod]] = STATUS_ICON.get(s, "⬜")
            else:
                row[MODULOS_LABELS[mod]] = "⬜"
        rows.append(row)

    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True, height=400)

    st.markdown("---")
    st.markdown("#### Editar acesso de um usuário")

    if not df_usr.empty:
        usr_opts2 = {f"{r['nome']} <{r['email']}>": r for _, r in df_usr.iterrows()}
        sel2      = st.selectbox("Usuário", list(usr_opts2.keys()), key="perm_usr")
        usr2      = usr_opts2[sel2]
        uid2      = usr2["id"]
        role2     = usr2.get("role","viewer")

        if role2 == "admin":
            st.info("👑 Admin tem acesso a todos os módulos automaticamente.")
        else:
            # Buscar acessos atuais
            acs_usr = sb.table("modulos_acesso").select("*").eq("usuario_id", uid2).execute().data or []
            status_atual = {a["modulo"]: a["status"] for a in acs_usr}

            with st.form("form_perm"):
                cols_p = st.columns(4)
                novos = {}
                for i, mod in enumerate(MODULOS):
                    cur = status_atual.get(mod, "")
                    opts = ["(sem acesso)", "aprovado", "solicitado", "negado"]
                    idx  = opts.index(cur) if cur in opts else 0
                    with cols_p[i % 4]:
                        novos[mod] = st.selectbox(MODULOS_LABELS[mod], opts, index=idx, key=f"perm_{mod}")
                salvar_p = st.form_submit_button("💾 Salvar permissões", type="primary")

            if salvar_p:
                agora = datetime.utcnow().isoformat()
                for mod, novo_st in novos.items():
                    if novo_st == "(sem acesso)":
                        sb.table("modulos_acesso").delete().eq("usuario_id", uid2).eq("modulo", mod).execute()
                    elif mod in status_atual:
                        sb.table("modulos_acesso").update({
                            "status": novo_st,
                            "aprovado_por": admin_atual,
                            "aprovado_em":  agora if novo_st == "aprovado" else None,
                        }).eq("usuario_id", uid2).eq("modulo", mod).execute()
                    else:
                        sb.table("modulos_acesso").insert({
                            "usuario_id":   uid2,
                            "modulo":       mod,
                            "status":       novo_st,
                            "aprovado_por": admin_atual if novo_st == "aprovado" else None,
                            "aprovado_em":  agora if novo_st == "aprovado" else None,
                        }).execute()
                _log(uid2, usr2.get("email"), "permissoes_atualizadas", f"por={admin_atual}")
                st.success("✅ Permissões salvas!")
                _reload()

# ═════════════════════════════════════════════════════════════════════════════
# SOLICITAÇÕES PENDENTES
# ═════════════════════════════════════════════════════════════════════════════
elif visao == "📋 Solicitações Pendentes":
    st.markdown("### Solicitações aguardando aprovação")

    pendentes = df_acs[df_acs["status"] == "solicitado"].copy() if not df_acs.empty else pd.DataFrame()

    if pendentes.empty:
        st.success("🎉 Nenhuma solicitação pendente!")
        st.stop()

    id_to_nome = df_usr.set_index("id")["nome"].to_dict() if not df_usr.empty else {}
    pendentes["usuario_nome"] = pendentes["usuario_id"].map(id_to_nome)
    pendentes["modulo_label"] = pendentes["modulo"].map(MODULOS_LABELS)

    for _, req in pendentes.iterrows():
        with st.container():
            c1, c2, c3, c4 = st.columns([3, 2, 1, 1])
            with c1:
                st.markdown(f"**{req.get('usuario_nome','?')}** solicitou acesso a **{req.get('modulo_label','?')}**")
                st.caption(f"Solicitado em: {str(req.get('created_at',''))[:10]}")
            with c3:
                if st.button("✅ Aprovar", key=f"ap_{req['id']}"):
                    sb.table("modulos_acesso").update({
                        "status":       "aprovado",
                        "aprovado_por": admin_atual,
                        "aprovado_em":  datetime.utcnow().isoformat(),
                    }).eq("id", int(req["id"])).execute()
                    _log(req["usuario_id"], "", "acesso_aprovado", f"modulo={req['modulo']} por={admin_atual}")
                    st.success("Aprovado!")
                    _reload()
            with c4:
                if st.button("❌ Negar", key=f"neg_{req['id']}"):
                    sb.table("modulos_acesso").update({
                        "status":       "negado",
                        "aprovado_por": admin_atual,
                        "aprovado_em":  datetime.utcnow().isoformat(),
                    }).eq("id", int(req["id"])).execute()
                    _log(req["usuario_id"], "", "acesso_negado", f"modulo={req['modulo']} por={admin_atual}")
                    st.warning("Negado.")
                    _reload()
            st.divider()

# ═════════════════════════════════════════════════════════════════════════════
# HISTÓRICO DE ACESSOS
# ═════════════════════════════════════════════════════════════════════════════
elif visao == "📜 Histórico de Acessos":
    st.markdown("### Histórico de acessos")

    if df_hist.empty:
        st.info("Nenhum evento registrado ainda.")
        st.stop()

    # Filtros
    with st.expander("Filtros", expanded=False):
        f_email  = st.multiselect("E-mail", sorted(df_hist["email"].dropna().unique()) if "email" in df_hist.columns else [])
        f_evento = st.multiselect("Evento", sorted(df_hist["evento"].dropna().unique()) if "evento" in df_hist.columns else [])

    df_hf = df_hist.copy()
    if f_email:  df_hf = df_hf[df_hf["email"].isin(f_email)]
    if f_evento: df_hf = df_hf[df_hf["evento"].isin(f_evento)]

    show_h = ["created_at","email","evento","detalhe"]
    show_h = [c for c in show_h if c in df_hf.columns]
    rename_h = {"created_at":"Data/Hora","email":"E-mail","evento":"Evento","detalhe":"Detalhe"}

    st.dataframe(df_hf[show_h].rename(columns=rename_h), use_container_width=True,
                 hide_index=True, height=550)

    if st.download_button("⬇️ Exportar histórico (.csv)",
        data=df_hf[show_h].rename(columns=rename_h).to_csv(index=False).encode("utf-8"),
        file_name="historico_acessos.csv", mime="text/csv"):
        pass
