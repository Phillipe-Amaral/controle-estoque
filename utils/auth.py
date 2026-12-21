"""
IUH Digital — controle de autenticação e autorização por módulo.

Uso em cada página (após set_page_config):
    from utils.auth import requer_login
    requer_login("NomeModulo")
"""
import pathlib, base64, hashlib
from datetime import datetime
import streamlit as st

# ── Lista canônica de módulos ────────────────────────────────────────────────
MODULOS = [
    "Compras",
    "Transferencias",
    "Topologia",
    "Parceiros",
    "Relatorio_Baixas",
    "Cadastros",
    "Financeiro",
    "Previsao_Estoque",
    "Dashboards",
    "Garantia_Itens",
    "Gestao_Acesso",
]
MODULOS_LABELS = {m: m.replace("_", " ") for m in MODULOS}

# ── Helpers internos ─────────────────────────────────────────────────────────
def _sb():
    from supabase import create_client
    return create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])

def _hash(senha: str) -> str:
    salt = st.secrets.get("AUTH_SALT", "iuh_eace_salt_2024")
    return hashlib.pbkdf2_hmac("sha256", senha.encode(), salt.encode(), 200_000).hex()

def _logo_b64() -> str:
    p = pathlib.Path(__file__).parent.parent / "assets" / "logo_iuh.png"
    if p.exists():
        return base64.b64encode(p.read_bytes()).decode()
    return ""

def _log(uid, email, evento, detalhe=None):
    try:
        _sb().table("historico_acessos").insert(
            {"usuario_id": uid, "email": email, "evento": evento, "detalhe": detalhe}
        ).execute()
    except Exception:
        pass

def _carregar_sessao(user: dict):
    sb = _sb()
    mods = sb.table("modulos_acesso").select("modulo,status").eq("usuario_id", user["id"]).execute().data or []
    aprovados = {m["modulo"] for m in mods if m["status"] == "aprovado"}
    st.session_state.update(
        autenticado=True,
        usuario_id=user["id"],
        email=user["email"],
        nome=user["nome"],
        role=user["role"],
        modulos_ok=aprovados,
    )
    sb.table("usuarios").update({"ultimo_acesso": datetime.utcnow().isoformat()}).eq("id", user["id"]).execute()

# ── API pública ──────────────────────────────────────────────────────────────
def autenticar(email: str, senha: str) -> tuple:
    """Retorna (ok: bool, msg: str)."""
    h = _hash(senha)
    r = _sb().table("usuarios").select("*").eq("email", email.lower().strip()).eq("senha_hash", h).execute().data
    if not r:
        return False, "E-mail ou senha incorretos."
    user = r[0]
    if not user.get("ativo"):
        return False, "Usuário inativo. Contate o administrador."
    _carregar_sessao(user)
    _log(user["id"], user["email"], "login")
    return True, ""

def logout():
    _log(st.session_state.get("usuario_id"), st.session_state.get("email"), "logout")
    for k in ["autenticado", "usuario_id", "email", "nome", "role", "modulos_ok"]:
        st.session_state.pop(k, None)
    st.rerun()

def get_usuario() -> dict:
    return {
        "id":    st.session_state.get("usuario_id"),
        "email": st.session_state.get("email"),
        "nome":  st.session_state.get("nome"),
        "role":  st.session_state.get("role"),
    }

def tem_acesso(modulo: str) -> bool:
    if st.session_state.get("role") == "admin":
        return True
    return modulo in st.session_state.get("modulos_ok", set())

def requer_login(modulo: str = None):
    """
    Deve ser chamado no topo de cada página, após set_page_config().
    Se não autenticado → exibe tela de login e interrompe.
    Se sem acesso ao módulo → exibe tela de acesso negado e interrompe.
    """
    if not st.session_state.get("autenticado"):
        _tela_login()
        st.stop()
    if modulo and not tem_acesso(modulo):
        _tela_sem_acesso(modulo)
        st.stop()

# ── Tela de Login ────────────────────────────────────────────────────────────
def _tela_login():
    # Esconde sidebar e menu padrão
    st.markdown("""
    <style>
    [data-testid="stSidebar"] { display: none !important; }
    [data-testid="stSidebarNav"] { display: none !important; }
    #MainMenu { visibility: hidden; }
    footer { visibility: hidden; }
    .main .block-container { padding-top: 2rem; max-width: 460px; margin: 0 auto; }
    </style>
    """, unsafe_allow_html=True)

    logo_b64 = _logo_b64()
    logo_html = (
        f'<img src="data:image/png;base64,{logo_b64}" style="height:64px; margin-bottom:4px;" />'
        if logo_b64 else
        '<div style="font-size:2.2rem;font-weight:900;color:#0C6679;letter-spacing:-1px;">iuh!</div>'
    )

    st.markdown(f"""
    <style>
    .login-wrap {{
        display:flex; flex-direction:column; align-items:center;
        padding: 2rem 0 1rem;
    }}
    .login-tagline {{
        color:#64748b; font-size:0.9rem; margin-top:2px; margin-bottom:2rem;
        text-align:center; font-style:italic;
    }}
    .login-card {{
        background:#fff; border-radius:14px;
        box-shadow:0 4px 24px rgba(12,102,121,.13);
        padding:2.2rem 2.4rem 2rem;
        width:100%; max-width:420px;
    }}
    .login-title {{
        color:#b45309; font-size:1.45rem; font-weight:700;
        margin-bottom:1.4rem; text-align:center;
        font-family:'Segoe UI',sans-serif;
    }}
    </style>
    <div class="login-wrap">
        {logo_html}
        <div class="login-tagline">Internet para unir e humanizar.</div>
    </div>
    """, unsafe_allow_html=True)

    st.markdown('<div class="login-title">Entrar na sua conta</div>', unsafe_allow_html=True)

    with st.form("form_login", clear_on_submit=False):
        email = st.text_input("Nome de usuário ou e-mail", placeholder="seuemail@iuh.digital")
        senha = st.text_input("Senha", type="password")
        entrar = st.form_submit_button("Entrar", type="primary", use_container_width=True)

    if entrar:
        if not email or not senha:
            st.error("Preencha e-mail e senha.")
        else:
            with st.spinner("Autenticando…"):
                ok, msg = autenticar(email, senha)
            if ok:
                st.rerun()
            else:
                st.error(msg)

# ── Tela sem acesso ──────────────────────────────────────────────────────────
def _tela_sem_acesso(modulo: str):
    label = MODULOS_LABELS.get(modulo, modulo)
    nome = st.session_state.get("nome", "")

    st.markdown("""
    <style>
    .sem-acesso { text-align:center; padding:4rem 1rem; }
    .sem-acesso h2 { color:#991b1b; }
    .sem-acesso p  { color:#64748b; }
    </style>
    """, unsafe_allow_html=True)

    st.markdown(f"""
    <div class="sem-acesso">
        <h2>🔒 Acesso Restrito</h2>
        <p>Olá, <strong>{nome}</strong>. Você não tem permissão para acessar <strong>{label}</strong>.</p>
        <p>Solicite acesso ao administrador do sistema.</p>
    </div>
    """, unsafe_allow_html=True)

    col_sai, _ = st.columns([1, 3])
    with col_sai:
        if st.button("← Sair / Trocar usuário"):
            logout()

    # Registra tentativa
    _log(st.session_state.get("usuario_id"), st.session_state.get("email"),
         "acesso_negado", f"modulo={modulo}")
