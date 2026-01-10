import streamlit as st
import os
import sys
import time
import shutil
from pathlib import Path
from datetime import datetime

# --- 1. CONFIG ---
st.set_page_config(page_title="Document Converter V12.0 E-Book", page_icon="📚", layout="wide")

# --- 2. SESSION STATE ---
if 'history' not in st.session_state:
    st.session_state['history'] = []
if 'uploader_key' not in st.session_state:
    st.session_state['uploader_key'] = 0

# --- 3. IMPORTS ---
try:
    from pdf2docx import Converter
    from docx import Document
    import fitz  # PyMuPDF (這是強大的核心，支援 PDF 同 E-Book)
    from docx2pdf import convert as docx2pdf_convert
    from fpdf import FPDF
    from moviepy.editor import VideoFileClip, AudioFileClip
    from PIL import Image
    import pillow_heif
    import pandas as pd
    
    pillow_heif.register_heif_opener()
    
except ImportError as e:
    st.error(f"System Error: {e}")
    st.stop()

# --- 4. CSS (黑白分明風格 - 保持 V10.2/V11 標準) ---
st.markdown("""
<style>
    /* 全局背景 */
    .stApp, [data-testid="stAppViewContainer"], [data-testid="stHeader"] {
        background-color: #ffffff !important;
    }
    h1, h2, h3, h4, h5, h6, p, div, span, label, li {
        color: #000000 !important;
    }

    /* Logo */
    [data-testid="stSidebar"] { background-color: #f8f8f8 !important; }
    [data-testid="stSidebar"] [data-testid="stButton"] button {
        background-color: transparent !important;
        border: none !important;
    }
    [data-testid="stSidebar"] [data-testid="stButton"] button p {
        font-size: 40px !important;
        font-weight: 900 !important;
        font-family: sans-serif !important;
        color: #000000 !important;
        line-height: 1.0 !important;
        text-transform: uppercase;
    }

    /* Upload 區域 */
    [data-testid="stFileUploader"] section {
        background-color: #ffffff !important;
        border: 2px dashed #000000 !important;
    }
    [data-testid="stFileUploader"] section span, 
    [data-testid="stFileUploader"] section div, 
    [data-testid="stFileUploader"] section small {
        color: #000000 !important;
    }

    /* 按鈕與圖標 (黑底白字 + Icon 反白) */
    button, 
    [data-testid="stHeader"] button,
    [data-testid="stFileUploader"] button {
        background-color: #000000 !important;
        border: 1px solid #000000 !important;
        border-radius: 6px !important;
    }
    button p, button div, button span {
        color: #ffffff !important;
        -webkit-text-fill-color: #ffffff !important;
    }
    /* Icon Filter */
    button svg, 
    [data-testid="stHeader"] button svg,
    [data-testid="stFileUploaderDeleteBtn"] svg {
        filter: brightness(0) invert(1) !important;
    }
    /* Hover */
    button:hover, [data-testid="stHeader"] button:hover {
        background-color: #333333 !important;
        border-color: #333333 !important;
    }
    button:hover svg, button:hover p {
        filter: brightness(0) invert(1) !important;
        color: #ffffff !important;
    }

    /* 選單 & 狀態 */
    div[data-baseweb="select"] > div, ul[data-baseweb="menu"] {
        background-color: #ffffff !important;
        border: 1px solid #000000 !important;
    }
    li[role="option"] {
        background-color: #ffffff !important;
        color: #000000 !important;
    }
    li[role="option"]:hover {
        background-color: #e0e0e0 !important;
    }
    
    .status-tag {
        font-weight: bold;
        padding: 4px 8px;
        border-radius: 4px;
        font-size: 0.8em;
    }
    .status-success { color: #006400 !important; background-color: #e6ffe6; border: 1px solid #006400; }
    .status-fail { color: #8b0000 !important; background-color: #ffe6e6; border: 1px solid #8b0000; }
    
    [data-testid="stProgress"] > div > div { background-color: #000000 !important; }

</style>
""", unsafe_allow_html=True)

