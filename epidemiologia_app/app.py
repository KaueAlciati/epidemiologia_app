import os
import re
from datetime import UTC, datetime, timedelta
from io import BytesIO
from math import ceil

import folium
from bson import ObjectId
from dotenv import load_dotenv
from flask import Flask, flash, redirect, render_template, request, send_file, url_for
from pymongo import MongoClient
from pymongo.errors import ServerSelectionTimeoutError
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from validate_docbr import CPF

load_dotenv()

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-secret-key")

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "epidemiologia_app")
COLLECTION_NAME = os.getenv("MONGO_COLLECTION", "epidemiologia_app")

client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000)
db = client[MONGO_DB]
collection = db[COLLECTION_NAME]
cpf_validator = CPF()

SINTOMAS = [
    "Febre",
    "Tosse Seca",
    "Tosse",
    "Fadiga",
    "Dor de Cabeca",
    "Dor no Corpo",
    "Perda de Paladar",
    "Coriza",
    "Dor de Garganta",
    "Dispneia",
    "Falta de Ar",
    "Nausea",
    "Manchas na Pele",
    "Diarreia",
    "Perda de Olfato",
]
CONDICOES = ["Diabetes", "Hipertensao", "Asma", "Cardiopatia", "Imunossupressao", "Gestante"]
RESULTADOS = ["Positivo", "Negativo", "Aguardando", "Nao Realizado"]
GENEROS = ["Feminino", "Masculino", "Outro", "Nao informado"]
BAIRRO_COORDS = {
    "Centro": [-23.5505, -46.6333],
    "Vila Mariana": [-23.5892, -46.6346],
    "Pinheiros": [-23.5614, -46.7020],
    "Mooca": [-23.5609, -46.5970],
    "Santana": [-23.5015, -46.6246],
    "Tatuape": [-23.5403, -46.5761],
    "Campo Belo": [-23.6267, -46.6693],
    "Itaquera": [-23.5401, -46.4556],
}


def mongo_ok():
    try:
        client.admin.command("ping")
        return True
    except ServerSelectionTimeoutError:
        return False


@app.context_processor
def inject_globals():
    database_ok = mongo_ok()
    return {
        "sintomas_opcoes": SINTOMAS,
        "condicoes_opcoes": CONDICOES,
        "resultados_opcoes": RESULTADOS,
        "generos_opcoes": GENEROS,
        "mongo_ok": database_ok,
        "alertas_regiao": collection.count_documents({"resultado_exame": "Positivo", "nivel_gravidade_risco": {"$gte": 4}}) if database_ok else 0,
    }


def only_digits(value):
    return re.sub(r"\D", "", value or "")


def parse_date(value):
    return datetime.strptime(value, "%Y-%m-%d") if value else None


def parse_float(value, default=0.0):
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return default


def parse_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def split_lines(value):
    if not value:
        return []
    return [item.strip() for item in re.split(r"[\n,;]+", value) if item.strip()]


def calc_age(birth_date):
    today = datetime.today()
    return today.year - birth_date.year - ((today.month, today.day) < (birth_date.month, birth_date.day))


