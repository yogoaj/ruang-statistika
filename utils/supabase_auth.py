"""
utils/supabase_auth.py — Ruang Statistika v4.9
Sistem autentikasi via Supabase:
  - Sign In (email + password) → Supabase Auth dan status langganan terverifikasi
  - Sign In Google (OAuth) → redirect ke Google, tangkap callback
  - Sign Up (registrasi mandiri)
  - Forgot Password (kirim email reset)
  - Sign Out
  - Restore session dari st.session_state
  - Handle Google OAuth callback dari URL query params

Perubahan v4.9 — Fix Google OAuth 403:
  - supabase_sign_in_google(): HAPUS redirect_to dari options.
    Dulu redirect_to diisi URL Streamlit → Google reject karena tidak cocok
    dengan Authorized Redirect URI yang terdaftar (URL Supabase).
    Sekarang biarkan Supabase pakai Callback URL default-nya sendiri.
  - handle_google_callback(): lebih robust, tangkap error dengan jelas.
  - JS fragment reader dipindah sepenuhnya ke app.py (tidak berubah).
"""

from __future__ import annotations

from typing import Optional
import streamlit as st


# ══════════════════════════════════════════════════════════════════════════════
# INISIALISASI SUPABASE CLIENT
# ══════════════════════════════════════════════════════════════════════════════

def _get_supabase_client():
    """Keep mutable Supabase Auth client in this browser's Streamlit session."""
    client = st.session_state.get("_rs_sb_client")
    if client is not None:
        return client
    try:
        from supabase import create_client
        settings = st.secrets["supabase"]
        client = create_client(settings["url"], settings["anon_key"])
        st.session_state["_rs_sb_client"] = client
        return client
    except Exception:
        st.error("Layanan akun belum tersedia. Hubungi bantuan Ruang Statistika.")
        return None

def get_supabase():
    """Shortcut ambil client. Return None jika belum dikonfigurasi."""
    return _get_supabase_client()


# ══════════════════════════════════════════════════════════════════════════════
# SESSION MANAGEMENT
# ══════════════════════════════════════════════════════════════════════════════

def _clear_authenticated_session():
    for key in ("user_logged_in", "user_name", "username", "_user_data",
                "_supabase_uid", "_supabase_email", "_supabase_access_token",
                "_supabase_refresh_token", "_auth_provider", "_rs_sb_client",
                "_modal_license_key", "sidebar_license_key"):
        st.session_state.pop(key, None)


def _subscription(sb):
    """Read only the current verified account's entitlement via Supabase RPC."""
    from datetime import datetime, timezone

    response = sb.rpc("rs_my_subscription", {}).execute()
    value = getattr(response, "data", None)
    if not isinstance(value, dict) or value.get("verified") is not True:
        raise ValueError("Session not verified")
    active, tier, expiry = value.get("active"), value.get("tier"), value.get("expires_at")
    if type(active) is not bool:
        raise ValueError("Invalid subscription")
    if active:
        if tier not in ("starter", "premium", "professional"):
            raise ValueError("Invalid tier")
        if expiry is not None:
            if not isinstance(expiry, str):
                raise ValueError("Invalid expiration")
            expires_at = datetime.fromisoformat(expiry.replace("Z", "+00:00"))
            if expires_at.tzinfo is None:
                raise ValueError("Invalid expiration timezone")
            if expires_at <= datetime.now(timezone.utc):
                return False, "free", None
        return True, tier, expiry
    if tier != "free" or expiry is not None:
        raise ValueError("Invalid free subscription")
    return False, "free", None


def save_supabase_session(user_obj, session_obj=None) -> None:
    """Authorize only a verified Auth session, not a legacy password or license key."""
    try:
        sb = get_supabase()
        if sb is None or session_obj is None:
            raise ValueError("Session unavailable")
        email = getattr(user_obj, "email", None)
        uid = getattr(user_obj, "id", None)
        if not email or not uid or not getattr(user_obj, "email_confirmed_at", None):
            raise ValueError("Account not verified")
        if getattr(user_obj, "is_anonymous", False):
            raise ValueError("Anonymous account")
        # Auth session is set by sign_in / set_session / verify_otp on this private client.
        active, tier, expiry = _subscription(sb)
        meta = getattr(user_obj, "user_metadata", {}) or {}
        full_name = str(meta.get("full_name") or meta.get("name") or email.split("@")[0])
        st.session_state.update({
            "user_logged_in": True, "user_name": full_name, "username": email,
            "_supabase_uid": str(uid), "_supabase_email": email,
            "_auth_provider": "supabase",
            "_supabase_access_token": session_obj.access_token,
            "_supabase_refresh_token": session_obj.refresh_token,
            "_user_data": {"username": email, "name": full_name, "email": email,
                           "role": "pro" if active else "free", "tier": tier,
                           "license_key": "", "expires_at": expiry, "active": True},
        })
        st.session_state.pop("_modal_license_key", None)
        st.session_state.pop("sidebar_license_key", None)
    except Exception:
        _clear_authenticated_session()
        raise


