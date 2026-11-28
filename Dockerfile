FROM python:3.12-slim

WORKDIR /srv
# Show log lines immediately instead of holding them in a buffer.
ENV PYTHONUNBUFFERED=1

# Install packages first, so changing the code does not reinstall them.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

EXPOSE 3000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "3000"]
