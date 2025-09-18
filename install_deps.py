#!/usr/bin/env python3
import subprocess
import sys
import os
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent.absolute()
MODELS_DIR = SCRIPT_DIR / "models"
TEMP_DIR = SCRIPT_DIR / "temp"
UPLOADS_DIR = SCRIPT_DIR / "uploads"
CACHE_DIR = SCRIPT_DIR / "cache"

def run_command(command):
    try:
        subprocess.run(command, shell=True, check=True, capture_output=True, text=True)
        print(f"✔ {command}")
        return True
    except subprocess.CalledProcessError as e:
        print(f"✗ {command}: {e.stderr}")
        return False

def create_directories():
    directories = [MODELS_DIR, TEMP_DIR, UPLOADS_DIR, CACHE_DIR, 
                  MODELS_DIR / "easyocr", MODELS_DIR / "tesseract"]
    for dir_path in directories:
        dir_path.mkdir(exist_ok=True, parents=True)

def install_system_deps():
    if sys.platform.startswith('linux'):
        commands = [
            "sudo apt-get update",
            "sudo apt-get install -y tesseract-ocr tesseract-ocr-eng libtesseract-dev poppler-utils"
        ]
        for cmd in commands:
            run_command(cmd)
    elif sys.platform.startswith('darwin'):
        run_command("brew install tesseract poppler")
    elif sys.platform.startswith('win'):
        print("Windows: Install Tesseract and Poppler manually")

def install_packages():
    packages = [
        "fastapi>=0.104.1", "uvicorn[standard]>=0.24.0", "python-multipart>=0.0.6",
        "pillow>=10.0.0", "pytesseract>=0.3.10", "easyocr>=1.7.0", 
        "pdf2image>=3.0.1", "python-docx>=0.8.11", "PyPDF2>=3.0.1",
        "opencv-python>=4.8.0", "numpy>=1.24.0", "torch>=2.0.0", 
        "torchvision>=0.15.0", "aiofiles>=23.0.0"
    ]
    for pkg in packages:
        run_command(f"{sys.executable} -m pip install {pkg}")

def setup_easyocr():
    os.environ['EASYOCR_MODULE_PATH'] = str(MODELS_DIR / "easyocr")
    try:
        import easyocr
        easyocr.Reader(['en'], gpu=False, model_storage_directory=str(MODELS_DIR / "easyocr"))
        return True
    except Exception as e:
        print(f"✗ EasyOCR setup failed: {e}")
        return False

def test_installation():
    try:
        import pytesseract
        import easyocr
        from PIL import Image
        import pdf2image
        import cv2
        print(f"✔ Tesseract: {pytesseract.get_tesseract_version()}")
        if 'eng' in pytesseract.get_languages():
            print("✔ English language pack ready")
        easyocr.Reader(['en'], gpu=False, model_storage_directory=str(MODELS_DIR / "easyocr"))
        print("✔ All components operational")
        return True
    except Exception as e:
        print(f"✗ Test failed: {e}")
        return False

def main():
    print("xsukax Offline English OCR Setup")
    print("=" * 40)
    
    create_directories()
    if not sys.platform.startswith('win'):
        install_system_deps()
    install_packages()
    setup_easyocr()
    
    config = f"""[PATHS]
SCRIPT_DIR = {SCRIPT_DIR}
MODELS_DIR = {MODELS_DIR}
TEMP_DIR = {TEMP_DIR}
UPLOADS_DIR = {UPLOADS_DIR}
CACHE_DIR = {CACHE_DIR}

[OCR]
LANGUAGE = English
GPU = False
MAX_FILE_SIZE = 52428800
MAX_FILES = 10
"""
    (SCRIPT_DIR / "config.ini").write_text(config)
    
    if test_installation():
        print("\n✔ xsukax Offline English OCR ready")
        print(f"📁 Installation: {SCRIPT_DIR}")
        print("🚀 Run: python ocr_api.py")
        return True
    return False

if __name__ == "__main__":
    sys.exit(0 if main() else 1)