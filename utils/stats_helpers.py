"""
utils/stats_helpers.py — Reusable statistical computation functions
Ruang Statistika v4.0 (Enhanced with Categorical Encoding)
"""

import csv
import numpy as np
import pandas as pd
from scipy import stats
import streamlit as st
from typing import Optional, List, Tuple


# ── Data Loading ──────────────────────────────────────────────────────────────

def load_data(uploaded_file, delimiter=None) -> Optional[pd.DataFrame]:
    """Memuat file CSV, Excel, SPSS (.sav), Stata (.dta), atau teks (.txt)."""
    uploaded_file.seek(0)
    name = uploaded_file.name.lower()

    # ── CSV ──────────────────────────────────────────────────────────────────
    if name.endswith(".csv"):
        sample = uploaded_file.read(65536)
        try:
            sample_text = sample.decode("utf-8-sig", errors="replace")
            try:
                separator = delimiter or csv.Sniffer().sniff(sample_text, delimiters=",;\t").delimiter
            except csv.Error:
                separator = delimiter or ","
            for encoding in ("utf-8-sig", "latin-1"):
                uploaded_file.seek(0)
                try:
                    return pd.read_csv(uploaded_file, encoding=encoding, sep=separator)
                except UnicodeDecodeError:
                    continue
        except (ValueError, pd.errors.ParserError) as exc:
            st.error(f"CSV gagal dibaca. Periksa pemisah dan jumlah kolom. {exc}")
            return None

    # ── Excel ─────────────────────────────────────────────────────────────────
    elif name.endswith((".xlsx", ".xls")):
        return pd.read_excel(uploaded_file)

    # ── SPSS (.sav) ───────────────────────────────────────────────────────────
    elif name.endswith(".sav"):
        try:
            import pyreadstat
            import tempfile, os
            raw_bytes = uploaded_file.read()
            with tempfile.NamedTemporaryFile(suffix=".sav", delete=False) as tmp:
                tmp.write(raw_bytes)
                tmp_path = tmp.name
            try:
                df, meta = pyreadstat.read_sav(tmp_path)
                # Terapkan value labels SPSS sebagai string bila ada
                if meta.variable_value_labels:
                    for col, labels in meta.variable_value_labels.items():
                        if col in df.columns:
                            df[col] = df[col].map(labels).fillna(df[col])
                return df
            finally:
                os.unlink(tmp_path)
        except ImportError:
            st.error(
                "❌ Paket **pyreadstat** belum terinstall. "
                "Jalankan `pip install pyreadstat` lalu restart aplikasi."
            )
        except Exception as e:
            st.error(f"❌ Gagal membaca file SPSS: {e}")

    # ── Stata (.dta) ──────────────────────────────────────────────────────────
    elif name.endswith(".dta"):
        try:
            return pd.read_stata(uploaded_file)
        except Exception as e:
            st.error(f"❌ Gagal membaca file Stata: {e}")

    # ── Teks (.txt) — deteksi delimiter otomatis ──────────────────────────────
    elif name.endswith(".txt"):
        for sep in ["\t", ";", "|", ","]:
            try:
                uploaded_file.seek(0)
                df = pd.read_csv(uploaded_file, sep=sep, encoding="utf-8")
                if df.shape[1] > 1:          # minimal 2 kolom = delimiter ditemukan
                    return df
            except Exception:
                pass
        # Fallback: coba latin-1
        for sep in ["\t", ";", "|", ","]:
            try:
                uploaded_file.seek(0)
                df = pd.read_csv(uploaded_file, sep=sep, encoding="latin-1")
                if df.shape[1] > 1:
                    return df
            except Exception:
                pass
        # Fallback terakhir: whitespace
        try:
            uploaded_file.seek(0)
            return pd.read_csv(uploaded_file, sep=r"\s+", engine="python", encoding="utf-8")
        except Exception as e:
            st.error(f"❌ Gagal membaca file TXT (delimiter tidak dikenali): {e}")

    return None


