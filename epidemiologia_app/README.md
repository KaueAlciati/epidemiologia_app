# Sistema de Triagem e Monitoramento Epidemiologico

Aplicacao web em Flask + MongoDB para cadastro clinico, CRUD, consultas epidemiologicas, dashboard geografico com Folium e relatorios PDF.

## Como executar

1. Instale e inicie o MongoDB localmente.
2. Crie um ambiente virtual e instale dependencias:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

3. Popule a base com mais de 100 registros:

```powershell
python seed.py
```

4. Inicie o Flask:

```powershell
python app.py
```

Abra `http://127.0.0.1:5000`.

## Configuracao

Variaveis opcionais em `.env`:

```env
MONGO_URI=mongodb://localhost:27017
MONGO_DB=epidemiologia_app
MONGO_COLLECTION=epidemiologia_app
SECRET_KEY=troque-em-producao
```

Colecao usada: `epidemiologia_app`.
