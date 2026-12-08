# Image pour Hugging Face Spaces (SDK Docker). Le Space expose le port 7860.
FROM python:3.12-slim

RUN useradd -m -u 1000 user
USER user
WORKDIR /home/user/app

COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt

COPY --chown=user app ./app
COPY --chown=user data ./data
COPY --chown=user web ./web

# La clé du fournisseur (LLM_API_KEY) est un « secret » du Space, jamais dans l'image.
ENV PATH=/home/user/.local/bin:$PATH \
    DERRIERE_PROXY=1
EXPOSE 7860
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "7860"]