def auto_clean(df: pd.DataFrame, remove_duplicates: bool = False) -> Tuple[pd.DataFrame, dict]:
    """Periksa kualitas data dan hapus baris identik hanya jika dipilih."""
    report = {
        "original_rows": len(df),
        "original_cols": len(df.columns),
    }
    missing = df.isnull().sum()
    report["total_missing"] = int(missing.sum())
    report["missing_per_col"] = missing[missing > 0].to_dict()
    report["duplicates"] = int(df.duplicated().sum())

    df_clean = (df.drop_duplicates() if remove_duplicates else df).copy()
    report["duplicates_removed"] = len(df) - len(df_clean)
    
    # Deteksi kolom numerik asli[cite: 8]
    numeric_cols = df_clean.select_dtypes(include=[np.number]).columns.tolist()
    
    # Deteksi kolom non-numerik[cite: 8]
    non_numeric = [c for c in df_clean.columns if c not in numeric_cols]
    
    # Identifikasi kolom kategorik potensial (nilai unik < 15) untuk di-encode[cite: 9]
    encodable_cols = [c for c in non_numeric if df_clean[c].nunique() < 15]
    
    report["numeric_cols"] = numeric_cols
    report["non_numeric_cols"] = non_numeric
    report["encodable_cols"] = encodable_cols
    report["rows_after_clean"] = len(df_clean)
    
    return df_clean, report


# ── Encoding Helper (Fungsi yang sebelumnya menyebabkan error) ────────────────

def encode_categorical(df: pd.DataFrame, target_cols: list) -> Tuple[pd.DataFrame, dict]:
    """
    Mengubah kolom teks menjadi angka (Label Encoding) dan MEMASTIKAN tipe data numerik.
    """
    df_encoded = df.copy()
    mapping_log = {}
    
    for col in target_cols:
        if col in df.columns:
            # Ambil nilai unik dan buat mapping
            unique_vals = sorted(df[col].dropna().unique())
            mapping = {val: i for i, val in enumerate(unique_vals)}
            
            # 1. Map nilainya
            df_encoded[col] = df_encoded[col].map(mapping)
            
            # 2. PAKSA tipe data menjadi numerik (Sangat Penting!)
            df_encoded[col] = pd.to_numeric(df_encoded[col], errors='coerce')
            
            mapping_log[col] = mapping
            
    return df_encoded, mapping_log

# ── Descriptive & Normality ───────────────────────────────────────────────────

@st.cache_data
def descriptive_stats(df: pd.DataFrame, cols: list) -> pd.DataFrame:
    rows = []
    for c in cols:
        # Konversi ke numerik secara paksa untuk menangani hasil encoding[cite: 8]
        s = pd.to_numeric(df[c], errors='coerce').dropna()
        if len(s) == 0:
            continue
        rows.append({
            "Variabel": c,
            "N": int(len(s)),
            "Mean": round(float(s.mean()), 3),
            "Median": round(float(s.median()), 3),
            "Std Dev": round(float(s.std()), 3),
            "Min": round(float(s.min()), 3),
            "Max": round(float(s.max()), 3),
            "Skewness": round(float(stats.skew(s)), 3),
            "Kurtosis": round(float(stats.kurtosis(s)), 3),
        })
    return pd.DataFrame(rows)


@st.cache_data
def normality_test(df: pd.DataFrame, cols: list) -> pd.DataFrame:
    rows = []
    for c in cols:
        s = pd.to_numeric(df[c], errors='coerce').dropna()
        if len(s) < 3:
            continue
        samp = s if len(s) <= 5000 else s.sample(5000, random_state=42)
        stat_w, p = stats.shapiro(samp)
        rows.append({
            "Variabel": c,
            "Statistik W": round(float(stat_w), 4),
            "p-value": round(float(p), 4),
            "Normal (α=0.05)": "Ya ✓" if p > 0.05 else "Tidak ✗",
        })
    return pd.DataFrame(rows)


# ── Validity & Reliability ────────────────────────────────────────────────────

