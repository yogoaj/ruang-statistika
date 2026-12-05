"""Open the report editor with the displayed result selected."""
import streamlit as st


def _open_word_report(section):
    st.session_state.active_menu = "Laporan"
    st.session_state.export_output_format = "Word (.docx)"
    st.session_state[f"report_include_{section}"] = True


def offer_word_report(section):
    st.button("Masukkan hasil ini ke laporan Word", key=f"word_from_{section}",
              on_click=_open_word_report, args=(section,),
              help="Buka penyusun laporan untuk memilih isi dan gaya, lalu unduh dokumen.")
