#!/usr/bin/env python3
import os
import io
import shutil
import gc
import logging
import time
from pathlib import Path
from typing import List, Optional
from contextlib import asynccontextmanager

import cv2
import numpy as np
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from PIL import Image, ImageEnhance, ImageFilter
import pytesseract
import easyocr
import pdf2image
from docx import Document
import PyPDF2

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

SCRIPT_DIR = Path(__file__).parent.absolute()
MODELS_DIR = SCRIPT_DIR / "models"
TEMP_DIR = SCRIPT_DIR / "temp"
UPLOADS_DIR = SCRIPT_DIR / "uploads"
CACHE_DIR = SCRIPT_DIR / "cache"

for directory in [MODELS_DIR, TEMP_DIR, UPLOADS_DIR, CACHE_DIR]:
    directory.mkdir(exist_ok=True, parents=True)

easyocr_reader = None
tesseract_configs = {}
supported_formats = {
    'images': ['.jpg', '.jpeg', '.png', '.bmp', '.tiff', '.tif', '.webp'],
    'documents': ['.pdf', '.docx', '.doc'],
    'all': ['.jpg', '.jpeg', '.png', '.bmp', '.tiff', '.tif', '.webp', '.pdf', '.docx', '.doc']
}

def cleanup_temp_files():
    try:
        current = time.time()
        for f in TEMP_DIR.glob("*"):
            if f.is_file() and (current - f.stat().st_mtime) > 3600:
                f.unlink()
    except Exception as e:
        logger.warning(f"Cleanup: {e}")

def initialize_engines():
    global easyocr_reader, tesseract_configs
    
    try:
        easyocr_reader = easyocr.Reader(
            ['en'], gpu=False, 
            model_storage_directory=str(MODELS_DIR / "easyocr"),
            download_enabled=True
        )
    except Exception as e:
        logger.error(f"EasyOCR init failed: {e}")
        easyocr_reader = None
    
    tesseract_configs = {
        'primary': r'--oem 3 --psm 6 -l eng',
        'secondary': r'--oem 3 --psm 4 -l eng',
        'layout': r'--oem 3 --psm 3 -l eng',
        'single_block': r'--oem 3 --psm 7 -l eng'
    }
    
    try:
        version = pytesseract.get_tesseract_version()
        logger.info(f"Tesseract {version} ready")
    except Exception as e:
        logger.error(f"Tesseract error: {e}")

@asynccontextmanager
async def lifespan(app: FastAPI):
    cleanup_temp_files()
    initialize_engines()
    yield
    cleanup_temp_files()

app = FastAPI(
    title="xsukax Offline English OCR",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)

def create_temp_file(suffix="", content=None):
    try:
        timestamp = int(time.time() * 1000000)
        temp_path = TEMP_DIR / f"ocr_{timestamp}{suffix}"
        if content:
            temp_path.write_bytes(content)
        return temp_path
    except Exception as e:
        raise HTTPException(500, f"Temp file error: {e}")

def cleanup_file(path):
    for _ in range(3):
        try:
            if path and path.exists():
                path.unlink()
            return True
        except:
            time.sleep(0.1)
            gc.collect()
    return False

def enhance_image(image):
    try:
        if isinstance(image, np.ndarray):
            image = Image.fromarray(image)
        if image.mode != 'RGB':
            image = image.convert('RGB')
        
        image = ImageEnhance.Contrast(image).enhance(1.8)
        image = ImageEnhance.Sharpness(image).enhance(2.0)
        gray = np.array(image.convert('L'))
        
        denoised = cv2.fastNlMeansDenoising(gray, h=10)
        kernel = np.ones((1, 1), np.uint8)
        processed = cv2.morphologyEx(denoised, cv2.MORPH_CLOSE, kernel)
        binary = cv2.adaptiveThreshold(processed, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2)
        
        return Image.fromarray(binary)
    except:
        return image

def extract_easyocr(image):
    if not easyocr_reader:
        return None
    try:
        img_array = np.array(image) if isinstance(image, Image.Image) else image
        results = easyocr_reader.readtext(
            img_array, detail=1, paragraph=True,
            width_ths=0.8, height_ths=0.7
        )
        return ' '.join([text.strip() for _, text, conf in results if conf > 0.5 and text.strip()])
    except:
        return None

def extract_tesseract(image):
    for config in tesseract_configs.values():
        try:
            text = pytesseract.image_to_string(image, config=config, timeout=30)
            if text.strip():
                return text.strip()
        except:
            continue
    return None

def extract_from_image(path):
    try:
        image = enhance_image(Image.open(path))
        
        text_easyocr = extract_easyocr(image)
        text_tesseract = extract_tesseract(image)
        
        results = {}
        if text_easyocr:
            results['easyocr'] = text_easyocr
        if text_tesseract:
            results['tesseract'] = text_tesseract
        
        best = text_easyocr or text_tesseract or ""
        if text_tesseract and len(text_tesseract) > len(best):
            best = text_tesseract
        
        return best, results
    except Exception as e:
        return "", {"error": str(e)}