# --- HELPER FUNCTIONS ---
def safe_rerun():
    if hasattr(st, "rerun"): st.rerun()
    else: st.experimental_rerun()

def reset_app():
    if os.path.exists("temp_files"):
        try: shutil.rmtree("temp_files")
        except: pass
    st.session_state['uploader_key'] += 1
    safe_rerun()

def save_file(uploaded_file):
    if not os.path.exists("temp_files"):
        os.makedirs("temp_files")
    file_path = os.path.join("temp_files", uploaded_file.name)
    with open(file_path, "wb") as f:
        f.write(uploaded_file.getbuffer())
    return os.path.abspath(file_path)

def update_history(file_name, conversion_desc, output_path, status="Success"):
    new_record = {
        "name": file_name,
        "desc": conversion_desc,
        "path": output_path,
        "time": datetime.now().strftime("%H:%M"),
        "status": status
    }
    st.session_state['history'].insert(0, new_record)
    if len(st.session_state['history']) > 10:
        st.session_state['history'].pop()

def simulate_progress():
    progress_bar = st.progress(0)
    status_text = st.empty()
    for i in range(101):
        time.sleep(0.005)
        progress_bar.progress(i)
        status_text.text(f"Processing... {i}%")
    status_text.empty()
    return progress_bar

# --- V12.0 LOGIC MATRIX (新增 Ebook 支援) ---
def get_valid_conversions(input_ext):
    matrix = {
        # Document
        '.pdf':  ['.docx', '.txt'],
        '.docx': ['.pdf', '.txt'],
        '.txt':  ['.pdf', '.docx'],
        
        # Audio
        '.mp3': ['.wav', '.m4a'],
        '.wav': ['.mp3', '.m4a'],
        '.m4a': ['.mp3', '.wav'],
        
        # Video
        '.mp4': ['.mp3', '.wav', '.m4a', '.mov'],
        '.mov': ['.mp3', '.wav', '.m4a', '.mp4'],
        
        # Image
        '.jpg':  ['.png', '.pdf'],
        '.jpeg': ['.png', '.pdf'],
        '.png':  ['.jpg', '.pdf'],
        '.heic': ['.jpg', '.png', '.pdf'],
        
        # Spreadsheet
        '.xlsx': ['.csv'],
        '.csv':  ['.xlsx'],

        # 🔥 E-Book Formats (New in V12) 🔥
        '.epub': ['.pdf', '.txt'],
        '.mobi': ['.pdf', '.txt'],
        '.azw3': ['.pdf', '.txt'],
        '.fb2':  ['.pdf', '.txt'],
        '.cbz':  ['.pdf'] # 漫畫書通常轉 PDF
    }
    return matrix.get(input_ext, [])

# --- CONVERTERS ---
# 1. 新增 E-book Converter (利用 PyMuPDF 強大功能)
def convert_ebook(file_path, out_ext):
    out_file = os.path.splitext(file_path)[0] + out_ext
    doc = fitz.open(file_path) # fitz 支援打開 epub, mobi, fb2, cbz
    
    if out_ext == '.pdf':
        # 將電子書轉為 PDF (PyMuPDF 內建功能)
        pdf_bytes = doc.convert_to_pdf()
        with open(out_file, "wb") as f:
            f.write(pdf_bytes)
    elif out_ext == '.txt':
        # 提取文字
        text = "".join([p.get_text() for p in doc])
        with open(out_file, "w", encoding="utf-8") as f:
            f.write(text)
            
    doc.close()
    return out_file

