import random
import os
from datetime import UTC, datetime, timedelta

from faker import Faker
from dotenv import load_dotenv
from pymongo import MongoClient
from validate_docbr import CPF

from app import CONDICOES, RESULTADOS, SINTOMAS

load_dotenv()

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "epidemiologia_app")
COLLECTION_NAME = os.getenv("MONGO_COLLECTION", "epidemiologia_app")

fake = Faker("pt_BR")
cpf = CPF()
client = MongoClient(MONGO_URI)
collection = client[MONGO_DB][COLLECTION_NAME]

BAIRROS = ["Centro", "Vila Mariana", "Pinheiros", "Mooca", "Santana", "Tatuape", "Campo Belo", "Itaquera"]
CIDADES = ["Sao Paulo", "Guarulhos", "Osasco", "Santo Andre", "Campinas"]
OCUPACOES = ["Professor", "Motorista", "Enfermeiro", "Comerciante", "Estudante", "Analista", "Aposentado"]
LOCAIS = ["Rio de Janeiro", "Salvador", "Recife", "Manaus", "Brasilia", "Buenos Aires", "Lisboa"]
GENEROS = ["Feminino", "Masculino", "Outro", "Nao informado"]


def make_record():
    nascimento = fake.date_of_birth(minimum_age=1, maximum_age=92)
    data_nascimento = datetime.combine(nascimento, datetime.min.time())
    hoje = datetime.today()
    idade = hoje.year - nascimento.year - ((hoje.month, hoje.day) < (nascimento.month, nascimento.day))
    sintomas = random.sample(SINTOMAS, random.randint(1, 5))
    condicoes = random.sample(CONDICOES, random.randint(0, min(3, len(CONDICOES))))
    viajou = random.choice([True, False, False])
    resultado = random.choices(RESULTADOS, weights=[25, 45, 20, 10])[0]
    gravidade = random.choices([1, 2, 3, 4, 5], weights=[18, 28, 28, 18, 8])[0]
    if resultado == "Positivo" and ("Febre" in sintomas or "Falta de Ar" in sintomas):
        gravidade = max(gravidade, random.choice([3, 4, 5]))

    return {
        "cpf_paciente": cpf.mask(cpf.generate()),
        "nome_completo": fake.name(),
        "data_nascimento": data_nascimento,
        "data_triagem": datetime.now(UTC) - timedelta(days=random.randint(0, 120), hours=random.randint(0, 23)),
        "dados_demograficos": {
            "idade": idade,
            "genero": random.choice(GENEROS),
            "ocupacao": random.choice(OCUPACOES),
        },
        "endereco": {
            "logradouro": fake.street_name(),
            "numero": str(random.randint(10, 9999)),
            "bairro": random.choice(BAIRROS),
            "cidade": random.choice(CIDADES),
            "uf": "SP",
            "cep": fake.postcode(),
        },
        "sintomas_relatados": sintomas,
        "temperatura_corporal": round(random.uniform(35.5, 40.3), 1),
        "historico_viagem": {
            "viajou_14dias": viajou,
            "locais_visitados": random.sample(LOCAIS, random.randint(1, 3)) if viajou else [],
        },
        "condicoes_preexistentes": condicoes,
        "resultado_exame": resultado,
        "nivel_gravidade_risco": gravidade,
        "observacoes_medicas": fake.sentence(nb_words=12),
    }


if __name__ == "__main__":
    collection.delete_many({})
    collection.insert_many([make_record() for _ in range(140)])
    collection.create_index("cpf_paciente", unique=True)
    collection.create_index([("resultado_exame", 1), ("dados_demograficos.idade", 1)])
    collection.create_index("endereco.bairro")
    print("Base populada com 140 registros em registros_triagem_epidemiologica.")
