"""Read-only guides for the existing analysis routes."""
import json
from pathlib import Path

import streamlit as st


def render(menu_items):
    guides = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
    st.markdown("## 📖 Bantuan")
    key = st.selectbox("Pilih panduan modul", list(guides), key="help_topic",
                       format_func=lambda name: menu_items[name][0].strip())
    label, requires_pro = menu_items[key]
    item = guides[key]
    st.subheader(label)
    st.write(item["purpose"])
    st.markdown("**Data yang dibutuhkan**")
    st.write(item["data"])
    if item["file"] != "—":
        st.markdown(f"**Berkas latihan** · `{item['file']}`")
    st.markdown("**Coba langkah ini**")
    st.write(item["steps"])
    st.markdown("**Baca hasilnya**")
    st.write(item["result"])
    if key == "Wizard":
        from modules.wizard import _render_quick_reference
        with st.expander("Tabel panduan cepat semua uji"):
            _render_quick_reference()
    elif key == "CFA":
        from modules.cfa import render_guide
        render_guide()
    elif key == "Uji Asumsi":
        from modules.uji_asumsi import render_guide
        render_guide()
    elif key == "Power Analysis":
        from modules.power_analysis import _effect_size_help
        _effect_size_help()
    st.link_button("Unduh data latihan gratis",
                   "https://ruangstatistika.pages.dev/unduhan/Data_Latihan_Ruang_Statistika.zip")
    st.caption("Ekstrak ZIP dan buka Mulai_di_sini.html. Gunakan sesi browser terpisah untuk latihan bila data penelitian sedang terbuka.")
    if requires_pro:
        st.caption("Panduan dapat dibaca dengan akun Free. Analisis ini memerlukan PRO.")
    origin = st.session_state.get("help_origin", "Beranda")
    if st.button("Buka " + label.strip(), key="help_open"):
        st.session_state.active_menu = key
        st.rerun()
    if origin != key and st.button("Kembali ke " + menu_items[origin][0].strip(), key="help_back"):
        st.session_state.active_menu = origin
        st.rerun()