# 2. 舊有的 Converters
def convert_doc(file_path, in_ext, out_ext):
    out_file = os.path.splitext(file_path)[0] + out_ext
    if in_ext == '.pdf' and out_ext == '.docx':
        cv = Converter(file_path)
        cv.convert(out_file)
        cv.close()
    elif in_ext == '.docx' and out_ext == '.pdf':
        if sys.platform == "darwin": docx2pdf_convert(file_path, out_file)
        else: docx2pdf_convert(file_path, out_file)
    elif in_ext == '.pdf' and out_ext == '.txt':
        doc = fitz.open(file_path)
        text = "".join([p.get_text() for p in doc])
        with open(out_file, "w", encoding="utf-8") as f: f.write(text)
    elif in_ext == '.docx' and out_ext == '.txt':
        doc = Document(file_path)
        full_text = []
        for p in doc.paragraphs: full_text.append(p.text)
        for t in doc.tables:
            for r in t.rows: full_text.append(" | ".join([c.text for c in r.cells]))
        with open(out_file, "w", encoding="utf-8") as f: f.write("\n".join(full_text))
    elif in_ext == '.txt' and out_ext == '.docx':
        doc = Document()
        with open(file_path, "r", encoding="utf-8") as f: doc.add_paragraph(f.read())
        doc.save(out_file)
    elif in_ext == '.txt' and out_ext == '.pdf':
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Arial", size=12)
        with open(file_path, "r", encoding="utf-8") as f:
            for x in f: pdf.cell(200, 10, txt=x.encode('latin-1','replace').decode('latin-1'), ln=1)
        pdf.output(out_file)
    return out_file

def convert_av(file_path, out_ext, is_video):
    out_file = os.path.splitext(file_path)[0] + out_ext
    clip = VideoFileClip(file_path) if is_video else AudioFileClip(file_path)
    if out_ext in ['.mp3', '.wav', '.m4a']:
        audioclip = clip.audio if is_video else clip
        audioclip.write_audiofile(out_file, logger=None)
    elif out_ext in ['.mp4', '.mov']:
        clip.write_videofile(out_file, codec='libx264', audio_codec='aac', logger=None)
    clip.close()
    return out_file

def convert_img(file_path, out_ext):
    out_file = os.path.splitext(file_path)[0] + out_ext
    img = Image.open(file_path)
    if img.mode in ("RGBA", "P") and out_ext in ['.jpg','.jpeg']: img = img.convert("RGB")
    if out_ext == '.pdf':
        if img.mode == "RGBA": img = img.convert("RGB")
        img.save(out_file, "PDF", resolution=100.0)
    else: img.save(out_file)
    return out_file

def convert_sheet(file_path, in_ext, out_ext):
    out_file = os.path.splitext(file_path)[0] + out_ext
    if in_ext == '.csv': pd.read_csv(file_path).to_excel(out_file, index=False)
    elif in_ext == '.xlsx': pd.read_excel(file_path).to_csv(out_file, index=False)
    return out_file

