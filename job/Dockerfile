FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir requests
COPY sanity_guard.py sanity_ai_daily.py sanskrit_tools.py enrich_daily.py crossref.py links.py run_daily.sh ./
RUN chmod +x run_daily.sh
CMD ["./run_daily.sh"]