@st.cache_data
def pearson_validity(df: pd.DataFrame, cols: list, r_tabel: float = 0.3) -> pd.DataFrame:
    if len(cols) < 2:
        return pd.DataFrame()
    subset = df[cols].apply(pd.to_numeric, errors='coerce').dropna()
    total = subset.sum(axis=1)
    rows = []
    for c in cols:
        try:
            if subset[c].std() == 0:
                rows.append({
                    "Butir": c, "r-hitung": 0.0, "r-tabel": r_tabel,
                    "p-value": 1.0, "Status": "Tidak Valid (Varian 0)"
                })
                continue
            r, p = stats.pearsonr(subset[c], total)
            rows.append({
                "Butir": c,
                "r-hitung": round(float(r), 4),
                "r-tabel": r_tabel,
                "p-value": round(float(p), 4),
                "Status": "Valid ✓" if r >= r_tabel else "Tidak Valid ✗",
            })
        except Exception:
            rows.append({
                "Butir": c, "r-hitung": 0, "r-tabel": r_tabel,
                "p-value": 1, "Status": "Error"
            })
    return pd.DataFrame(rows)


@st.cache_data
def calc_cronbach(df: pd.DataFrame, cols: list) -> Optional[float]:
    subset = df[cols].apply(pd.to_numeric, errors='coerce').dropna()
    if subset.shape[1] < 2:
        return None
    try:
        k = subset.shape[1]
        item_var = subset.var(axis=0, ddof=1).sum()
        total_var = subset.sum(axis=1).var(ddof=1)
        if total_var == 0:
            return 0.0
        return round(float((k / (k - 1)) * (1 - item_var / total_var)), 4)
    except Exception:
        return 0.0


# ── OLS & Mediation ───────────────────────────────────────────────────────────

@st.cache_data(show_spinner=False)
def ols_advanced(df: pd.DataFrame, y_col: str, X_vars: list):
    import statsmodels.api as sm
    from statsmodels.stats.outliers_influence import variance_inflation_factor

    # Konversi ke numerik untuk mendukung data hasil encoding[cite: 8]
    subset = df[[y_col] + X_vars].apply(pd.to_numeric, errors='coerce').dropna()
    X = subset[X_vars]
    y = subset[y_col]
    X_const = sm.add_constant(X)
    model = sm.OLS(y, X_const).fit()

    vif = pd.DataFrame({
        "Variabel": X_const.columns,
        "VIF": [variance_inflation_factor(X_const.values, i)
                for i in range(X_const.shape[1])]
    })
    vif = vif[vif["Variabel"] != "const"].reset_index(drop=True)
    vif["VIF"] = vif["VIF"].round(4)
    vif["Multikolinear?"] = vif["VIF"].apply(
        lambda v: "⚠️ Ya (VIF>10)" if v > 10 else "✓ Tidak"
    )

    abs_resid = np.abs(model.resid)
    glejser = sm.OLS(abs_resid, X_const).fit()

    return model, vif, glejser


def run_mediation(df: pd.DataFrame, x_col: str, m_col: str, y_col: str) -> tuple:
    import statsmodels.api as sm

    subset = df[[x_col, m_col, y_col]].apply(pd.to_numeric, errors='coerce').dropna()

    X1 = sm.add_constant(subset[[x_col]])
    m_model = sm.OLS(subset[m_col], X1).fit()

    X2 = sm.add_constant(subset[[x_col, m_col]])
    y_model = sm.OLS(subset[y_col], X2).fit()

    X3 = sm.add_constant(subset[[x_col]])
    c_model = sm.OLS(subset[y_col], X3).fit()

    a = m_model.params[x_col]
    b = y_model.params[m_col]
    sa = m_model.bse[x_col]
    sb = y_model.bse[m_col]
    indirect = a * b
    se_indirect = np.sqrt(b ** 2 * sa ** 2 + a ** 2 * sb ** 2)
    z_sobel = indirect / se_indirect if se_indirect > 0 else 0
    p_sobel = 2 * (1 - stats.norm.cdf(abs(z_sobel)))

    mediation_info = {
        "a (X→M)": round(a, 4),
        "b (M→Y|X)": round(b, 4),
        "c (total X→Y)": round(c_model.params[x_col], 4),
        "c' (direct X→Y)": round(y_model.params[x_col], 4),
        "Indirect (a×b)": round(indirect, 4),
        "SE Indirect": round(se_indirect, 4),
        "z Sobel": round(z_sobel, 4),
        "p Sobel": round(p_sobel, 4),
    }
    return m_model, y_model, c_model, mediation_info