def restore_supabase_session() -> bool:
    """Revalidate current authenticated account and subscription on every rerun."""
    if st.session_state.get("user_logged_in"):
        provider = st.session_state.get("_auth_provider")
        data = st.session_state.get("_user_data", {})
        if provider != "supabase":
            if data.get("role") in ("pro", "admin") or provider == "pro_licenses":
                _clear_authenticated_session()
                return False
            return True  # existing free guest path
    access_token = st.session_state.get("_supabase_access_token")
    refresh_token = st.session_state.get("_supabase_refresh_token")
    if not access_token:
        if st.session_state.get("_auth_provider") == "supabase":
            _clear_authenticated_session()
        return False
    try:
        sb = get_supabase()
        if sb is None:
            raise ValueError("Service unavailable")
        session = sb.auth.get_session()
        if session is None:
            response = sb.auth.set_session(access_token, refresh_token or "")
            session = response.session if response else None
        if session is None:
            raise ValueError("Session unavailable")
        user = getattr(session, "user", None)
        if user is None:
            response = sb.auth.get_user()
            user = getattr(response, "user", None)
        if user is None:
            raise ValueError("Identity unavailable")
        previous_uid = st.session_state.get("_supabase_uid")
        if previous_uid and str(user.id) != previous_uid:
            raise ValueError("Identity changed")
        save_supabase_session(user, session)
        return True
    except Exception:
        _clear_authenticated_session()
        return False

def get_current_user() -> Optional[dict]:
    """Return dict data user yang sedang login, atau None."""
    if not st.session_state.get("user_logged_in"):
        return None
    return st.session_state.get("_user_data")


# ══════════════════════════════════════════════════════════════════════════════
# GOOGLE OAUTH  ← DIPERBAIKI TOTAL v4.9
# ══════════════════════════════════════════════════════════════════════════════

def supabase_sign_in_google() -> tuple[bool, str]:
    """
    Inisiasi login Google via OAuth.

    PERBAIKAN v4.9:
      - redirect_to DIHAPUS dari options.
      - Dulu redirect_to diisi URL Streamlit (app_url dari secrets).
        Ini menyebabkan 403 dari Google karena URL yang dikirim sebagai
        redirect_uri ke Google adalah URL Streamlit, sedangkan yang terdaftar
        di Google Cloud Authorized Redirect URIs adalah URL Supabase callback
        (https://xxx.supabase.co/auth/v1/callback).
      - Sekarang Supabase otomatis memakai Callback URL default-nya sendiri
        yang sudah terdaftar di Google Cloud → tidak ada mismatch → tidak 403.

    Alur setelah fix:
      1. Fungsi ini dipanggil saat user klik "Lanjutkan dengan Google"
      2. Supabase generate URL redirect ke halaman consent Google
         (dengan redirect_uri = https://xxx.supabase.co/auth/v1/callback)
      3. User pilih akun Google
      4. Google redirect ke Supabase callback URL
      5. Supabase redirect ke Site URL (ruang-statistika.streamlit.app)
         dengan token di URL fragment (#access_token=...)
      6. JS snippet di app.py membaca fragment → konversi ke query_params
      7. handle_google_callback() membaca query_params → set session

    Return:
      (True, url_google)   → berhasil, app.py redirect browser ke url ini
      (False, pesan_error) → gagal
    """
    sb = get_supabase()
    if not sb:
        return False, "Koneksi ke Supabase gagal."

    try:
        resp = sb.auth.sign_in_with_oauth({
            "provider": "google",
            "options": {
                # TIDAK ada redirect_to — Supabase pakai Callback URL default
                "query_params": {
                    "access_type": "offline",
                    "prompt":      "select_account",
                },
            },
        })

        if resp and resp.url:
            return True, resp.url

        return False, "Gagal generate URL login Google. Coba lagi."

    except Exception as e:
        return False, f"❌ Login Google gagal: {e}"