def record_from_form(form):
    cpf_raw = only_digits(form.get("cpf_paciente"))
    errors = []
    if not cpf_validator.validate(cpf_raw):
        errors.append("CPF invalido.")

    nome = (form.get("nome_completo") or "").strip()
    if len(nome) < 3:
        errors.append("Nome completo deve ter pelo menos 3 caracteres.")

    data_nascimento = parse_date(form.get("data_nascimento"))
    if not data_nascimento:
        errors.append("Data de nascimento e obrigatoria.")

    temperatura = parse_float(form.get("temperatura_corporal"))
    if temperatura < 30 or temperatura > 45:
        errors.append("Temperatura corporal deve estar entre 30 e 45 graus Celsius.")

    gravidade = parse_int(form.get("nivel_gravidade_risco"))
    if gravidade < 1 or gravidade > 5:
        errors.append("Nivel de gravidade deve estar entre 1 e 5.")

    idade = calc_age(data_nascimento) if data_nascimento else 0
    record = {
        "cpf_paciente": cpf_validator.mask(cpf_raw),
        "nome_completo": nome,
        "data_nascimento": data_nascimento,
        "data_triagem": datetime.now(UTC),
        "dados_demograficos": {
            "idade": idade,
            "genero": form.get("genero") or "Nao informado",
            "ocupacao": (form.get("ocupacao") or "").strip(),
        },
        "endereco": {
            "logradouro": (form.get("logradouro") or "").strip(),
            "numero": (form.get("numero") or "").strip(),
            "bairro": (form.get("bairro") or "").strip(),
            "cidade": (form.get("cidade") or "").strip(),
            "uf": (form.get("uf") or "").strip().upper(),
            "cep": only_digits(form.get("cep")),
        },
        "sintomas_relatados": form.getlist("sintomas_relatados"),
        "temperatura_corporal": temperatura,
        "historico_viagem": {
            "viajou_14dias": form.get("viajou_14dias") == "on",
            "locais_visitados": split_lines(form.get("locais_visitados")),
        },
        "condicoes_preexistentes": form.getlist("condicoes_preexistentes"),
        "resultado_exame": form.get("resultado_exame") or "Aguardando",
        "nivel_gravidade_risco": gravidade,
        "observacoes_medicas": (form.get("observacoes_medicas") or "").strip(),
    }
    return record, errors


def with_string_id(record):
    if record:
        record["_id"] = str(record["_id"])
    return record


def risk_label(level):
    if level >= 4:
        return "Critico"
    if level == 3:
        return "Alerta"
    return "Estavel"


def result_label(result):
    if result == "Aguardando":
        return "Pendente"
    if result == "Nao Realizado":
        return "Nao realizado"
    return result


def infer_disease(record):
    sintomas = set(record.get("sintomas_relatados", []))
    if {"Tosse Seca", "Falta de Ar", "Perda de Olfato", "Dor de Garganta"} & sintomas:
        return "COVID-19"
    if {"Manchas na Pele", "Dor no Corpo", "Nausea", "Febre"} & sintomas:
        return "Dengue"
    return "Em analise"


@app.route("/")
@app.route("/dashboard")
def index():
    if not mongo_ok():
        return render_template(
            "index.html",
            total_triagens=0,
            casos_positivos=0,
            media_gravidade=0,
            alertas_ativos=0,
            chart_labels=[],
            dengue_series=[],
            covid_series=[],
            areas_risco=[],
            recentes=[],
        )

    total_triagens = collection.count_documents({})
    casos_positivos = collection.count_documents({"resultado_exame": "Positivo"})
    alertas_ativos = collection.count_documents({"resultado_exame": "Positivo", "nivel_gravidade_risco": {"$gte": 4}})
    media_doc = list(collection.aggregate([
        {"$group": {"_id": None, "media": {"$avg": "$nivel_gravidade_risco"}}},
    ]))
    media_gravidade = round(media_doc[0]["media"], 1) if media_doc else 0

    hoje = datetime.now(UTC)
    dias = [(hoje - timedelta(days=offset)).date() for offset in range(6, -1, -1)]
    labels = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sab", "Dom"]
    chart_labels = [labels[dia.weekday()] for dia in dias]
    inicio = datetime.combine(dias[0], datetime.min.time(), tzinfo=UTC)
    registros_semana = list(collection.find({"data_triagem": {"$gte": inicio}}, {"data_triagem": 1, "sintomas_relatados": 1, "resultado_exame": 1}))
    dengue_counts = {dia.isoformat(): 0 for dia in dias}
    covid_counts = {dia.isoformat(): 0 for dia in dias}
    for registro in registros_semana:
        data = registro.get("data_triagem")
        if not data:
            continue
        dia_key = data.date().isoformat()
        if registro.get("resultado_exame") == "Positivo" and dia_key in dengue_counts:
            if infer_disease(registro) == "COVID-19":
                covid_counts[dia_key] += 1
            else:
                dengue_counts[dia_key] += 1

    areas_risco = list(collection.aggregate([
        {"$group": {
            "_id": "$endereco.bairro",
            "total": {"$sum": 1},
            "positivos": {"$sum": {"$cond": [{"$eq": ["$resultado_exame", "Positivo"]}, 1, 0]}},
            "criticos": {"$sum": {"$cond": [{"$gte": ["$nivel_gravidade_risco", 4]}, 1, 0]}},
            "media_risco": {"$avg": "$nivel_gravidade_risco"},
        }},
        {"$sort": {"criticos": -1, "positivos": -1, "total": -1}},
        {"$limit": 6},
    ]))

    recentes = list(collection.find({}).sort("data_triagem", -1).limit(3))
    for registro in recentes:
        registro["gravidade_label"] = risk_label(registro.get("nivel_gravidade_risco", 1))
        registro["resultado_label"] = result_label(registro.get("resultado_exame", ""))
        registro["doenca"] = infer_disease(registro)
        registro["short_id"] = str(registro.get("_id"))[-6:].upper()

    return render_template(
        "index.html",
        total_triagens=total_triagens,
        casos_positivos=casos_positivos,
        media_gravidade=media_gravidade,
        alertas_ativos=alertas_ativos,
        chart_labels=chart_labels,
        dengue_series=[dengue_counts[dia.isoformat()] for dia in dias],
        covid_series=[covid_counts[dia.isoformat()] for dia in dias],
        areas_risco=areas_risco,
        recentes=recentes,
    )