# ── Narasi Rule-Based ─────────────────────────────────────────────────────────

def interpret_skew(sk: float) -> str:
    if abs(sk) < 0.5:
        return "distribusi mendekati simetris"
    return "distribusi condong ke kanan (positif)" if sk > 0.5 else "distribusi condong ke kiri (negatif)"


def _interpret_kurtosis(ku: float) -> str:
    if abs(ku) < 0.5:
        return "mesokurtik (mendekati normal)"
    return "leptokurtik (ekor berat)" if ku > 0.5 else "platikurtik (ekor ringan)"


def _interpret_cv(mean: float, sd: float) -> str:
    """Koefisien variasi sebagai indikator homogenitas data."""
    if mean == 0:
        return ""
    cv = abs(sd / mean) * 100
    if cv < 15:
        return "Data relatif homogen (CV < 15%)."
    elif cv < 30:
        return "Variabilitas data sedang (CV 15–30%)."
    else:
        return "Data menunjukkan variabilitas tinggi (CV > 30%)."


def narrate_descriptive(stats_df: pd.DataFrame) -> str:
    """
    Menghasilkan interpretasi deskriptif dalam format prosa ilmiah.
    Output berupa HTML (menggunakan <b> bukan **) untuk dirender
    langsung di dalam rs-narasi via unsafe_allow_html=True.
    """
    paragraphs = []
    for _, row in stats_df.iterrows():
        var    = row["Variabel"]
        mean   = row["Mean"]
        median = row.get("Median", "—")
        sd     = row["Std Dev"]
        sk     = row["Skewness"]
        ku     = row["Kurtosis"]
        n      = int(row["N"])
        vmin   = row["Min"]
        vmax   = row["Max"]

        skew_desc = interpret_skew(sk)
        kurt_desc = _interpret_kurtosis(ku)
        cv_note   = _interpret_cv(mean, sd)

        # Deteksi apakah mean ≈ median (simetri praktis)
        try:
            mean_median_diff = abs(float(mean) - float(median))
            ratio = mean_median_diff / float(sd) if float(sd) > 0 else 0
            central_note = (
                "Nilai mean dan median berdekatan, mengindikasikan distribusi yang relatif simetris."
                if ratio < 0.2
                else f"Selisih mean ({mean}) dan median ({median}) menunjukkan adanya kemiringan distribusi."
            )
        except Exception:
            central_note = ""

        p = (
            f"<b>{var}</b> memiliki nilai rata-rata (mean) sebesar {mean} "
            f"dengan standar deviasi {sd} (N = {n}). "
            f"Rentang data berada antara {vmin} hingga {vmax}. "
            f"{central_note} "
            f"Nilai skewness = {sk} menunjukkan {skew_desc}, "
            f"sedangkan kurtosis = {ku} mengindikasikan distribusi {kurt_desc}. "
            f"{cv_note}"
        ).strip()

        paragraphs.append(p)

    return "<br/><br/>".join(paragraphs)


def narrate_validity(val_df: pd.DataFrame, r_tabel: float) -> str:
    """Prosa ilmiah hasil uji validitas — output HTML."""
    n_total = len(val_df)
    n_valid = int((val_df["Status"].str.contains("Valid ✓")).sum())
    n_invalid = n_total - n_valid
    invalid_items = val_df[val_df["Status"].str.contains("Tidak Valid")]["Butir"].tolist()

    txt = (
        f"Pengujian validitas butir dilakukan menggunakan korelasi Pearson "
        f"dengan nilai r-tabel = {r_tabel}. "
        f"Dari {n_total} butir yang diuji, sebanyak <b>{n_valid} butir dinyatakan valid</b> "
        f"(r-hitung ≥ r-tabel). "
    )
    if n_invalid > 0:
        txt += (
            f"Sebanyak {n_invalid} butir tidak memenuhi kriteria validitas, "
            f"yaitu: <b>{', '.join(invalid_items)}</b>. "
            f"Butir-butir tersebut perlu ditinjau ulang atau dieliminasi dari instrumen."
        )
    else:
        txt += "Seluruh butir instrumen memenuhi kriteria validitas dan layak digunakan dalam analisis."
    return txt