def handle_google_callback() -> bool:
    """
    Tangkap token dari URL setelah redirect balik dari Google/Supabase.

    Mendukung dua flow:
    A) Fragment flow (lama)  : access_token di query_params (dikonversi JS dari #fragment)
    B) PKCE/token_hash flow  : token_hash + type di query_params langsung (tanpa JS)

    Flow B lebih reliable karena tidak bergantung pada JS iframe.
    Template email harus menggunakan redirect_to dengan token_hash sebagai query string.

    Return True jika berhasil set session dari callback Google/OAuth.
    """
    if st.session_state.get("user_logged_in"):
        return True

    params        = st.query_params
    access_token  = params.get("access_token")
    refresh_token = params.get("refresh_token", "")
    token_type    = params.get("type", "")
    token_hash    = params.get("token_hash", "")

    # ── Flow B: token_hash (PKCE) — lebih reliable, tidak butuh JS ───────────
    if token_hash and token_type:
        sb = get_supabase()
        if not sb:
            return False

        if token_type == "recovery":
            # Reset password: verifikasi token_hash → dapat access_token
            try:
                resp = sb.auth.verify_otp({
                    "token_hash": token_hash,
                    "type": "recovery",
                })
                if resp and resp.session:
                    st.session_state["_recovery_access_token"]  = resp.session.access_token
                    st.session_state["_recovery_refresh_token"] = resp.session.refresh_token or ""
                    st.session_state["modal_tab"]               = "reset_password"
                    st.query_params.clear()
                    return False
            except Exception:
                pass
            # Fallback: simpan token_hash langsung untuk dipakai update_user
            st.session_state["_recovery_token_hash"] = token_hash
            st.session_state["modal_tab"]            = "reset_password"
            st.query_params.clear()
            return False

        # Flow B lainnya (email_change, magiclink, signup, dll)
        try:
            resp = sb.auth.verify_otp({
                "token_hash": token_hash,
                "type": token_type,
            })
            if resp and resp.user:
                save_supabase_session(resp.user, resp.session)
                st.query_params.clear()
                return True
        except Exception:
            pass

        st.query_params.clear()
        return False

    # ── Flow A: access_token dari fragment (dikonversi JS) ────────────────────
    if not access_token:
        return False

    # Token recovery (dari link "Reset Password" email Supabase)
    # Jangan login — simpan token dan arahkan ke form ganti password
    if token_type == "recovery":
        st.session_state["_recovery_access_token"]  = access_token
        st.session_state["_recovery_refresh_token"] = refresh_token
        st.session_state["modal_tab"]               = "reset_password"
        st.query_params.clear()
        return False

    sb = get_supabase()
    if not sb:
        return False

    try:
        resp = sb.auth.set_session(access_token, refresh_token)
        if resp and resp.user:
            save_supabase_session(resp.user, resp.session)
            st.query_params.clear()
            return True
    except Exception:
        pass

    st.query_params.clear()
    return False


def supabase_update_password(new_password: str) -> tuple[bool, str]:
    """
    Update password user yang sedang dalam sesi recovery.

    Support dua flow:
    A) access_token sudah ada di session (dari Flow A/B via verify_otp)
    B) token_hash ada di session (fallback Flow B jika verify_otp gagal saat handle_callback)
    """
    if len(new_password) < 6:
        return False, "❌ Password minimal 6 karakter."

    sb = get_supabase()
    if not sb:
        return False, "Koneksi ke Supabase gagal."

    access_token  = st.session_state.get("_recovery_access_token", "")
    refresh_token = st.session_state.get("_recovery_refresh_token", "")
    token_hash    = st.session_state.get("_recovery_token_hash", "")

    # ── Flow B fallback: pakai token_hash langsung ────────────────────────────
    if not access_token and token_hash:
        try:
            resp = sb.auth.verify_otp({
                "token_hash": token_hash,
                "type": "recovery",
            })
            if resp and resp.session:
                access_token  = resp.session.access_token
                refresh_token = resp.session.refresh_token or ""
        except Exception as e:
            return False, f"❌ Token reset tidak valid atau sudah expired. Minta link baru. ({e})"

    if not access_token:
        return False, "❌ Sesi reset tidak valid. Minta link reset baru."

    try:
        sb.auth.set_session(access_token, refresh_token)
        sb.auth.update_user({"password": new_password})
        st.session_state.pop("_recovery_access_token", None)
        st.session_state.pop("_recovery_refresh_token", None)
        st.session_state.pop("_recovery_token_hash", None)
        return True, "✅ Password berhasil diperbarui. Silakan masuk dengan password baru."
    except Exception as e:
        return False, f"❌ Gagal memperbarui password: {e}"