@app.route("/pacientes")
def patients():
    if not mongo_ok():
        return render_template(
            "patients.html",
            registros=[],
            bairros=[],
            total_filtrado=0,
            total_monitorados=0,
            novas_triagens=0,
            bairros_afetados=0,
            page=1,
            total_pages=1,
            per_page=6,
        )

    filtro = {}
    termo = request.args.get("q", "").strip()
    bairro = request.args.get("bairro", "").strip()
    resultado = request.args.get("resultado", "").strip()
    risco = request.args.get("risco", "").strip()
    page = max(parse_int(request.args.get("page"), 1), 1)
    per_page = 6

    if termo:
        filtro["$or"] = [
            {"nome_completo": {"$regex": termo, "$options": "i"}},
            {"cpf_paciente": {"$regex": termo}},
        ]
    if bairro:
        filtro["endereco.bairro"] = bairro
    if resultado:
        filtro["resultado_exame"] = resultado
    if risco:
        filtro["nivel_gravidade_risco"] = parse_int(risco)

    total_filtrado = collection.count_documents(filtro)
    total_pages = max(ceil(total_filtrado / per_page), 1)
    page = min(page, total_pages)
    skip = (page - 1) * per_page

    registros = list(collection.find(filtro).sort("data_triagem", -1).skip(skip).limit(per_page))
    for registro in registros:
        registro["gravidade_label"] = risk_label(registro.get("nivel_gravidade_risco", 1))
        registro["resultado_label"] = result_label(registro.get("resultado_exame", ""))

    total_monitorados = collection.count_documents({})
    inicio_periodo = datetime.now(UTC) - timedelta(days=30)
    novas_triagens = collection.count_documents({"data_triagem": {"$gte": inicio_periodo}})
    bairros_afetados = len(collection.distinct("endereco.bairro", {"resultado_exame": "Positivo"}))
    bairros = sorted([item for item in collection.distinct("endereco.bairro") if item])

    return render_template(
        "patients.html",
        registros=registros,
        bairros=bairros,
        total_filtrado=total_filtrado,
        total_monitorados=total_monitorados,
        novas_triagens=novas_triagens,
        bairros_afetados=bairros_afetados,
        page=page,
        total_pages=total_pages,
        per_page=per_page,
    )


@app.route("/novo", methods=["GET", "POST"])
def create():
    if request.method == "POST":
        record, errors = record_from_form(request.form)
        if errors:
            for error in errors:
                flash(error, "danger")
            return render_template("form.html", registro=record, action="Criar")
        collection.insert_one(record)
        flash("Registro de triagem criado com sucesso.", "success")
        return redirect(url_for("index"))
    return render_template("form.html", registro=None, action="Criar")


