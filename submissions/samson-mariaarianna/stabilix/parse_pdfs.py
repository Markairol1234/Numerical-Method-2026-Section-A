import os
from PyPDF2 import PdfReader

def extract_pdf_to_text(pdf_path, output_path):
    """Extract text from a PDF file and save it as a parse text file."""
    try:
        reader = PdfReader(pdf_path)
        text_parts = []
        text_parts.append(f"=== PARSED FILE: {os.path.basename(pdf_path)} ===")
        text_parts.append(f"Total Pages: {len(reader.pages)}")
        text_parts.append("=" * 60)
        text_parts.append("")
        
        for i, page in enumerate(reader.pages):
            text_parts.append(f"--- Page {i + 1} ---")
            page_text = page.extract_text()
            if page_text:
                text_parts.append(page_text)
            else:
                text_parts.append("[No extractable text on this page]")
            text_parts.append("")
        
        text_parts.append("=" * 60)
        text_parts.append("=== END OF PARSED FILE ===")
        
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(text_parts))
        
        print(f"Successfully parsed: {pdf_path} -> {output_path}")
        return True
    except Exception as e:
        print(f"Error parsing {pdf_path}: {e}")
        return False


if __name__ == "__main__":
    downloads_dir = "c:/Users/user/Downloads"
    output_dir = "C:/Users/user/Desktop/__FINAL PROJECT"
    
    pdf_files = [
        "asce.7.2002.pdf"
    ]
    
    os.makedirs(output_dir, exist_ok=True)
    
    for pdf_file in pdf_files:
        pdf_path = os.path.join(downloads_dir, pdf_file)
        if not os.path.exists(pdf_path):
            print(f"File not found: {pdf_path}")
            continue
        
        base_name = os.path.splitext(pdf_file)[0]
        output_path = os.path.join(output_dir, f"{base_name}_parsed.txt")
        
        extract_pdf_to_text(pdf_path, output_path)