# --- MAIN UI ---
def main():
    if st.sidebar.button("DOCUMENT\nCONVERTER", key="logo_reset", use_container_width=True):
        reset_app()
    
    st.sidebar.info("V12.0 E-Book Edition")
    
    # 🔥 更新上傳支援列表，加入 E-book 格式
    file = st.sidebar.file_uploader("Upload File", 
        type=['pdf','docx','txt','mp4','mov','mp3','wav','m4a','jpg','png','jpeg','heic','xlsx','csv',
              'epub', 'mobi', 'azw3', 'fb2', 'cbz'], # 加咗呢啲
        key=f"uploader_{st.session_state['uploader_key']}")
    
    st.title("UNIVERSAL CONVERTER")
    
    if not file:
        st.write("System Ready. Please upload a file from the sidebar.")
    
    if file:
        ext = Path(file.name).suffix.lower()
        if ext == '.jpeg': ext = '.jpg'
        
        st.write(f"#### 📂 Detected: **{ext}**")
        st.markdown("---")
        
        valid_targets = get_valid_conversions(ext)
        
        # 🔥 更新分類表，加入 Ebook
        FORMAT_MAP = {
            "Document": ['.pdf', '.docx', '.txt'],
            "Audio": ['.mp3', '.wav', '.m4a'],
            "Video": ['.mp4', '.mov'],
            "Image": ['.jpg', '.png', '.pdf'],
            "Spreadsheet": ['.xlsx', '.csv'],
            "Ebook": ['.pdf', '.txt'] # Ebook 主要轉呢兩樣
        }
        
        # 智能預選分類
        default_cat = "Document"
        if ext in ['.mp3', '.wav', '.m4a']: default_cat = "Audio"
        elif ext in ['.mp4', '.mov']: default_cat = "Video"
        elif ext in ['.jpg', '.png', '.jpeg', '.heic']: default_cat = "Image"
        elif ext in ['.xlsx', '.csv']: default_cat = "Spreadsheet"
        elif ext in ['.epub', '.mobi', '.azw3', '.fb2', '.cbz']: default_cat = "Ebook" # 新增
        
        cat_keys = list(FORMAT_MAP.keys())
        default_idx = cat_keys.index(default_cat) if default_cat in cat_keys else 0

        col_cat, col_fmt = st.columns(2)
        with col_cat:
            category = st.selectbox("1. Select Category", cat_keys, index=default_idx)
        
        with col_fmt:
            cat_formats = FORMAT_MAP[category]
            filtered_options = [f for f in cat_formats if f in valid_targets]
            
            if not filtered_options:
                target = st.selectbox("2. Convert to Format", ["⚠️ Not Available"], disabled=True)
                can_convert = False
            else:
                target = st.selectbox("2. Convert to Format", filtered_options)
                can_convert = True

        st.markdown("---")

        if can_convert:
            if st.button("START CONVERSION"):
                prog_bar = simulate_progress()
                with st.spinner("Processing..."):
                    path = save_file(file)
                    try:
                        out = None
                        if category == 'Document': out = convert_doc(path, ext, target)
                        elif category == 'Audio': out = convert_av(path, target, False)
                        elif category == 'Video': out = convert_av(path, target, True)
                        elif category == 'Image': out = convert_img(path, target)
                        elif category == 'Spreadsheet': out = convert_sheet(path, ext, target)
                        # 新增 Ebook 處理
                        elif category == 'Ebook': out = convert_ebook(path, target)
                        
                        if out:
                            prog_bar.progress(100)
                            st.success("✅ Conversion Complete!")
                            
                            label_text = f"DOWNLOAD NOW ({target})"
                            with open(out, "rb") as f:
                                st.download_button(
                                    label=label_text,
                                    data=f,
                                    file_name=os.path.basename(out),
                                    mime="application/octet-stream"
                                )
                            
                            desc = f"{ext} ➝ {target}"
                            update_history(file.name, desc, out, status="✅ Success")
                        
                        try: os.remove(path)
                        except: pass
                        
                    except Exception as e:
                        st.error(f"❌ Conversion Failed: {e}")
                        update_history(file.name, f"{ext} ➝ {target}", None, status="❌ Failed")
        else:
            st.warning(f"⚠️ Cannot convert **{ext}** to any format in **{category}**. Please select a different category.")

    if st.session_state['history']:
        st.markdown("### ⏳ History & Status")
        for idx, item in enumerate(st.session_state['history']):
            col_btn, col_status = st.columns([3, 1])
            with col_btn:
                if item['path'] and os.path.exists(item['path']):
                    with open(item['path'], "rb") as f:
                        st.download_button(
                            label=f"Download: {item['name']}",
                            data=f,
                            file_name=os.path.basename(item['path']),
                            key=f"hist_btn_{idx}"
                        )
                else:
                    st.button(f"Expired: {item['name']}", disabled=True, key=f"hist_dead_{idx}")
            with col_status:
                if "Success" in item['status']:
                    st.markdown(f'<div class="status-tag status-success">{item["status"]}</div>', unsafe_allow_html=True)
                else:
                    st.markdown(f'<div class="status-tag status-fail">{item["status"]}</div>', unsafe_allow_html=True)
            st.markdown("<hr style='margin: 5px 0; border-top: 1px solid #eee;'>", unsafe_allow_html=True)

if __name__ == "__main__":
    main()