@app.route("/registro/<id>")
def detail(id):
    registro = collection.find_one({"_id": ObjectId(id)})
    if not registro:
        flash("Registro nao encontrado.", "warning")
        return redirect(url_for("index"))
    return render_template("detail.html", registro=registro)


@app.route("/editar/<id>", methods=["GET", "POST"])
def update(id):
    registro = collection.find_one({"_id": ObjectId(id)})
    if not registro:
        flash("Registro nao encontrado.", "warning")
        return redirect(url_for("index"))
    if request.method == "POST":
        updated, errors = record_from_form(request.form)
        updated["data_triagem"] = registro.get("data_triagem", datetime.now(UTC))
        if errors:
            for error in errors:
                flash(error, "danger")
            updated["_id"] = id
            return render_template("form.html", registro=updated, action="Atualizar")
        collection.update_one({"_id": ObjectId(id)}, {"$set": updated})
        flash("Registro atualizado com sucesso.", "success")
        return redirect(url_for("detail", id=id))
    return render_template("form.html", registro=with_string_id(registro), action="Atualizar")


@app.route("/excluir/<id>", methods=["POST"])
def delete(id):
    collection.delete_one({"_id": ObjectId(id)})
    flash("Registro excluido.", "success")
    return redirect(url_for("index"))


@app.route("/consultas")
def queries():
    positivos_faixa_genero = list(collection.aggregate([
        {"$match": {"resultado_exame": "Positivo"}},
        {"$bucket": {
            "groupBy": "$dados_demograficos.idade",
            "boundaries": [0, 11, 21, 31, 41, 51, 61, 200],
            "default": "Nao informado",
            "output": {
                "total": {"$sum": 1},
                "generos": {"$push": "$dados_demograficos.genero"},
            },
        }},
        {"$project": {"faixa_etaria": "$_id", "total": 1, "generos": 1, "_id": 0}},
    ]))

    gravidade_bairro_condicao = list(collection.aggregate([
        {"$unwind": {"path": "$condicoes_preexistentes", "preserveNullAndEmptyArrays": False}},
        {"$group": {
            "_id": {"bairro": "$endereco.bairro", "condicao": "$condicoes_preexistentes"},
            "media_gravidade": {"$avg": "$nivel_gravidade_risco"},
            "total": {"$sum": 1},
        }},
        {"$match": {"media_gravidade": {"$gte": 3}}},
        {"$project": {
            "_id": 0,
            "bairro": "$_id.bairro",
            "condicao": "$_id.condicao",
            "media_gravidade": {"$round": ["$media_gravidade", 2]},
            "total": 1,
        }},
        {"$sort": {"media_gravidade": -1, "total": -1}},
    ]))

    viagens_febre = list(collection.aggregate([
        {"$match": {"historico_viagem.viajou_14dias": True, "sintomas_relatados": "Febre"}},
        {"$unwind": "$historico_viagem.locais_visitados"},
        {"$group": {
            "_id": "$historico_viagem.locais_visitados",
            "triagens": {"$sum": 1},
            "positivos": {"$sum": {"$cond": [{"$eq": ["$resultado_exame", "Positivo"]}, 1, 0]}},
        }},
        {"$project": {"_id": 0, "local": "$_id", "triagens": 1, "positivos": 1}},
        {"$sort": {"positivos": -1, "triagens": -1}},
    ]))

    evolucao_semanal = list(collection.aggregate([
        {"$group": {
            "_id": {"ano": {"$isoWeekYear": "$data_triagem"}, "semana": {"$isoWeek": "$data_triagem"}},
            "total": {"$sum": 1},
            "positivos": {"$sum": {"$cond": [{"$eq": ["$resultado_exame", "Positivo"]}, 1, 0]}},
            "negativos": {"$sum": {"$cond": [{"$eq": ["$resultado_exame", "Negativo"]}, 1, 0]}},
            "aguardando": {"$sum": {"$cond": [{"$eq": ["$resultado_exame", "Aguardando"]}, 1, 0]}},
            "nao_realizado": {"$sum": {"$cond": [{"$eq": ["$resultado_exame", "Nao Realizado"]}, 1, 0]}},
        }},
        {"$project": {"_id": 0, "ano": "$_id.ano", "semana": "$_id.semana", "total": 1, "positivos": 1, "negativos": 1, "aguardando": 1, "nao_realizado": 1}},
        {"$sort": {"ano": 1, "semana": 1}},
    ]))

    return render_template(
        "queries.html",
        positivos_faixa_genero=positivos_faixa_genero,
        gravidade_bairro_condicao=gravidade_bairro_condicao,
        viagens_febre=viagens_febre,
        evolucao_semanal=evolucao_semanal,
    )