def narrate_alpha(alpha: Optional[float]) -> str:
    """Prosa ilmiah hasil Cronbach Alpha — output HTML."""
    if alpha is None:
        return "Perhitungan Cronbach's Alpha tidak dapat dilakukan."
    if alpha >= 0.9:
        kat = "sangat tinggi (<i>excellent</i>)"
    elif alpha >= 0.8:
        kat = "tinggi (<i>good</i>)"
    elif alpha >= 0.7:
        kat = "cukup (<i>acceptable</i>)"
    elif alpha >= 0.6:
        kat = "kurang (<i>questionable</i>)"
    else:
        kat = "rendah (<i>poor</i>)"
    status_word = "reliabel" if alpha >= 0.7 else "tidak reliabel"
    status_html = f"<b>{status_word}</b>"
    return (
        f"Berdasarkan kriteria Ghozali (2018), instrumen dinyatakan reliabel apabila "
        f"nilai Cronbach's Alpha melebihi 0,70. Hasil analisis menunjukkan "
        f"α = <b>{alpha}</b> yang termasuk dalam kategori {kat}, "
        f"sehingga instrumen penelitian ini dinyatakan {status_html} "
        f"dan dapat digunakan dalam analisis lebih lanjut."
    )


def narrate_correlation(corr: pd.DataFrame) -> str:
    """Prosa ilmiah hasil korelasi — output HTML."""
    cols = corr.columns.tolist()
    kuat, sedang = [], []
    undefined = 0
    for i in range(len(cols)):
        for j in range(i + 1, len(cols)):
            r = corr.iloc[i, j]
            if not np.isfinite(r):
                undefined += 1
                continue
            arah = "positif" if r > 0 else "negatif"
            if abs(r) >= 0.7:
                kuat.append(f"{cols[i]} &amp; {cols[j]} (r = {r:.3f}, kuat {arah})")
            elif abs(r) >= 0.4:
                sedang.append(f"{cols[i]} &amp; {cols[j]} (r = {r:.3f}, sedang {arah})")

    parts = []
    if undefined:
        parts.append(f"{undefined} pasangan tidak dapat dihitung. Periksa variasi dan kelengkapan data.")
    if not kuat and not sedang and undefined < len(cols) * (len(cols) - 1) // 2:
        parts.append("Semua korelasi yang dapat dihitung memiliki |r| di bawah 0,40.")
    if kuat:
        parts.append(
            f"Hubungan <b>kuat</b> (|r| ≥ 0,70) ditemukan antara: {'; '.join(kuat)}."
        )
    if sedang:
        parts.append(
            f"Hubungan <b>sedang</b> (0,40 ≤ |r| &lt; 0,70) ditemukan antara: {'; '.join(sedang)}."
        )
    parts.append(
        "Pasangan variabel dengan korelasi tinggi (|r| &gt; 0,80) perlu diwaspadai "
        "sebagai potensi multikolinearitas dalam analisis regresi (Hair et al., 2019)."
        if any("kuat" in p for p in parts) else ""
    )
    return " ".join(p for p in parts if p)


# ── Session state helpers ─────────────────────────────────────────────────────

def ss_get(key: str, default=None):
    return st.session_state.get(key, default)


def require_data():
    df = ss_get("df_clean")
    if df is None:
        st.warning("⚠️ Silakan unggah data terlebih dahulu melalui menu **📁 Upload & Cleaning**.")
    return df


def require_cols(df: pd.DataFrame, include_categorical: bool = False) -> Optional[list]:
    cols = ss_get("selected_cols", [])
    if not cols and df is not None:
        cols = df.select_dtypes(include=[np.number]).columns.tolist()
        if include_categorical:
            cols += df.select_dtypes(include=['object']).columns.tolist()
            
    if not cols:
        st.warning("⚠️ Pilih minimal 1 kolom pada menu Upload & Cleaning.")
        return None
    return cols