# ══════════════════════════════════════════════════════════════════════════════
# HELPER INTERNAL — cek keberadaan email di Supabase Auth
# ══════════════════════════════════════════════════════════════════════════════

def supabase_sign_in(email: str, password: str) -> tuple[bool, str]:
    """Supabase Auth only. Legacy credentials are not trustworthy."""
    sb = get_supabase()
    if not sb:
        return False, "Layanan akun belum tersedia."
    try:
        resp = sb.auth.sign_in_with_password({"email": email.strip().lower(), "password": password})
        if not resp or not resp.user or not resp.session:
            raise ValueError("Session unavailable")
        save_supabase_session(resp.user, resp.session)
        return True, ""
    except Exception as exc:
        _clear_authenticated_session()
        if "not confirmed" in str(exc).lower():
            return False, "Konfirmasi email Anda terlebih dahulu."
        return False, ("Login belum berhasil. Gunakan password akun terverifikasi atau Lupa password. "
                       "Pembeli lama yang belum memiliki akun dapat mendaftar dengan email pembelian yang sama. "
                       "Hubungi WhatsApp 087887533149 bila membutuhkan bantuan.")

def supabase_sign_up(email: str, password: str, full_name: str) -> tuple[bool, str]:
    """Registration uses Auth only; never look up another customer's purchase."""
    sb = get_supabase()
    if not sb:
        return False, "Layanan akun belum tersedia."
    if len(password) < 6:
        return False, "Password minimal 6 karakter."
    try:
        resp = sb.auth.sign_up({"email": email.strip().lower(), "password": password,
            "options": {"data": {"full_name": full_name, "name": full_name}}})
        if not resp or not resp.user:
            return False, "Pendaftaran belum berhasil. Silakan coba kembali."
        # The app requires verified identity at login. Do not reuse a signup session.
        st.session_state.pop("_rs_sb_client", None)
        return True, "Jika pendaftaran dapat diproses, konfirmasi email lalu Masuk."
    except Exception:
        return False, "Pendaftaran belum berhasil. Coba Masuk atau Lupa password."


def supabase_forgot_password(email: str, redirect_url: str = "") -> tuple[bool, str]:
    """Use the provider's recovery path without account enumeration."""
    sb = get_supabase()
    if not sb:
        return False, "Layanan akun belum tersedia."
    try:
        options = {"redirect_to": redirect_url} if redirect_url else None
        sb.auth.reset_password_email(email.strip().lower(), options=options)
    except Exception:
        # Preserve generic response for both registered and unknown emails.
        pass
    return True, ("Jika email terdaftar, instruksi reset akan dikirim. "
                  "Pembeli lama yang belum memiliki akun dapat Daftar dengan email pembelian.")

def supabase_sign_out() -> None:
    """Logout user dan bersihkan semua session state."""
    sb = get_supabase()
    if sb:
        try:
            sb.auth.sign_out()
        except Exception:
            pass

    keys_to_clear = [
        # identitas & session user
        "user_logged_in", "user_name", "username",
        "_user_data", "_supabase_uid", "_supabase_email",
        "_supabase_access_token", "_supabase_refresh_token",
        "_auth_provider",
        # lisensi
        "_modal_license_key", "sidebar_license_key",
        # token recovery (reset password)
        "_recovery_access_token", "_recovery_refresh_token", "_recovery_token",
        "_recovery_token_hash", "_rs_sb_client",
        # state UI auth
        "modal_tab", "_lupa_email_sent",
        "_auth_msg_error", "_auth_msg_success",
        "_login_error",
    ]
    for key in keys_to_clear:
        st.session_state.pop(key, None)


# ══════════════════════════════════════════════════════════════════════════════
# VALIDATE LICENSE KEY via Supabase pro_licenses
# ══════════════════════════════════════════════════════════════════════════════

def validate_license_supabase(key: str) -> dict:
    """Legacy keys cannot authorize an account after the cutover."""
    return {"status": "free", "label": "Masuk dengan akun email terverifikasi.",
            "expires": None, "name": "", "email": "", "tier": "free"}
