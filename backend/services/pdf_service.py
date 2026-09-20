import fitz
import re

def clean_text(text: str):
    return re.sub(r'\s+', ' ', text)


def extract_text_from_pdf(file_bytes):
    text = ""

    pdf = fitz.open(stream=file_bytes, filetype="pdf")

    for page in pdf:
        text += page.get_text()

    # 🔥 CLEAN HERE
    text = clean_text(text)

    return text.strip()