@app.route("/mapa")
def map_view():
    if not mongo_ok():
        return render_template(
            "dashboard.html",
            map_html="",
            bairros=[],
            selected_bairros=[],
            doenca=request.args.get("doenca", "Dengue"),
            data_inicio=request.args.get("data_inicio", ""),
            data_fim=request.args.get("data_fim", ""),
            busca=request.args.get("busca", ""),
            resumo={},
            bairro_ativo=None,
            evolucao_bairro=[],
            tendencia=0,
            total_filtrado=0,
        )

    hoje = datetime.now(UTC).date()
    data_inicio_text = request.args.get("data_inicio") or (hoje - timedelta(days=120)).strftime("%Y-%m-%d")
    data_fim_text = request.args.get("data_fim") or hoje.strftime("%Y-%m-%d")
    data_inicio = datetime.combine(parse_date(data_inicio_text).date(), datetime.min.time(), tzinfo=UTC)
    data_fim = datetime.combine(parse_date(data_fim_text).date(), datetime.max.time(), tzinfo=UTC)
    doenca = request.args.get("doenca", "Dengue")
    busca = request.args.get("busca", "").strip()

    bairros = sorted([item for item in collection.distinct("endereco.bairro") if item])
    selected_bairros = request.args.getlist("bairros")
    if not selected_bairros:
        criticos = list(collection.aggregate([
            {"$match": {"data_triagem": {"$gte": data_inicio, "$lte": data_fim}}},
            {"$group": {
                "_id": "$endereco.bairro",
                "positivos": {"$sum": {"$cond": [{"$eq": ["$resultado_exame", "Positivo"]}, 1, 0]}},
                "criticos": {"$sum": {"$cond": [{"$gte": ["$nivel_gravidade_risco", 4]}, 1, 0]}},
            }},
            {"$sort": {"criticos": -1, "positivos": -1}},
            {"$limit": 4},
        ]))
        selected_bairros = [item["_id"] for item in criticos if item.get("_id")] or bairros[:4]

    mongo_filter = {"data_triagem": {"$gte": data_inicio, "$lte": data_fim}}
    if selected_bairros:
        mongo_filter["endereco.bairro"] = {"$in": selected_bairros}
    registros = list(collection.find(mongo_filter))

    filtrados = []
    busca_lower = busca.lower()
    for registro in registros:
        registro_doenca = infer_disease(registro)
        endereco = registro.get("endereco", {})
        sintomas = " ".join(registro.get("sintomas_relatados", []))
        texto_busca = f"{endereco.get('bairro', '')} {endereco.get('cidade', '')} {sintomas} {registro_doenca}".lower()
        if doenca != "Todas" and registro_doenca != doenca:
            continue
        if busca_lower and busca_lower not in texto_busca:
            continue
        filtrados.append(registro)

    resumo = {}
    for item in filtrados:
        bairro = item.get("endereco", {}).get("bairro") or "Nao informado"
        resumo.setdefault(bairro, {"total": 0, "positivos": 0, "criticos": 0, "risco_total": 0})
        resumo[bairro]["total"] += 1
        resumo[bairro]["risco_total"] += item.get("nivel_gravidade_risco", 0)
        if item.get("resultado_exame") == "Positivo":
            resumo[bairro]["positivos"] += 1
        if item.get("nivel_gravidade_risco", 0) >= 4:
            resumo[bairro]["criticos"] += 1

    for item in resumo.values():
        item["media_risco"] = round(item["risco_total"] / item["total"], 1) if item["total"] else 0
        item["status"] = "alto" if item["criticos"] or item["positivos"] >= 4 else "medio" if item["positivos"] else "baixo"

    bairro_ativo_nome = None
    if resumo:
        bairro_ativo_nome = sorted(resumo, key=lambda b: (resumo[b]["criticos"], resumo[b]["positivos"], resumo[b]["total"]), reverse=True)[0]
    bairro_ativo = {"nome": bairro_ativo_nome, **resumo[bairro_ativo_nome]} if bairro_ativo_nome else None

    periodo_dias = max((data_fim - data_inicio).days + 1, 1)
    periodo_anterior_inicio = data_inicio - timedelta(days=periodo_dias)
    periodo_anterior_fim = data_inicio - timedelta(seconds=1)
    tendencia = 0
    if bairro_ativo_nome:
        atual = bairro_ativo["positivos"]
        anterior = collection.count_documents({
            "endereco.bairro": bairro_ativo_nome,
            "resultado_exame": "Positivo",
            "data_triagem": {"$gte": periodo_anterior_inicio, "$lte": periodo_anterior_fim},
        })
        tendencia = round(((atual - anterior) / anterior) * 100) if anterior else (100 if atual else 0)

    evolucao_bairro = []
    if bairro_ativo_nome:
        for offset in range(4, -1, -1):
            dia = data_fim.date() - timedelta(days=offset)
            dia_inicio = datetime.combine(dia, datetime.min.time(), tzinfo=UTC)
            dia_fim = datetime.combine(dia, datetime.max.time(), tzinfo=UTC)
            count = sum(
                1 for item in filtrados
                if item.get("endereco", {}).get("bairro") == bairro_ativo_nome
                and item.get("resultado_exame") == "Positivo"
                and item.get("data_triagem")
                and dia_inicio <= item.get("data_triagem").replace(tzinfo=UTC) <= dia_fim
            )
            evolucao_bairro.append({"label": ["SEG", "TER", "QUA", "QUI", "SEX", "SAB", "DOM"][dia.weekday()], "total": count})

    mapa = folium.Map(location=[-23.56, -46.64], zoom_start=12, tiles="CartoDB positron", control_scale=True)
    cores = {"alto": "#dc2626", "medio": "#f97316", "baixo": "#10b981"}
    for bairro, item in resumo.items():
        coords = BAIRRO_COORDS.get(bairro, BAIRRO_COORDS["Centro"])
        folium.CircleMarker(
            location=coords,
            radius=10 + min(item["positivos"], 20),
            color=cores[item["status"]],
            fill=True,
            fill_color=cores[item["status"]],
            fill_opacity=0.72,
            popup=f"{bairro}<br>Total: {item['total']}<br>Positivos: {item['positivos']}<br>Criticos: {item['criticos']}<br>Risco medio: {item['media_risco']}",
        ).add_to(mapa)
    map_html = mapa._repr_html_()

    return render_template(
        "dashboard.html",
        map_html=map_html,
        bairros=bairros,
        selected_bairros=selected_bairros,
        doenca=doenca,
        data_inicio=data_inicio_text,
        data_fim=data_fim_text,
        busca=busca,
        resumo=resumo,
        bairro_ativo=bairro_ativo,
        evolucao_bairro=evolucao_bairro,
        tendencia=tendencia,
        total_filtrado=len(filtrados),
    )


