import os
import asyncio
from typing import List, Union
from PIL import Image
from PyPDF2 import PdfReader, PdfWriter
from pypdf import PdfReader as PyPdfReader, PdfWriter as PyPdfWriter
from pdf2image import convert_from_path
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter, A4
from reportlab.lib.utils import ImageReader
from docx import Document
from docx.shared import Inches
import io

class PDFOperations:
    def __init__(self):
        self.temp_dir = "temp_files"
        os.makedirs(self.temp_dir, exist_ok=True)
    
    async def images_to_pdf(self, image_paths: List[str]) -> str:
        """Конвертация изображений в PDF"""
        try:
            output_path = os.path.join(self.temp_dir, f"images_to_pdf_{os.getpid()}.pdf")
            
            c = canvas.Canvas(output_path, pagesize=A4)
            width, height = A4
            
            for image_path in image_paths:
                try:
                    with Image.open(image_path) as img:
                        if img.mode != 'RGB':
                            img = img.convert('RGB')
                        
                        img_width, img_height = img.size
                        scale = min(width / img_width, height / img_height)
                        new_width = img_width * scale
                        new_height = img_height * scale
                        
                        x = (width - new_width) / 2
                        y = (height - new_height) / 2
                        
                        c.drawImage(image_path, x, y, new_width, new_height)
                        c.showPage()
                        
                except Exception as e:
                    print(f"Ошибка при обработке изображения {image_path}: {e}")
                    continue
            
            c.save()
            return output_path
            
        except Exception as e:
            raise Exception(f"Ошибка при создании PDF из изображений: {str(e)}")
    
    async def pdf_to_images(self, pdf_path: str) -> List[str]:
        """Конвертация PDF в изображения"""
        try:
            images = convert_from_path(pdf_path, dpi=200)
            output_paths = []
            
            for i, image in enumerate(images):
                output_path = os.path.join(self.temp_dir, f"pdf_to_image_{os.getpid()}_{i+1}.png")
                image.save(output_path, 'PNG')
                output_paths.append(output_path)
            
            return output_paths
            
        except Exception as e:
            raise Exception(f"Ошибка при конвертации PDF в изображения: {str(e)}")
    
    async def split_pdf(self, pdf_path: str, pages_spec: str) -> List[str]:
        """Разделение PDF на отдельные страницы"""
        try:
            reader = PyPdfReader(pdf_path)
            total_pages = len(reader.pages)
            output_paths = []
            
            if pages_spec.lower() == "все":
                for page_num in range(total_pages):
                    writer = PyPdfWriter()
                    writer.add_page(reader.pages[page_num])
                    
                    output_path = os.path.join(self.temp_dir, f"split_page_{page_num + 1}_{os.getpid()}.pdf")
                    with open(output_path, 'wb') as output_file:
                        writer.write(output_file)
                    output_paths.append(output_path)
            else:
                page_ranges = self._parse_page_ranges(pages_spec, total_pages)
                
                for i, page_range in enumerate(page_ranges):
                    writer = PyPdfWriter()
                    for page_num in page_range:
                        if 1 <= page_num <= total_pages:
                            writer.add_page(reader.pages[page_num - 1])
                    
                    if writer.pages:
                        output_path = os.path.join(self.temp_dir, f"split_range_{i+1}_{os.getpid()}.pdf")
                        with open(output_path, 'wb') as output_file:
                            writer.write(output_file)
                        output_paths.append(output_path)
            
            return output_paths
            
        except Exception as e:
            raise Exception(f"Ошибка при разделении PDF: {str(e)}")
    
    def _parse_page_ranges(self, pages_spec: str, total_pages: int) -> List[List[int]]:
        """Парсинг спецификации страниц"""
        ranges = []
        parts = pages_spec.split(',')
        
        for part in parts:
            part = part.strip()
            if '-' in part:
                start, end = map(int, part.split('-'))
                ranges.append(list(range(start, end + 1)))
            else:
                page_num = int(part)
                ranges.append([page_num])
        
        return ranges
    
    async def merge_pdfs(self, pdf_paths: List[str]) -> str:
        """Объединение PDF файлов"""
        try:
            writer = PyPdfWriter()
            output_path = os.path.join(self.temp_dir, f"merged_{os.getpid()}.pdf")
            
            for pdf_path in pdf_paths:
                reader = PyPdfReader(pdf_path)
                for page in reader.pages:
                    writer.add_page(page)
            
            with open(output_path, 'wb') as output_file:
                writer.write(output_file)
            
            return output_path
            
        except Exception as e:
            raise Exception(f"Ошибка при объединении PDF: {str(e)}")
    
    async def compress_pdf(self, pdf_path: str) -> str:
        """Сжатие PDF файла"""
        try:
            reader = PyPdfReader(pdf_path)
            writer = PyPdfWriter()
            
            for page in reader.pages:
                page.compress_content_streams()
                writer.add_page(page)
            
            output_path = os.path.join(self.temp_dir, f"compressed_{os.getpid()}.pdf")
            with open(output_path, 'wb') as output_file:
                writer.write(output_file)
            
            return output_path
            
        except Exception as e:
            raise Exception(f"Ошибка при сжатии PDF: {str(e)}")
    
    async def word_to_pdf(self, word_path: str) -> str:
        """Конвертация Word документа в PDF"""
        try:
            doc = Document(word_path)
            
            output_path = os.path.join(self.temp_dir, f"word_to_pdf_{os.getpid()}.pdf")
            c = canvas.Canvas(output_path, pagesize=A4)
            width, height = A4
            
            y_position = height - 50
            line_height = 20
            
            for paragraph in doc.paragraphs:
                if y_position < 50:  # Новая страница
                    c.showPage()
                    y_position = height - 50
                
                text = paragraph.text.strip()
                if text:
                    lines = text.split('\n')
                    for line in lines:
                        if y_position < 50:
                            c.showPage()
                            y_position = height - 50
                        
                        c.drawString(50, y_position, line[:80])  # Ограничиваем длину строки
                        y_position -= line_height
            
            c.save()
            return output_path
            
        except Exception as e:
            raise Exception(f"Ошибка при конвертации Word в PDF: {str(e)}")
    
    async def pdf_to_word(self, pdf_path: str) -> str:
        """Конвертация PDF в Word документ"""
        try:
            images = convert_from_path(pdf_path, dpi=200)
            
            doc = Document()
            output_path = os.path.join(self.temp_dir, f"pdf_to_word_{os.getpid()}.docx")
            
            for i, image in enumerate(images):
                img_path = os.path.join(self.temp_dir, f"temp_img_{i}_{os.getpid()}.png")
                image.save(img_path, 'PNG')
                
                paragraph = doc.add_paragraph()
                run = paragraph.runs[0] if paragraph.runs else paragraph.add_run()
                run.add_picture(img_path, width=Inches(6))
                
                os.remove(img_path)
            
            doc.save(output_path)
            return output_path
            
        except Exception as e:
            raise Exception(f"Ошибка при конвертации PDF в Word: {str(e)}")
    
    def cleanup_temp_files(self):
        """Очистка временных файлов"""
        try:
            for filename in os.listdir(self.temp_dir):
                file_path = os.path.join(self.temp_dir, filename)
                if os.path.isfile(file_path):
                    os.remove(file_path)
        except Exception as e:
            print(f"Ошибка при очистке временных файлов: {e}")
