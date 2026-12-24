FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-deps --require-hashes -r requirements.txt
COPY mailbroker ./mailbroker
USER 10701:10701
ENTRYPOINT ["python", "-m", "mailbroker"]
CMD ["serve"]
