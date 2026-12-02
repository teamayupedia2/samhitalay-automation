FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py settings.env catalog.json links.txt ./
COPY books ./books
# mount your PDFs at /app/pdfs and a volume at /app/.pdf_cache
CMD ["python", "pdf_import.py", "auto"]