def extract_from_pdf(path):
    extracted = []
    temp_files = []
    
    try:
        with open(path, 'rb') as f:
            reader = PyPDF2.PdfReader(f)
            direct = []
            for i, page in enumerate(reader.pages):
                try:
                    text = page.extract_text().strip()
                    if text and len(text) > 50:
                        direct.append(f"Page {i+1}:\n{text}")
                except:
                    pass
            
            if direct and len('\n'.join(direct)) > 100:
                return '\n\n'.join(direct), {'method': 'direct'}
    except:
        pass
    
    try:
        pages = pdf2image.convert_from_path(path, dpi=300, output_folder=str(TEMP_DIR), fmt='png')
        
        for i, page_img in enumerate(pages):
            try:
                temp_path = create_temp_file(f"_p{i}.png")
                page_img.save(temp_path, 'PNG')
                temp_files.append(temp_path)
                
                text, _ = extract_from_image(temp_path)
                if text.strip():
                    extracted.append(f"Page {i+1}:\n{text}")
            except:
                pass
            finally:
                del page_img
                gc.collect()
        
        return '\n\n'.join(extracted), {'method': 'ocr'}
    except Exception as e:
        return "", {"error": str(e)}
    finally:
        for f in temp_files:
            cleanup_file(f)

def extract_from_docx(path):
    try:
        doc = Document(path)
        parts = []
        
        for p in doc.paragraphs:
            if p.text.strip():
                parts.append(p.text)
        
        for table in doc.tables:
            for row in table.rows:
                row_text = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if row_text:
                    parts.append(' | '.join(row_text))
        
        return '\n'.join(parts), {'method': 'docx', 'paragraphs': len(doc.paragraphs)}
    except Exception as e:
        return "", {"error": str(e)}

@app.get("/")
async def root():
    return {
        "name": "xsukax Offline English OCR",
        "version": "1.0.0",
        "status": "online",
        "formats": supported_formats['all'],
        "engines": ["EasyOCR", "Tesseract"]
    }

@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "easyocr": easyocr_reader is not None,
        "tesseract": len(tesseract_configs) > 0
    }

@app.post("/extract-text")
async def extract_text(file: UploadFile = File(...)):
    if not file:
        raise HTTPException(400, "No file")
    
    ext = Path(file.filename).suffix.lower()
    if ext not in supported_formats['all']:
        raise HTTPException(400, f"Unsupported format: {ext}")
    
    temp_path = None
    try:
        content = await file.read()
        temp_path = create_temp_file(ext, content)
        
        text = ""
        details = {}
        
        if ext in supported_formats['images']:
            text, details = extract_from_image(temp_path)
        elif ext == '.pdf':
            text, details = extract_from_pdf(temp_path)
        elif ext in ['.docx', '.doc']:
            text, details = extract_from_docx(temp_path)
        
        return JSONResponse({
            "success": True,
            "filename": file.filename,
            "text": text.strip(),
            "length": len(text.strip()),
            "details": details
        })
    except Exception as e:
        raise HTTPException(500, str(e))
    finally:
        if temp_path:
            cleanup_file(temp_path)

@app.post("/extract-text-batch")
async def extract_batch(files: List[UploadFile] = File(...)):
    if not files:
        raise HTTPException(400, "No files")
    if len(files) > 10:
        raise HTTPException(400, "Max 10 files")
    
    results = []
    temps = []
    
    try:
        for file in files:
            temp_path = None
            try:
                ext = Path(file.filename).suffix.lower()
                if ext not in supported_formats['all']:
                    results.append({"filename": file.filename, "success": False, "error": "Unsupported"})
                    continue
                
                content = await file.read()
                temp_path = create_temp_file(ext, content)
                temps.append(temp_path)
                
                text = ""
                details = {}
                
                if ext in supported_formats['images']:
                    text, details = extract_from_image(temp_path)
                elif ext == '.pdf':
                    text, details = extract_from_pdf(temp_path)
                elif ext in ['.docx', '.doc']:
                    text, details = extract_from_docx(temp_path)
                
                results.append({
                    "filename": file.filename,
                    "success": True,
                    "extracted_text": text.strip(),
                    "text_length": len(text.strip()),
                    "processing_details": details
                })
            except Exception as e:
                results.append({"filename": file.filename, "success": False, "error": str(e)})
    finally:
        for t in temps:
            cleanup_file(t)
    
    return JSONResponse({
        "success": True,
        "total_files": len(files),
        "processed_files": len(results),
        "results": results
    })

@app.get("/cleanup")
async def cleanup():
    cleanup_temp_files()
    return {"status": "cleaned", "remaining": len(list(TEMP_DIR.glob("*")))}

if __name__ == "__main__":
    import uvicorn
    print("xsukax Offline English OCR Server")
    print("http://localhost:8000")
    uvicorn.run("ocr_api:app", host="0.0.0.0", port=8000, reload=False, log_level="info")