@app.route("/relatorio/<id>.pdf")
def report(id):
    registro = collection.find_one({"_id": ObjectId(id)})
    if not registro:
        flash("Registro nao encontrado.", "warning")
        return redirect(url_for("index"))

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    y = height - 50
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(50, y, "Relatorio Individual de Triagem Epidemiologica")
    y -= 35
    pdf.setFont("Helvetica", 10)
    linhas = [
        f"Paciente: {registro.get('nome_completo')}",
        f"CPF: {registro.get('cpf_paciente')}",
        f"Data da triagem: {registro.get('data_triagem')}",
        f"Idade/Genero: {registro.get('dados_demograficos', {}).get('idade')} / {registro.get('dados_demograficos', {}).get('genero')}",
        f"Endereco: {registro.get('endereco', {}).get('logradouro')}, {registro.get('endereco', {}).get('numero')} - {registro.get('endereco', {}).get('bairro')}",
        f"Sintomas: {', '.join(registro.get('sintomas_relatados', []))}",
        f"Temperatura: {registro.get('temperatura_corporal')} C",
        f"Viagem ultimos 14 dias: {'Sim' if registro.get('historico_viagem', {}).get('viajou_14dias') else 'Nao'}",
        f"Locais visitados: {', '.join(registro.get('historico_viagem', {}).get('locais_visitados', []))}",
        f"Condicoes preexistentes: {', '.join(registro.get('condicoes_preexistentes', []))}",
        f"Resultado do exame: {registro.get('resultado_exame')}",
        f"Nivel de gravidade/risco: {registro.get('nivel_gravidade_risco')}",
        f"Observacoes: {registro.get('observacoes_medicas') or '-'}",
    ]
    for linha in linhas:
        pdf.drawString(50, y, linha[:115])
        y -= 18
    pdf.showPage()
    pdf.save()
    buffer.seek(0)
    return send_file(buffer, mimetype="application/pdf", as_attachment=True, download_name=f"triagem_{id}.pdf")


@app.route("/relatorio-pacientes.pdf")
def patients_report():
    total_monitorados = collection.count_documents({})
    positivos = collection.count_documents({"resultado_exame": "Positivo"})
    negativos = collection.count_documents({"resultado_exame": "Negativo"})
    pendentes = collection.count_documents({"resultado_exame": "Aguardando"})
    inicio_periodo = datetime.now(UTC) - timedelta(days=30)
    novas_triagens = collection.count_documents({"data_triagem": {"$gte": inicio_periodo}})
    bairros_afetados = len(collection.distinct("endereco.bairro", {"resultado_exame": "Positivo"}))
    por_bairro = list(collection.aggregate([
        {"$group": {
            "_id": "$endereco.bairro",
            "total": {"$sum": 1},
            "positivos": {"$sum": {"$cond": [{"$eq": ["$resultado_exame", "Positivo"]}, 1, 0]}},
            "media_risco": {"$avg": "$nivel_gravidade_risco"},
        }},
        {"$sort": {"positivos": -1, "total": -1}},
        {"$limit": 12},
    ]))

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    y = height - 50
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(50, y, "Relatorio Consolidado de Pacientes")
    y -= 30
    pdf.setFont("Helvetica", 10)
    for linha in [
        f"Gerado em: {datetime.now().strftime('%d/%m/%Y %H:%M')}",
        f"Total monitorados: {total_monitorados}",
        f"Novas triagens nos ultimos 30 dias: {novas_triagens}",
        f"Bairros afetados com casos positivos: {bairros_afetados}",
        f"Resultados: {positivos} positivos, {negativos} negativos, {pendentes} pendentes",
    ]:
        pdf.drawString(50, y, linha)
        y -= 18

    y -= 12
    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawString(50, y, "Bairros com maior monitoramento")
    y -= 22
    pdf.setFont("Helvetica", 10)
    for item in por_bairro:
        bairro = item.get("_id") or "Nao informado"
        media = round(item.get("media_risco") or 0, 2)
        pdf.drawString(50, y, f"{bairro}: {item.get('total')} triagens, {item.get('positivos')} positivos, risco medio {media}")
        y -= 16
        if y < 60:
            pdf.showPage()
            y = height - 50
            pdf.setFont("Helvetica", 10)

    pdf.showPage()
    pdf.save()
    buffer.seek(0)
    return send_file(buffer, mimetype="application/pdf", as_attachment=True, download_name="relatorio_pacientes.pdf")


if __name__ == "__main__":
    app.run(debug=True)
