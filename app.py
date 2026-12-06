from datetime import datetime
import hashlib
import hmac
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import html as html_lib
import io
from io import BytesIO
import json
import math
import os
import re
import secrets
import socket
import threading
import unicodedata
import urllib.parse
import webbrowser

try:
    import requests
    HAS_REQUESTS = True
except ImportError:
    requests = None
    HAS_REQUESTS = False

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    Image = None
    HAS_PIL = False

try:
    import qrcode
    HAS_QRCODE = True
except ImportError:
    qrcode = None
    HAS_QRCODE = False


BASE_LAT = -22.6940472
BASE_LON = -47.6552268
ORIGEM_ORCAMENTO_LABEL = "Piracicaba - SP"
PRAZO_PADRAO_CASO = "20 dias corridos"

TELEFONE_CONTATO_DIGITOS = "19990256320"
ASSINATURA_RESPONSAVEL = "Robert Moises Eduardo da Silva"
ASSINATURA_AGENCIA = "A.I.C — Agência de Investigação Charlie"
ASSINATURA_IM = "687906"
ASSINATURA_EMAIL = "charlie.investigacaosp@gmail.com"
ASSINATURA_TELEFONE = f"({TELEFONE_CONTATO_DIGITOS[:2]}) {TELEFONE_CONTATO_DIGITOS[2:7]}-{TELEFONE_CONTATO_DIGITOS[7:]}"
ASSINATURA_BASE = "Piracicaba - SP"

WHATSAPP_NUMERO = f"55{TELEFONE_CONTATO_DIGITOS}"
MENSAGEM_ACEITE = "proposta aceita , enviar formulario !"

USUARIO_REMOTO = os.environ.get("AIC_USER", "charliesp")
SENHA_REMOTA = os.environ.get("AIC_PASS", "102030")
CHAVE_SESSAO = secrets.token_bytes(32)
NOME_COOKIE_SESSAO = "aic_calc_sessao"

PROPOSTAS_LOCK = threading.Lock()
PROPOSTAS_SALVAS: dict[str, dict] = {}

PASSAGENS_REFERENCIA_SP = {
    "AC": 2450.00, "AL": 1650.00, "AP": 2300.00, "AM": 2200.00, "BA": 1250.00,
    "CE": 1550.00, "DF": 780.00, "ES": 820.00, "GO": 790.00, "MA": 1750.00,
    "MT": 1150.00, "MS": 920.00, "MG": 680.00, "PA": 1850.00, "PB": 1620.00,
    "PR": 560.00, "PE": 1520.00, "PI": 1700.00, "RJ": 540.00, "RN": 1650.00,
    "RS": 790.00, "RO": 2100.00, "RR": 2650.00, "SC": 620.00, "SE": 1580.00,
    "TO": 1480.00,
}

PRACAS_PEDAGIO_SP = [
    ("Saltinho (SP-308)", -22.8458, -47.6244, 11.40),
    ("Capivari (SP-308)", -22.9765, -47.5236, 11.40),
    ("Santa Bárbara d'Oeste (SP-304)", -22.7539, -47.4142, 11.80),
    ("Sumaré / Hortolândia (SP-330 Anhanguera)", -22.8390, -47.2115, 13.90),
    ("Valinhos / Vinhedo (SP-330 Anhanguera)", -23.0142, -46.9936, 13.90),
    ("Campo Limpo Paulista / Caieiras (SP-348 Bandeirantes)", -23.2580, -46.7940, 14.60),
    ("Perus / Franco da Rocha (SP-348 Bandeirantes)", -23.3680, -46.7420, 14.60),
    ("Rio Claro (SP-310 Washington Luís)", -22.4450, -47.5580, 12.60),
    ("Araras (SP-330 Anhanguera)", -22.3560, -47.3840, 13.90),
    ("Pirassununga (SP-330 Anhanguera)", -21.9950, -47.4250, 13.90),
    ("São Carlos / Itirapina (SP-310 Washington Luís)", -22.1480, -47.7420, 12.60),
    ("Araraquara (SP-310 Washington Luís)", -21.7940, -48.1760, 12.60),
    ("Jaboticabal / Guariba (SP-333 / SP-326)", -21.3560, -48.3520, 12.10),
    ("Itu (SP-075)", -23.2640, -47.2990, 12.90),
    ("Boituva (SP-280 Castelo Branco)", -23.2830, -47.6740, 13.40),
    ("Araçariguama / São Roque (SP-280 Castelo Branco)", -23.4370, -47.0630, 13.40),
    ("Itatiba (SP-065 Dom Pedro I)", -23.0050, -46.8420, 15.20),
    ("Igaratá (SP-065 Dom Pedro I)", -23.2040, -46.1560, 15.20),
    ("Jacareí / São José dos Campos (SP-070 Carvalho Pinto)", -23.2620, -45.9280, 14.40),
    ("Cubatão / Imigrantes (SP-160)", -23.8420, -46.4250, 29.80),
    ("Jaú / Brotas (SP-225)", -22.2950, -48.5580, 11.90),
    ("Agudos / Bauru (SP-225)", -22.3340, -48.9860, 11.90),
]


def formatar_brl(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def arredondar_comercial(valor: float, modo: str = "dezena") -> float:
    modo_limpo = (modo or "dezena").strip().lower()
    if modo_limpo == "exato":
        return round(valor, 2)
    if modo_limpo == "centena":
        return float(round(valor / 100.0) * 100.0)
    return float(round(valor / 10.0) * 10.0)


def formatar_prazo_dias(prazo_raw: str | None) -> str:
    limpo = re.sub(r"\s+", " ", (prazo_raw or "").strip())
    if not limpo:
        return PRAZO_PADRAO_CASO
    if re.fullmatch(r"\d+", limpo):
        qtd = int(limpo)
        return f"{qtd} {'dia' if qtd == 1 else 'dias'} corridos"
    if re.fullmatch(r"\d+\s*dias?", limpo, flags=re.IGNORECASE):
        return f"{limpo} corridos"
    return limpo


def _gerar_token_sessao(usuario: str) -> str:
    payload = usuario.encode("utf-8")
    assinatura = hmac.new(CHAVE_SESSAO, payload, hashlib.sha256).hexdigest()
    return f"{usuario}:{assinatura}"


def _token_sessao_valido(token: str) -> bool:
    if not token or ":" not in token:
        return False
    usuario, assinatura = token.split(":", 1)
    esperado = hmac.new(CHAVE_SESSAO, usuario.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(usuario, USUARIO_REMOTO) and hmac.compare_digest(assinatura, esperado)


def normalizar_texto(texto: str) -> str:
    limpo = re.sub(r"\s+", " ", texto or "").strip().lower()
    return "".join(
        ch for ch in unicodedata.normalize("NFD", limpo)
        if unicodedata.category(ch) != "Mn"
    )


def distancia_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def periculosidade_por_cidade(cidade: str) -> float:
    return 50.00 if normalizar_texto(cidade) == "piracicaba" else 100.00


def obter_ip_local() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"
    finally:
        sock.close()


def gerar_qrcode_png_bytes(url: str, salvar_arquivo: str | None = None) -> bytes | None:
    if not (HAS_QRCODE and qrcode and HAS_PIL and Image):
        return None
    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    if salvar_arquivo:
        try:
            img.save(salvar_arquivo)
        except Exception:
            pass
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def gerar_qrcode_ascii(url: str) -> str:
    if not (HAS_QRCODE and qrcode):
        return f"[Instale 'qrcode[pil]' para QR em imagem: pip install qrcode[pil]]\nURL: {url}"
    qr = qrcode.QRCode(border=1)
    qr.add_data(url)
    qr.make(fit=True)
    buf = io.StringIO()
    qr.print_ascii(out=buf, invert=True)
    return buf.getvalue()


def buscar_combustivel_sp() -> tuple[float, str]:
    padrao = 6.09
    if not (HAS_REQUESTS and requests):
        return padrao, "Referência ANP Piracicaba/SP (sem requests)"
    try:
        resp = requests.get(
            "https://precos.petrobras.com.br/selecao-de-estados-gasolina",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=6,
        )
        if resp.status_code == 200:
            match = re.search(r"São Paulo.*?R\$\s*(\d+[,\.]\d{2})", resp.text, re.DOTALL | re.IGNORECASE)
            if match:
                return float(match.group(1).replace(",", ".")), "Petrobras / ANP (SP)"
    except Exception:
        pass
    return padrao, "Referência ANP Piracicaba/SP"


def buscar_passagem_referencia(cidade: str, uf: str) -> tuple[float, str]:
    uf_limpa = (uf or "SP").strip().upper()
    if uf_limpa == "SP":
        return 0.0, "Isento (Estado de SP)"
    if HAS_REQUESTS and requests:
        try:
            consulta = f"passagem aerea ida e volta {cidade} {uf_limpa} preco reais"
            resp = requests.get("https://duckduckgo.com/html/", params={"q": consulta}, headers={"User-Agent": "Mozilla/5.0"}, timeout=6)
            if resp.status_code == 200:
                valores = re.findall(r"R\$\s*(\d{3,4}(?:[.,]\d{2})?)", resp.text)
                nums = []
                for v in valores:
                    try:
                        n = float(v.replace(".", "").replace(",", "."))
                        if 350.0 <= n <= 5500.0:
                            nums.append(n)
                    except ValueError:
                        continue
                if nums:
                    return round(sum(nums[:3]) / len(nums[:3]), 2), f"Pesquisa Web ({cidade}-{uf_limpa})"
        except Exception:
            pass
    return PASSAGENS_REFERENCIA_SP.get(uf_limpa, 1350.00), f"Tabela de referência SP->{uf_limpa}"


def estimar_rota_e_pedagios(cidade: str, uf: str, bairro: str) -> dict:
    cidade_limpa = (cidade or "").strip()
    uf_limpa = (uf or "SP").strip().upper()
    bairro_limpo = (bairro or "").strip()

    if not cidade_limpa:
        return {
            "km_ida": 0.0,
            "qtd_pedagios": 0,
            "valor_pedagio_un": 0.0,
            "pedagio_ida_volta": 0.0,
            "dest_lat": None,
            "dest_lon": None,
            "rota_coords": [],
            "pracas": [],
            "fonte_rota": "Sem destino",
        }

    if normalizar_texto(cidade_limpa) == "piracicaba" and not bairro_limpo:
        return {
            "km_ida": 0.0,
            "qtd_pedagios": 0,
            "valor_pedagio_un": 0.0,
            "pedagio_ida_volta": 0.0,
            "dest_lat": BASE_LAT,
            "dest_lon": BASE_LON,
            "rota_coords": [],
            "pracas": [],
            "fonte_rota": "Base local Piracicaba",
        }

    if normalizar_texto(cidade_limpa) == "piracicaba" and bairro_limpo:
        destino_query = f"{bairro_limpo}, Piracicaba, {uf_limpa}, Brasil"
    else:
        destino_query = f"{cidade_limpa}, {uf_limpa}, Brasil"

    km_ida = 0.0
    dest_lat = None
    dest_lon = None
    rota_coords: list[list[float]] = []
    fonte_rota = "Estimativa local"

    if HAS_REQUESTS and requests:
        try:
            r_geo = requests.get(
                "https://nominatim.openstreetmap.org/search",
                params={"q": destino_query, "format": "json", "limit": 1},
                headers={"User-Agent": "Mozilla/5.0 AIC_Calculadora_Web/1.3"},
                timeout=8,
            )
            dados_geo = r_geo.json()
            if dados_geo:
                dest_lat = float(dados_geo[0]["lat"])
                dest_lon = float(dados_geo[0]["lon"])

                osrm_url = (
                    f"http://router.project-osrm.org/route/v1/driving/"
                    f"{BASE_LON},{BASE_LAT};{dest_lon},{dest_lat}"
                    f"?overview=full&geometries=geojson"
                )
                r_rota = requests.get(
                    osrm_url,
                    headers={"User-Agent": "Mozilla/5.0 AIC_Calculadora_Web/1.3"},
                    timeout=8,
                )
                dados_rota = r_rota.json()
                if dados_rota.get("code") == "Ok":
                    rota = dados_rota["routes"][0]
                    km_ida = round(rota["distance"] / 1000.0, 1)
                    coords_lon_lat = rota.get("geometry", {}).get("coordinates", [])
                    rota_coords = [[c[1], c[0]] for c in coords_lon_lat[::3]]
                    fonte_rota = "OpenStreetMap / OSRM"
        except Exception:
            pass

    pracas_detectadas: list[str] = []
    if normalizar_texto(cidade_limpa) != "piracicaba" and km_ida > 15 and rota_coords:
        for nome_praca, plat, plon, tarifa in PRACAS_PEDAGIO_SP:
            menor_dist = min(distancia_km(plat, plon, rlat, rlon) for rlat, rlon in rota_coords)
            if menor_dist <= 8.5:
                pracas_detectadas.append(f"{nome_praca} (R$ {tarifa:.2f})")

    if pracas_detectadas:
        tarifas = [float(re.search(r"R\$\s*([0-9.]+)", p).group(1)) for p in pracas_detectadas]
        qtd_pedagios = len(tarifas)
        valor_pedagio_un = round(sum(tarifas) / qtd_pedagios, 2)
        pedagio_ida_volta = round(sum(tarifas) * 2.0, 2)
    elif normalizar_texto(cidade_limpa) != "piracicaba" and km_ida > 15:
        qtd_pedagios = max(1, int(km_ida // 65))
        valor_pedagio_un = 13.50
        pedagio_ida_volta = round(qtd_pedagios * valor_pedagio_un * 2.0, 2)
    else:
        qtd_pedagios = 0
        valor_pedagio_un = 0.0
        pedagio_ida_volta = 0.0

    return {
        "km_ida": km_ida,
        "qtd_pedagios": qtd_pedagios,
        "valor_pedagio_un": valor_pedagio_un,
        "pedagio_ida_volta": pedagio_ida_volta,
        "dest_lat": dest_lat,
        "dest_lon": dest_lon,
        "rota_coords": rota_coords,
        "pracas": pracas_detectadas,
        "fonte_rota": fonte_rota,
    }


def _num(valor, padrao: float) -> float:
    if valor is None or str(valor).strip() == "":
        return padrao
    return float(str(valor).replace(",", "."))


def _linhas_assinatura_texto() -> list[str]:
    linhas = [
        "--- ASSINATURA DO RESPONSÁVEL ---",
        f"Responsável : {ASSINATURA_RESPONSAVEL}",
        f"Agência     : {ASSINATURA_AGENCIA}",
    ]
    im_limpa = (ASSINATURA_IM or "").strip()
    if im_limpa:
        linhas.append(f"I.M.        : {im_limpa}")
    linhas.extend([
        f"E-mail      : {ASSINATURA_EMAIL}",
        f"Telefone    : {ASSINATURA_TELEFONE}",
        f"Base        : {ASSINATURA_BASE}",
    ])
    return linhas


def calcular_orcamento_completo(dados: dict) -> dict:
    cliente = re.sub(r"\s+", " ", (dados.get("cliente") or "").strip())
    modulo = re.sub(r"\s+", " ", (dados.get("modulo") or "Campana e Monitoramento").strip())
    operacao = (dados.get("operacao") or "Investigação e Monitoramento de Campo").strip()
    cidade = (dados.get("cidade") or "Piracicaba").strip() or "Não informada"
    uf = (dados.get("uf") or "SP").strip().upper()
    bairro = (dados.get("bairro") or "").strip()
    modo_arredondamento = (dados.get("arredondamento") or "dezena").strip().lower()

    fora_de_sp = bool(uf) and uf != "SP"
    dist_ida = _num(dados.get("distancia_ida"), 0.0)
    preco_comb = _num(dados.get("preco_comb"), 6.09)
    consumo = _num(dados.get("consumo"), 9.1)
    qtd_pedagios = int(_num(dados.get("qtd_pedagios"), 0.0))
    valor_pedagio_un = _num(dados.get("valor_pedagio_un"), 0.0)
    pedagio_ida_volta = _num(dados.get("pedagio_ida_volta"), round(qtd_pedagios * valor_pedagio_un * 2.0, 2))
    horas_dia = _num(dados.get("horas_dia"), 8.0)
    valor_hora = 190.0 if fora_de_sp else _num(dados.get("valor_hora"), 80.0)
    dias = max(1, int(_num(dados.get("dias"), 5.0)))
    prazo_dias = formatar_prazo_dias(dados.get("prazo_dias"))
    periculosidade_dia = _num(dados.get("periculosidade_dia"), periculosidade_por_cidade(cidade))
    almoco_dia = _num(dados.get("almoco_dia"), 45.0)
    hotel_diaria = 160.0 if dist_ida > 100.0 else _num(dados.get("hotel_diaria"), 160.0)
    passagem_aerea = _num(dados.get("passagem_aerea"), PASSAGENS_REFERENCIA_SP.get(uf, 1350.0)) if fora_de_sp else 0.0

    if consumo <= 0:
        return {"erro": "O consumo do veículo deve ser maior que zero."}

    distancia_indefinida = normalizar_texto(cidade) == "piracicaba" and not bairro and dist_ida <= 0.0
    precisa_hotel = dist_ida > 100.0

    valor_diaria_tecnica = horas_dia * valor_hora
    total_horas = horas_dia * dias
    custo_honorarios = valor_diaria_tecnica * dias
    custo_periculosidade = dias * periculosidade_dia

    if precisa_hotel:
        dist_total = dist_ida * 2.0
        custo_pedagio_total = pedagio_ida_volta
        qtd_diarias_hotel = dias
        custo_hotel = qtd_diarias_hotel * hotel_diaria
        modo_viagem = f"Permanência na cidade por {dias} dia(s) (>100 km: hotel R$ 160/dia, sem ida/volta diária)"
    else:
        dist_total = (dist_ida * 2.0) * dias
        custo_pedagio_total = pedagio_ida_volta * dias
        qtd_diarias_hotel = 0
        custo_hotel = 0.0
        modo_viagem = f"Deslocamento diário ({dias}x ida e volta)"

    if distancia_indefinida:
        litros_necessarios = 0.0
        custo_combustivel = 0.0
    else:
        litros_necessarios = dist_total / consumo
        custo_combustivel = litros_necessarios * preco_comb

    custo_alimentacao = dias * almoco_dia

    total_bruto = (
        custo_honorarios
        + custo_periculosidade
        + custo_combustivel
        + custo_pedagio_total
        + custo_alimentacao
        + custo_hotel
        + passagem_aerea
    )
    total_comercial = arredondar_comercial(total_bruto, modo_arredondamento)
    sinal_50 = round(total_comercial * 0.50, 2)
    restante_50 = round(total_comercial - sinal_50, 2)

    data_hoje = datetime.now().strftime("%d/%m/%Y")
    data_hora = datetime.now().strftime("%d/%m/%Y %H:%M")

    destino_interno = f"{cidade} - {uf}"
    if normalizar_texto(cidade) == "piracicaba":
        destino_interno += f" (Bairro: {bairro})" if bairro else " (Bairro não definido)"

    destino_cliente = f"{cidade} - {uf} (Base operacional: {ORIGEM_ORCAMENTO_LABEL})"
    if normalizar_texto(cidade) == "piracicaba" and bairro:
        destino_cliente = f"{cidade} - {uf} / {bairro} (Base operacional: {ORIGEM_ORCAMENTO_LABEL})"

    itens_inclusos = [
        "Equipe técnica especializada em campo (campana e monitoramento)",
        "Deslocamento operacional completo",
        "Recursos de captação de imagem e registros probatórios",
        "Relatório técnico circunstanciado ao final da operação",
    ]
    condicao_pagamento = (
        f"50% na contratação ({formatar_brl(sinal_50)}) + 50% na entrega do relatório ({formatar_brl(restante_50)})"
    )
    assinatura_dados = {
        "responsavel": ASSINATURA_RESPONSAVEL,
        "agencia": ASSINATURA_AGENCIA,
        "im": (ASSINATURA_IM or "").strip(),
        "email": ASSINATURA_EMAIL,
        "telefone": ASSINATURA_TELEFONE,
        "base": ASSINATURA_BASE,
    }

    linhas_cliente = [
        "=" * 64,
        "PROPOSTA DE SERVIÇOS — A.I.C (AGÊNCIA DE INVESTIGAÇÃO CHARLIE)",
        f"Data: {data_hoje}",
        "=" * 64,
    ]
    if cliente:
        linhas_cliente.append(f"CLIENTE  : {cliente}")
    linhas_cliente.extend([
        f"MÓDULO / SEGMENTO : {modulo}",
        f"OPERAÇÃO : {operacao}",
        f"LOCAL    : {destino_cliente}",
        f"PRAZO    : {prazo_dias}",
        "",
        "--- O QUE ESTÁ INCLUSO ---",
        *[f"• {item};" for item in itens_inclusos],
        "",
        "-" * 64,
        f"INVESTIMENTO TOTAL : {formatar_brl(total_comercial)}",
        f"CONDIÇÃO DE PAGAMENTO : {condicao_pagamento}",
        "-" * 64,
        "Validade da proposta: 5 dias corridos.",
        "",
        *_linhas_assinatura_texto(),
    ])

    linhas_internas = [
        "=" * 64,
        "CONTROLE INTERNO OPERACIONAL — A.I.C (AGÊNCIA DE INVESTIGAÇÃO CHARLIE)",
        f"Data/Hora : {data_hora}",
        "=" * 64,
    ]
    if cliente:
        linhas_internas.append(f"CLIENTE   : {cliente}")
    linhas_internas.extend([
        f"MÓDULO / SEGMENTO : {modulo}",
        f"ORIGEM    : {ORIGEM_ORCAMENTO_LABEL}",
        f"DESTINO   : {destino_interno}",
        f"OPERAÇÃO  : {operacao}",
    ])
    if fora_de_sp:
        linhas_internas.append(f"TARIFA UF : Fora de SP ({uf}) -> {formatar_brl(valor_hora)}/hora aplicado")
    if distancia_indefinida:
        linhas_internas.append("DISTÂNCIA : Não definido | Total rodado: Não definido")
    else:
        linhas_internas.append(f"DISTÂNCIA : {dist_ida:.1f} km (ida) | Total rodado: {dist_total:.1f} km")

    linhas_internas.extend([
        f"LOGÍSTICA : {modo_viagem}",
        f"PRAZO CASO: {prazo_dias}",
        f"CARGA     : {dias} dia(s) x {horas_dia:.1f}h/dia = {total_horas:.1f} horas totais",
        "",
        "--- DETALHAMENTO INTERNO ---",
        f"1. Diárias Técnicas ({dias}d x {formatar_brl(valor_diaria_tecnica)}/dia) : {formatar_brl(custo_honorarios):>12}",
        f"2. Periculosidade ({dias}d x {formatar_brl(periculosidade_dia)}/dia)   : {formatar_brl(custo_periculosidade):>12}",
    ])

    if distancia_indefinida:
        linhas_internas.append(f"3. Combustível (Distância base não definida)           : {formatar_brl(0.0):>12}")
    else:
        linhas_internas.append(
            f"3. Combustível ({litros_necessarios:.1f}L @ {consumo:.1f}km/L x {formatar_brl(preco_comb)}) : {formatar_brl(custo_combustivel):>12}"
        )

    linhas_internas.extend([
        f"4. Pedágios ({qtd_pedagios} praça(s)/ida | ~{formatar_brl(valor_pedagio_un)}/un)       : {formatar_brl(custo_pedagio_total):>12}",
        f"5. Alimentação/Almoço ({dias}d x {formatar_brl(almoco_dia)}/dia)         : {formatar_brl(custo_alimentacao):>12}",
    ])

    if precisa_hotel:
        linhas_internas.append(
            f"6. Hospedagem Hotel (>100km: {qtd_diarias_hotel}x {formatar_brl(hotel_diaria)})     : {formatar_brl(custo_hotel):>12}"
        )
    else:
        linhas_internas.append(f"6. Hospedagem Hotel (<=100km - Isento)               : {formatar_brl(0.0):>12}")

    if fora_de_sp:
        linhas_internas.append(
            f"7. Passagem Aérea Ida+Volta (Fora SP - {uf})          : {formatar_brl(passagem_aerea):>12}"
        )
    else:
        linhas_internas.append(f"7. Passagem Aérea Ida+Volta (Estado de SP)           : {formatar_brl(0.0):>12}")

    linhas_internas.extend([
        "-" * 64,
        f"CUSTO / SOMA BRUTA CALCULADA                         : {formatar_brl(total_bruto):>12}",
        f"VALOR COMERCIAL ({modo_arredondamento.upper()})                         : {formatar_brl(total_comercial):>12}",
        f"PARCELAS (50% / 50%)                                 : {formatar_brl(sinal_50)} + {formatar_brl(restante_50)}",
        "-" * 64,
        *_linhas_assinatura_texto(),
    ])

    proposta_web = {
        "data": data_hoje,
        "cliente": cliente,
        "modulo": modulo,
        "operacao": operacao,
        "local": destino_cliente,
        "prazo_dias": prazo_dias,
        "incluso": itens_inclusos,
        "investimento": formatar_brl(total_comercial),
        "pagamento": condicao_pagamento,
        "validade": "5 dias corridos",
        "assinatura": assinatura_dados,
    }

    return {
        "total": round(total_comercial, 2),
        "total_bruto": round(total_bruto, 2),
        "sinal_50": sinal_50,
        "restante_50": restante_50,
        "periculosidade_dia": periculosidade_dia,
        "valor_hora": valor_hora,
        "hotel_diaria": hotel_diaria if precisa_hotel else 0.0,
        "prazo_dias": prazo_dias,
        "assinatura": assinatura_dados,
        "proposta_web": proposta_web,
        "texto_cliente": "\n".join(linhas_cliente),
        "texto_interno": "\n".join(linhas_internas),
        "texto": "\n".join(linhas_cliente),
    }


def criar_proposta_link(dados_prop: dict) -> str:
    token = secrets.token_urlsafe(8)
    with PROPOSTAS_LOCK:
        PROPOSTAS_SALVAS[token] = {
            "criado_em": datetime.now().strftime("%d/%m/%Y %H:%M"),
            "aceita": False,
            "dados": dados_prop,
        }
    return token


def renderizar_pagina_proposta_futurista(token: str, prop: dict) -> str:
    e = html_lib.escape
    data_txt = e(str(prop.get("data") or datetime.now().strftime("%d/%m/%Y")))
    cliente_val = re.sub(r"\s+", " ", str(prop.get("cliente") or "").strip())
    cliente_txt = e(cliente_val)
    modulo_val = re.sub(r"\s+", " ", str(prop.get("modulo") or "Campana e Monitoramento").strip())
    modulo_txt = e(modulo_val)
    operacao_txt = e(str(prop.get("operacao") or "Investigação e Monitoramento de Campo"))
    local_txt = e(str(prop.get("local") or ORIGEM_ORCAMENTO_LABEL))
    prazo_val = formatar_prazo_dias(str(prop.get("prazo_dias") or ""))
    prazo_txt = e(prazo_val)
    investimento_txt = e(str(prop.get("investimento") or "R$ 0,00"))
    pagamento_txt = e(str(prop.get("pagamento") or ""))
    validade_txt = e(str(prop.get("validade") or "5 dias corridos"))

    assinatura_raw = prop.get("assinatura") if isinstance(prop.get("assinatura"), dict) else {}
    resp_txt = e(str(assinatura_raw.get("responsavel") or ASSINATURA_RESPONSAVEL))
    agencia_txt = e(str(assinatura_raw.get("agencia") or ASSINATURA_AGENCIA))
    im_val = str(assinatura_raw.get("im") if "im" in assinatura_raw else ASSINATURA_IM or "").strip()
    im_txt = e(im_val)
    email_txt = e(str(assinatura_raw.get("email") or ASSINATURA_EMAIL))
    fone_txt = e(str(assinatura_raw.get("telefone") or ASSINATURA_TELEFONE))
    base_txt = e(str(assinatura_raw.get("base") or ASSINATURA_BASE))
    im_html = f" • I.M.: {im_txt}" if im_val else ""

    cliente_bloco_html = (
        f'<div class="info-row"><div class="info-label">Cliente / Razão Social</div>'
        f'<div class="info-val">{cliente_txt}</div></div>'
        if cliente_val else ""
    )

    inclusos = prop.get("incluso") or []
    itens_html = "".join(f"<li>{e(str(item))}</li>" for item in inclusos)

    link_aceite = f"https://wa.me/{WHATSAPP_NUMERO}?text={urllib.parse.quote(MENSAGEM_ACEITE)}"
    link_sair = f"https://wa.me/{WHATSAPP_NUMERO}"

    return f"""<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>A.I.C — Proposta de Serviços</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: "Segoe UI", Arial, sans-serif;
      background:
        radial-gradient(circle at 15% 10%, rgba(0, 229, 255, 0.16), transparent 36%),
        radial-gradient(circle at 85% 20%, rgba(14, 165, 233, 0.16), transparent 40%),
        linear-gradient(180deg, #030712 0%, #061024 55%, #030712 100%);
      color: #e2f1ff;
      min-height: 100vh;
      padding: 22px 14px 36px;
    }}
    .matrix-grid {{
      position: fixed;
      inset: 0;
      background-image:
        linear-gradient(rgba(0, 229, 255, 0.04) 1px, transparent 1px),
        linear-gradient(90deg, rgba(0, 229, 255, 0.04) 1px, transparent 1px);
      background-size: 28px 28px;
      pointer-events: none;
      z-index: 0;
    }}
    .container {{
      position: relative;
      z-index: 1;
      max-width: 720px;
      margin: 0 auto;
    }}
    .hud-card {{
      background: rgba(7, 17, 36, 0.92);
      border: 1px solid rgba(0, 229, 255, 0.38);
      box-shadow: 0 0 28px rgba(0, 212, 255, 0.14), inset 0 0 18px rgba(0, 212, 255, 0.04);
      border-radius: 14px;
      padding: 22px;
    }}
    .top-bar {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 10px;
      border-bottom: 1px solid rgba(56, 189, 248, 0.25);
      padding-bottom: 14px;
      margin-bottom: 16px;
    }}
    .brand {{
      font-size: 22px;
      font-weight: 800;
      letter-spacing: 2px;
      color: #00e5ff;
      text-shadow: 0 0 12px rgba(0, 229, 255, 0.45);
    }}
    .brand-sub {{
      font-size: 11px;
      letter-spacing: 1.4px;
      color: #7dd3fc;
      text-transform: uppercase;
      margin-top: 3px;
    }}
    .chip-data {{
      font-size: 12px;
      padding: 6px 12px;
      border-radius: 999px;
      border: 1px solid rgba(0, 229, 255, 0.45);
      background: rgba(2, 132, 199, 0.18);
      color: #bae6fd;
      font-weight: 600;
    }}
    .wave-bar {{
      display: flex;
      align-items: flex-end;
      gap: 3px;
      height: 16px;
      margin-bottom: 16px;
    }}
    .wave-bar span {{
      width: 4px;
      border-radius: 2px;
      background: linear-gradient(180deg, #00e5ff, #0284c7);
      opacity: 0.8;
    }}
    .wave-bar span:nth-child(1) {{ height: 6px; }}
    .wave-bar span:nth-child(2) {{ height: 13px; }}
    .wave-bar span:nth-child(3) {{ height: 16px; }}
    .wave-bar span:nth-child(4) {{ height: 9px; }}
    .wave-bar span:nth-child(5) {{ height: 15px; }}
    .wave-bar span:nth-child(6) {{ height: 7px; }}
    .wave-bar span:nth-child(7) {{ height: 14px; }}
    .wave-bar span:nth-child(8) {{ height: 6px; }}
    .info-grid {{
      display: grid;
      grid-template-columns: 1fr;
      gap: 10px;
      margin-bottom: 18px;
    }}
    .info-row {{
      background: rgba(3, 10, 24, 0.85);
      border: 1px solid rgba(30, 58, 95, 0.9);
      border-left: 3px solid #00e5ff;
      border-radius: 8px;
      padding: 10px 14px;
    }}
    .info-label {{
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 1px;
      color: #38bdf8;
      font-weight: 700;
      margin-bottom: 3px;
    }}
    .info-val {{
      font-size: 14px;
      color: #f0f9ff;
    }}
    .sec-title {{
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 1.5px;
      color: #00e5ff;
      font-weight: 700;
      margin: 0 0 10px 0;
    }}
    .incluso-list {{
      list-style: none;
      padding: 0;
      margin: 0 0 18px 0;
    }}
    .incluso-list li {{
      padding: 8px 12px;
      margin-bottom: 8px;
      border-radius: 8px;
      background: rgba(8, 22, 48, 0.78);
      border: 1px solid rgba(56, 189, 248, 0.22);
      font-size: 14px;
      color: #e0f2fe;
    }}
    .incluso-list li::before {{
      content: "▸ ";
      color: #00e5ff;
      font-weight: bold;
    }}
    .invest-box {{
      background: linear-gradient(135deg, rgba(2, 132, 199, 0.24), rgba(0, 229, 255, 0.08));
      border: 1px solid rgba(0, 229, 255, 0.55);
      border-radius: 10px;
      padding: 15px;
      margin-bottom: 12px;
    }}
    .invest-valor {{
      font-size: 24px;
      font-weight: 800;
      color: #ffffff;
      text-shadow: 0 0 14px rgba(0, 229, 255, 0.35);
      margin-bottom: 6px;
    }}
    .invest-cond {{
      font-size: 13px;
      color: #bae6fd;
      line-height: 1.45;
    }}
    .validade-txt {{
      font-size: 12px;
      color: #94a3b8;
      margin-bottom: 14px;
    }}
    .motivos-box {{
      background: rgba(4, 13, 30, 0.88);
      border: 1px solid rgba(0, 229, 255, 0.28);
      border-radius: 10px;
      padding: 14px 16px;
      margin-bottom: 16px;
    }}
    .motivos-txt {{
      margin: 0 0 10px 0;
      font-size: 13.5px;
      line-height: 1.55;
      color: #dbeafe;
    }}
    .motivos-lista {{
      margin: 0;
      padding-left: 18px;
      font-size: 13px;
      line-height: 1.5;
      color: #bae6fd;
    }}
    .motivos-lista li {{
      margin-bottom: 5px;
    }}
    .assinatura-box {{
      background: rgba(4, 13, 30, 0.92);
      border: 1px solid rgba(0, 229, 255, 0.34);
      border-top: 2px solid #00e5ff;
      border-radius: 10px;
      padding: 14px 16px;
      margin-bottom: 20px;
    }}
    .assinatura-linha-traco {{
      border-top: 1px solid rgba(125, 211, 252, 0.45);
      padding-top: 8px;
      margin-top: 14px;
      font-size: 14px;
      font-weight: 700;
      color: #ffffff;
    }}
    .assinatura-meta {{
      font-size: 12.5px;
      color: #bae6fd;
      line-height: 1.45;
      margin-top: 3px;
    }}
    .acoes {{
      display: flex;
      gap: 12px;
      flex-wrap: wrap;
    }}
    .btn-aceitar {{
      flex: 2;
      min-width: 210px;
      padding: 15px 18px;
      border-radius: 10px;
      border: 1px solid #00e5ff;
      background: linear-gradient(90deg, #0284c7, #00b8d4);
      color: #ffffff;
      font-size: 15px;
      font-weight: 800;
      letter-spacing: 0.5px;
      text-align: center;
      text-decoration: none;
      cursor: pointer;
      box-shadow: 0 0 20px rgba(0, 229, 255, 0.25);
    }}
    .btn-pdf {{
      flex: 1;
      min-width: 135px;
      padding: 15px 18px;
      border-radius: 10px;
      border: 1px solid rgba(0, 229, 255, 0.55);
      background: rgba(2, 132, 199, 0.22);
      color: #7dd3fc;
      font-size: 14px;
      font-weight: 700;
      text-align: center;
      cursor: pointer;
    }}
    .btn-sair {{
      flex: 1;
      min-width: 110px;
      padding: 15px 18px;
      border-radius: 10px;
      border: 1px solid rgba(148, 163, 184, 0.45);
      background: rgba(15, 23, 42, 0.92);
      color: #e2e8f0;
      font-size: 14px;
      font-weight: 700;
      text-align: center;
      text-decoration: none;
      cursor: pointer;
    }}
    @page {{
      size: A4 portrait;
      margin: 4.5mm;
    }}
    @media print {{
      .matrix-grid, .wave-bar, .acoes {{ display: none !important; }}
      html, body {{
        width: 100% !important;
        min-height: 0 !important;
        height: auto !important;
        margin: 0 !important;
        padding: 0 !important;
        background: #ffffff !important;
        color: #0f172a !important;
      }}
      .container {{
        max-width: 100% !important;
        margin: 0 !important;
      }}
      .hud-card {{
        background: #ffffff !important;
        color: #0f172a !important;
        border: 1px solid #cbd5e1 !important;
        box-shadow: none !important;
        border-radius: 8px !important;
        padding: 8px 11px !important;
        break-inside: avoid !important;
        page-break-inside: avoid !important;
      }}
      .top-bar {{
        padding-bottom: 5px !important;
        margin-bottom: 6px !important;
        border-bottom-color: #cbd5e1 !important;
      }}
      .brand {{
        font-size: 16px !important;
        color: #0f172a !important;
        text-shadow: none !important;
      }}
      .brand-sub, .validade-txt {{
        color: #475569 !important;
        font-size: 9.5px !important;
      }}
      .chip-data {{
        background: #f1f5f9 !important;
        color: #0f172a !important;
        border-color: #cbd5e1 !important;
        font-size: 10px !important;
        padding: 3px 7px !important;
      }}
      .info-grid {{
        gap: 3px !important;
        margin-bottom: 6px !important;
      }}
      .info-row {{
        background: #ffffff !important;
        border: 1px solid #cbd5e1 !important;
        border-left: 3px solid #0f172a !important;
        padding: 3px 8px !important;
      }}
      .info-label, .sec-title {{
        color: #0f172a !important;
        font-size: 9.5px !important;
        margin-bottom: 1px !important;
      }}
      .info-val {{
        color: #0f172a !important;
        font-size: 10.5px !important;
      }}
      .incluso-list {{
        margin-bottom: 6px !important;
      }}
      .incluso-list li {{
        background: #ffffff !important;
        color: #0f172a !important;
        border: 1px solid #e2e8f0 !important;
        padding: 3px 7px !important;
        margin-bottom: 2px !important;
        font-size: 10px !important;
      }}
      .incluso-list li::before {{
        color: #0f172a !important;
      }}
      .invest-box {{
        background: #f8fafc !important;
        border: 1px solid #94a3b8 !important;
        padding: 6px 9px !important;
        margin-bottom: 5px !important;
      }}
      .invest-valor {{
        color: #0f172a !important;
        text-shadow: none !important;
        font-size: 15.5px !important;
        margin-bottom: 2px !important;
      }}
      .invest-cond {{
        color: #0f172a !important;
        font-size: 10px !important;
      }}
      .validade-txt {{
        margin-bottom: 5px !important;
      }}
      .motivos-box {{
        background: #ffffff !important;
        border: 1px solid #cbd5e1 !important;
        padding: 6px 9px !important;
        margin-bottom: 5px !important;
      }}
      .motivos-txt {{
        color: #0f172a !important;
        font-size: 9.5px !important;
        line-height: 1.25 !important;
        margin-bottom: 3px !important;
      }}
      .motivos-lista {{
        color: #0f172a !important;
        font-size: 9.5px !important;
        line-height: 1.24 !important;
      }}
      .motivos-lista li {{
        margin-bottom: 1px !important;
      }}
      .assinatura-box {{
        background: #f8fafc !important;
        border: 1px solid #cbd5e1 !important;
        border-top: 2px solid #0f172a !important;
        padding: 6px 9px !important;
        margin-bottom: 0 !important;
      }}
      .assinatura-linha-traco {{
        border-top-color: #334155 !important;
        padding-top: 4px !important;
        margin-top: 8px !important;
        font-size: 11px !important;
        color: #0f172a !important;
      }}
      .assinatura-meta {{
        color: #1e293b !important;
        font-size: 9.5px !important;
        line-height: 1.25 !important;
        margin-top: 1px !important;
      }}
    }}
  </style>
</head>
<body>
  <div class="matrix-grid"></div>
  <div class="container">
    <div class="hud-card">
      <div class="top-bar">
        <div>
          <div class="brand">A.I.C</div>
          <div class="brand-sub">Agência de Investigação Charlie // Proposta de Serviços</div>
        </div>
        <div class="chip-data">Data: {data_txt}</div>
      </div>

      <div class="wave-bar" aria-hidden="true">
        <span></span><span></span><span></span><span></span><span></span><span></span><span></span><span></span>
      </div>

      <div class="info-grid">
        {cliente_bloco_html}
        <div class="info-row">
          <div class="info-label">Módulo / Segmento</div>
          <div class="info-val">{modulo_txt}</div>
        </div>
        <div class="info-row">
          <div class="info-label">Operação</div>
          <div class="info-val">{operacao_txt}</div>
        </div>
        <div class="info-row">
          <div class="info-label">Local</div>
          <div class="info-val">{local_txt}</div>
        </div>
        <div class="info-row">
          <div class="info-label">Prazo</div>
          <div class="info-val">{prazo_txt}</div>
        </div>
      </div>

      <div class="sec-title">O que está incluso</div>
      <ul class="incluso-list">
        {itens_html}
      </ul>

      <div class="invest-box">
        <div class="info-label">Investimento Total</div>
        <div class="invest-valor">{investimento_txt}</div>
        <div class="invest-cond"><strong>Condição de pagamento:</strong> {pagamento_txt}</div>
      </div>

      <div class="validade-txt">Validade da proposta: {validade_txt}.</div>

      <div class="motivos-box">
        <div class="sec-title">Por que contratar a A.I.C — Agência de Investigação Charlie</div>
        <p class="motivos-txt">
          Quando a decisão exige clareza e segurança, improviso custa caro. A <strong>A.I.C — Agência de Investigação Charlie</strong> atua com <strong>cumprimento rigoroso das leis</strong>, <strong>atuação firme na discrição</strong> e foco em evidências objetivas para proteger seus interesses do início ao fim.
        </p>
        <ul class="motivos-lista">
          <li><strong>Cumprimento rigoroso das leis:</strong> apuração conduzida dentro da legalidade, com métodos lícitos e ética profissional.</li>
          <li><strong>Atuação firme na discrição:</strong> postura reservada e criteriosa em campo para evitar exposição ou alertas indevidos.</li>
          <li><strong>Provas organizadas e claras:</strong> registros técnicos e relatório circunstanciado prontos para orientar suas próximas decisões.</li>
        </ul>
      </div>

      <div class="assinatura-box">
        <div class="sec-title">Assinatura e Dados do Responsável</div>
        <div class="assinatura-linha-traco">{resp_txt}</div>
        <div class="assinatura-meta">
          <strong>{agencia_txt}</strong>{im_html}<br />
          E-mail: {email_txt} • Telefone/WhatsApp: {fone_txt} • Base: {base_txt}
        </div>
      </div>

      <div class="acoes">
        <a class="btn-aceitar" href="{e(link_aceite)}" onclick="registrarAceite()">Aceitar proposta e pedir formulário</a>
        <button type="button" class="btn-pdf" onclick="gerarPdfProposta()">Gerar PDF</button>
        <a class="btn-sair" href="{e(link_sair)}">Sair</a>
      </div>
    </div>
  </div>

  <script>
    function registrarAceite() {{
      if (navigator.sendBeacon) {{
        navigator.sendBeacon("/api/proposta/{e(token)}/aceita");
      }}
    }}

    function gerarPdfProposta() {{
      window.print();
    }}
  </script>
</body>
</html>
"""


HTML_LOGIN = """<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>A.I.C — Acesso Remoto</title>
  <style>
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 16px;
      background: #0b0f14;
      color: #e0f2fe;
      font-family: Consolas, monospace;
    }
    .login-card {
      width: 100%;
      max-width: 380px;
      background: #111822;
      border: 1px solid #1e3a4c;
      border-radius: 8px;
      padding: 20px;
    }
    h1 { margin: 0 0 8px; color: #00e5ff; font-size: 1.05rem; }
    p { margin: 0 0 14px; color: #7f9eb2; font-size: 0.82rem; }
    label { display: block; font-size: 0.8rem; color: #7f9eb2; margin-bottom: 4px; }
    input {
      width: 100%;
      padding: 9px 10px;
      margin-bottom: 12px;
      background: #16202c;
      color: #00e5ff;
      border: 1px solid #1e3a4c;
      border-radius: 4px;
      font-family: inherit;
    }
    button {
      width: 100%;
      padding: 10px;
      border: none;
      border-radius: 5px;
      background: #00ff88;
      color: #081016;
      font-family: inherit;
      font-weight: bold;
      cursor: pointer;
    }
    .erro { color: #ff6b6b; font-size: 0.82rem; margin-bottom: 10px; }
  </style>
</head>
<body>
  <form class="login-card" method="POST" action="/login">
    <h1>◈ A.I.C — ACESSO EXTERNO</h1>
    <p>Dispositivo fora do servidor principal: informe usuário e senha para entrar.</p>
    __ERRO_HTML__
    <label>Usuário</label>
    <input type="text" name="usuario" autocomplete="username" required />
    <label>Senha</label>
    <input type="password" name="senha" autocomplete="current-password" required />
    <button type="submit">ENTRAR</button>
  </form>
</body>
</html>
"""


HTML_CALCULADORA = """<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>A.I.C — Calculadora Operacional (Web & Mobile)</title>
  <style>
    :root {
      --bg: #0b0f14;
      --panel: #111822;
      --input: #16202c;
      --cyan: #00e5ff;
      --green: #00ff88;
      --amber: #ffaa00;
      --text: #e0f2fe;
      --muted: #7f9eb2;
      --border: #1e3a4c;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 14px;
      background: var(--bg);
      color: var(--text);
      font-family: Consolas, monospace;
    }
    .container {
      max-width: 1160px;
      margin: 0 auto;
      display: grid;
      grid-template-columns: 1.05fr 1.15fr;
      gap: 14px;
    }
    @media (max-width: 860px) {
      .container { grid-template-columns: 1fr; }
    }
    .card {
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 14px;
      margin-bottom: 14px;
    }
    h1, h2 {
      margin: 0 0 10px 0;
      color: var(--cyan);
      font-size: 1rem;
    }
    .qr-box {
      display: flex;
      flex-wrap: wrap;
      gap: 14px;
      align-items: center;
    }
    .qr-box img {
      width: 132px;
      height: 132px;
      background: #ffffff;
      padding: 6px;
      border-radius: 6px;
    }
    .grid-2 {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 8px 12px;
    }
    .full { grid-column: 1 / -1; }
    @media (max-width: 540px) {
      .grid-2 { grid-template-columns: 1fr; }
      .full { grid-column: auto; }
    }
    label {
      display: block;
      font-size: 0.78rem;
      color: var(--muted);
      margin-bottom: 3px;
    }
    input, select {
      width: 100%;
      padding: 7px 9px;
      background: var(--input);
      color: var(--cyan);
      border: 1px solid var(--border);
      border-radius: 4px;
      font-family: inherit;
      font-size: 0.88rem;
    }
    .btn-row {
      display: flex;
      gap: 8px;
      margin-top: 10px;
      flex-wrap: wrap;
    }
    button, a.btn-link-abrir {
      flex: 1;
      min-width: 140px;
      padding: 10px;
      border: none;
      border-radius: 5px;
      font-family: inherit;
      font-weight: bold;
      cursor: pointer;
      text-align: center;
      text-decoration: none;
      font-size: 0.85rem;
    }
    .btn-cyan { background: #0d2b3e; color: var(--cyan); border: 1px solid var(--cyan); }
    .btn-green { background: var(--green); color: #081016; }
    .btn-amber { background: #2a1919; color: var(--amber); border: 1px solid var(--amber); }
    .btn-wpp { background: #128c7e; color: #ffffff; border: 1px solid #25d366; }
    .tab-active { outline: 2px solid var(--green); }
    pre {
      background: #080c10;
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 12px;
      color: var(--green);
      white-space: pre-wrap;
      min-height: 360px;
      font-size: 0.84rem;
      margin: 0;
    }
    .muted { color: var(--muted); font-size: 0.8rem; }
    .link-proposta-box {
      margin-top: 10px;
      padding: 10px;
      border-radius: 6px;
      background: #080c10;
      border: 1px solid var(--cyan);
    }
  </style>
</head>
<body>
  <div class="card" style="max-width:1160px;margin:0 auto 14px;">
    <h1>◈ A.I.C — CALCULADORA OPERACIONAL & LOGÍSTICA (WEB + CELULAR)</h1>
    <div class="qr-box">
      <img src="/qrcode.png" alt="QR Code para acessar no celular" onerror="this.style.display='none'" />
      <div>
        <div><strong>Acesso no celular / outro dispositivo:</strong></div>
        <div style="margin:6px 0;"><a href="__MOBILE_URL__" style="color:#00e5ff;">__MOBILE_URL__</a></div>
        <div class="muted" id="status_web">Origem: Piracicaba - SP • Proposta exibe apenas o prazo em dias corridos</div>
      </div>
    </div>
  </div>

  <div class="container">
    <div class="card">
      <h2>[ CALCULADORA INTERNA — PARÂMETROS & CUSTOS ]</h2>
      <div class="grid-2">
        <div class="full"><label>Nome do Cliente / Razão Social</label><input id="cliente" value="" placeholder="Ex.: João Silva ou Empresa Ltda" /></div>
        <div>
          <label>Módulo / Segmento</label>
          <select id="modulo" onchange="calcular()">
            <option value="Campana e Monitoramento" selected>Campana e Monitoramento</option>
            <option value="Investigação Conjugal / Familiar">Investigação Conjugal / Familiar</option>
            <option value="Investigação Trabalhista / Empresarial">Investigação Trabalhista / Empresarial</option>
            <option value="Diligência / Levantamento em Campo">Diligência / Levantamento em Campo</option>
            <option value="Acompanhamento e Registro Probatório">Acompanhamento e Registro Probatório</option>
            <option value="Levantamento de Dados">Levantamento de Dados</option>
            <option value="Investigação Social">Investigação Social</option>
            <option value="Antecedentes">Antecedentes</option>
            <option value="Localização de Pessoas e Bens">Localização de Pessoas e Bens</option>
            <option value="Prevenção de Perdas / Empresarial">Prevenção de Perdas / Empresarial</option>
          </select>
        </div>
        <div><label>Tipo de Operação (proposta)</label><input id="operacao" value="Investigação e Monitoramento de Campo" /></div>
        <div><label>Cidade de Destino</label><input id="cidade" value="Charqueada" /></div>
        <div><label>Estado (UF)</label><input id="uf" value="SP" maxlength="2" /></div>
        <div><label>Bairro (se Piracicaba)</label><input id="bairro" value="" /></div>
        <div><label>Distância Ida (km)</label><input id="distancia_ida" value="28.2" /></div>
        <div><label>Preço Combustível (R$/L)</label><input id="preco_comb" value="6.09" /></div>
        <div><label>Consumo Veículo (km/L)</label><input id="consumo" value="9.1" /></div>
        <div><label>Qtd. Pedágios (Ida)</label><input id="qtd_pedagios" value="1" /></div>
        <div><label>Valor Médio Pedágio (R$)</label><input id="valor_pedagio_un" value="7.40" /></div>
        <div><label>Total Pedágios Ida+Volta (R$)</label><input id="pedagio_ida_volta" value="14.80" /></div>
        <div><label>Horas por Diária</label><input id="horas_dia" value="8" /></div>
        <div><label>Valor Hora Técnica (R$)</label><input id="valor_hora" value="100.00" /></div>
        <div><label>Dias de Campo (uso interno)</label><input id="dias" value="7" /></div>
        <div><label>Prazo do Caso em Dias Corridos (cliente)</label><input id="prazo_dias" value="20 dias corridos" placeholder="Ex.: 20 dias corridos ou 15" /></div>
        <div><label>Periculosidade / Dia (R$)</label><input id="periculosidade_dia" value="100.00" /></div>
        <div><label>Alimentação / Dia (R$)</label><input id="almoco_dia" value="45.00" /></div>
        <div><label>Diária Hotel (&gt;100 km) (R$)</label><input id="hotel_diaria" value="160.00" /></div>
        <div><label>Passagem Aérea I+V (Fora SP)</label><input id="passagem_aerea" value="0.00" /></div>
        <div>
          <label>Arredondamento Valor Final</label>
          <select id="arredondamento" onchange="calcular()">
            <option value="dezena" selected>Dezena (ex.: R$ 6.980,00)</option>
            <option value="centena">Centena (ex.: R$ 7.000,00)</option>
            <option value="exato">Exato (sem arredondar)</option>
          </select>
        </div>
        <div><label>WhatsApp Destino (opcional, só DDD+Nº)</label><input id="wpp_telefone" value="19990256320" placeholder="Ex: 19990256320" /></div>
      </div>

      <div class="btn-row">
        <button class="btn-cyan" onclick="atualizarRota()">🌐 ATUALIZAR ROTA & CUSTOS WEB</button>
        <button class="btn-amber" onclick="limparCampos()">🧹 LIMPAR</button>
      </div>
      <div class="btn-row">
        <button class="btn-green" onclick="calcular()">⚡ CALCULAR ORÇAMENTO</button>
      </div>
    </div>

    <div class="card">
      <h2>[ SAÍDA — CLIENTE vs. INTERNO ]</h2>
      <div class="btn-row" style="margin-top:0;margin-bottom:10px;">
        <button id="tab_cliente" class="btn-green tab-active" onclick="setModoVisualizacao('cliente')">📄 PROPOSTA CLIENTE</button>
        <button id="tab_interno" class="btn-cyan" onclick="setModoVisualizacao('interno')">🔒 CONTROLE INTERNO</button>
      </div>
      <pre id="saida">Carregando orçamento...</pre>
      <div class="btn-row">
        <button class="btn-cyan" onclick="copiarSaida()">📋 COPIAR TEXTO ATUAL</button>
        <button class="btn-green" onclick="gerarLinkProposta()">🔗 GERAR LINK DA PROPOSTA</button>
        <button class="btn-wpp" onclick="enviarWhatsApp()">💬 ENVIAR VIA WHATSAPP</button>
      </div>

      <div id="box_link_proposta" class="link-proposta-box" style="display:none;">
        <label for="input_link_proposta">Link da proposta futurista (aceite abre WhatsApp para 19990256320):</label>
        <div class="btn-row" style="margin-top:6px;">
          <input id="input_link_proposta" type="text" readonly />
          <button class="btn-cyan" onclick="copiarLinkProposta()">COPIAR LINK</button>
          <a id="link_abrir_proposta" class="btn-link-abrir btn-green" href="#" target="_blank">ABRIR PÁGINA</a>
        </div>
      </div>
    </div>
  </div>

  <script>
    let ultimoResultado = { texto_cliente: '', texto_interno: '', proposta_web: null };
    let modoVis = 'cliente';

    function val(id) { return document.getElementById(id).value; }
    function setVal(id, v) { document.getElementById(id).value = v; }

    function payloadAtual() {
      return {
        cliente: val('cliente'),
        modulo: val('modulo'),
        operacao: val('operacao'),
        cidade: val('cidade'),
        uf: val('uf'),
        bairro: val('bairro'),
        distancia_ida: val('distancia_ida'),
        preco_comb: val('preco_comb'),
        consumo: val('consumo'),
        qtd_pedagios: val('qtd_pedagios'),
        valor_pedagio_un: val('valor_pedagio_un'),
        pedagio_ida_volta: val('pedagio_ida_volta'),
        horas_dia: val('horas_dia'),
        valor_hora: val('valor_hora'),
        dias: val('dias'),
        prazo_dias: val('prazo_dias'),
        periculosidade_dia: val('periculosidade_dia'),
        almoco_dia: val('almoco_dia'),
        hotel_diaria: val('hotel_diaria'),
        passagem_aerea: val('passagem_aerea'),
        arredondamento: val('arredondamento')
      };
    }

    function renderizarSaida() {
      const txt = modoVis === 'cliente' ? ultimoResultado.texto_cliente : ultimoResultado.texto_interno;
      document.getElementById('saida').textContent = txt || '';
      document.getElementById('tab_cliente').classList.toggle('tab-active', modoVis === 'cliente');
      document.getElementById('tab_interno').classList.toggle('tab-active', modoVis === 'interno');
    }

    function setModoVisualizacao(modo) {
      modoVis = modo;
      renderizarSaida();
    }

    async function atualizarRota() {
      document.getElementById('status_web').textContent = 'Consultando rota, pedágios, combustível e passagens...';
      const r = await fetch('/api/rota', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ cidade: val('cidade'), uf: val('uf'), bairro: val('bairro') })
      });
      if (r.status === 401) { window.location.reload(); return; }
      const d = await r.json();
      setVal('distancia_ida', Number(d.km_ida || 0).toFixed(1));
      setVal('qtd_pedagios', d.qtd_pedagios || 0);
      setVal('valor_pedagio_un', Number(d.valor_pedagio_un || 0).toFixed(2));
      setVal('pedagio_ida_volta', Number(d.pedagio_ida_volta || 0).toFixed(2));
      setVal('preco_comb', Number(d.preco_comb || 6.09).toFixed(2));
      setVal('passagem_aerea', Number(d.passagem_aerea || 0).toFixed(2));
      setVal('valor_hora', Number(d.valor_hora || 100).toFixed(2));
      setVal('periculosidade_dia', Number(d.periculosidade_dia || 100).toFixed(2));
      if (Number(d.km_ida || 0) > 100) setVal('hotel_diaria', '160.00');
      document.getElementById('status_web').textContent = 'Atualizado via ' + (d.fonte_rota || 'referência local');
      await calcular();
    }

    async function calcular() {
      const r = await fetch('/api/calcular', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(payloadAtual())
      });
      if (r.status === 401) { window.location.reload(); return; }
      const d = await r.json();
      if (d.erro) {
        document.getElementById('saida').textContent = 'Erro: ' + d.erro;
        return;
      }
      ultimoResultado = d;
      setVal('valor_hora', Number(d.valor_hora).toFixed(2));
      setVal('periculosidade_dia', Number(d.periculosidade_dia).toFixed(2));
      if (d.prazo_dias) setVal('prazo_dias', d.prazo_dias);
      renderizarSaida();
    }

    async function gerarLinkProposta() {
      const r = await fetch('/api/calcular', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(payloadAtual())
      });
      if (r.status === 401) { window.location.reload(); return; }
      const calc = await r.json();
      if (calc.erro) return;
      ultimoResultado = calc;
      renderizarSaida();

      const resp = await fetch('/api/gerar-link-proposta', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(calc.proposta_web || {})
      });
      if (resp.status === 401) { window.location.reload(); return; }
      const data = await resp.json();
      if (!data.url) return;

      document.getElementById('input_link_proposta').value = data.url;
      document.getElementById('link_abrir_proposta').href = data.url;
      document.getElementById('box_link_proposta').style.display = 'block';
    }

    function copiarLinkProposta() {
      const inp = document.getElementById('input_link_proposta');
      if (!inp || !inp.value) return;
      if (navigator.clipboard) {
        navigator.clipboard.writeText(inp.value);
      } else {
        inp.select();
        document.execCommand('copy');
      }
    }

    function limparCampos() {
      setVal('cliente', '');
      setVal('modulo', 'Campana e Monitoramento');
      setVal('operacao', 'Investigação e Monitoramento de Campo');
      setVal('cidade', '');
      setVal('uf', 'SP');
      setVal('bairro', '');
      setVal('prazo_dias', '20 dias corridos');
      setVal('distancia_ida', '0.0');
      setVal('qtd_pedagios', '0');
      setVal('valor_pedagio_un', '0.00');
      setVal('pedagio_ida_volta', '0.00');
      setVal('valor_hora', '100.00');
      setVal('periculosidade_dia', '100.00');
      setVal('hotel_diaria', '160.00');
      setVal('passagem_aerea', '0.00');
      ultimoResultado = { texto_cliente: 'Campos limpos.', texto_interno: 'Campos limpos.', proposta_web: null };
      renderizarSaida();
    }

    function copiarSaida() {
      const txt = document.getElementById('saida').textContent;
      if (navigator.clipboard) navigator.clipboard.writeText(txt);
    }

    function enviarWhatsApp() {
      const txt = (ultimoResultado.texto_cliente || document.getElementById('saida').textContent || '').trim();
      if (!txt) return;
      let fone = val('wpp_telefone').replace(/\D/g, '');
      if (fone.length === 10 || fone.length === 11) {
        fone = '55' + fone;
      }
      const baseUrl = fone ? ('https://wa.me/' + fone) : 'https://wa.me/';
      const link = baseUrl + '?text=' + encodeURIComponent(txt);
      window.open(link, '_blank', 'noopener,noreferrer');
    }

    calcular();
  </script>
</body>
</html>
"""


def iniciar_calculadora_web(porta: int = 8799, abrir_navegador: bool = True) -> None:
    porta_ativa = int(os.environ.get("PORT", porta))
    ip_local = obter_ip_local()
    url_local = f"http://127.0.0.1:{porta_ativa}/"
    url_mobile = f"http://{ip_local}:{porta_ativa}/"
    qr_png = gerar_qrcode_png_bytes(url_mobile)

    class Handler(BaseHTTPRequestHandler):
        def _eh_servidor_principal(self) -> bool:
            ip_cliente = (self.client_address[0] if self.client_address else "").strip()
            return ip_cliente in {"127.0.0.1", "::1"}

        def _esta_autenticado(self) -> bool:
            if self._eh_servidor_principal():
                return True
            raw_cookie = self.headers.get("Cookie", "")
            if not raw_cookie:
                return False
            cookie = SimpleCookie()
            try:
                cookie.load(raw_cookie)
            except Exception:
                return False
            morsel = cookie.get(NOME_COOKIE_SESSAO)
            return bool(morsel and _token_sessao_valido(morsel.value))

        def _enviar_html(self, codigo: int, html_str: str, cookie_header: str | None = None) -> None:
            raw = html_str.encode("utf-8")
            self.send_response(codigo)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            if cookie_header:
                self.send_header("Set-Cookie", cookie_header)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _enviar_login(self, erro_msg: str = "") -> None:
            erro_html = f'<div class="erro">{erro_msg}</div>' if erro_msg else ""
            pagina = HTML_LOGIN.replace("__ERRO_HTML__", erro_html)
            self._enviar_html(200, pagina)

        def _json(self, status: int, payload: dict) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _base_url_requisicao(self) -> str:
            host = self.headers.get("Host") or f"{ip_local}:{porta_ativa}"
            proto = self.headers.get("X-Forwarded-Proto") or "http"
            return f"{proto}://{host}"

        def do_GET(self) -> None:
            rota = urllib.parse.urlparse(self.path).path

            match_prop = re.fullmatch(r"/p/([A-Za-z0-9_-]+)", rota)
            if match_prop:
                token_prop = match_prop.group(1)
                with PROPOSTAS_LOCK:
                    entry = PROPOSTAS_SALVAS.get(token_prop)
                if not entry:
                    self._enviar_html(404, "<h3>Link de proposta inválido ou expirado.</h3>")
                    return
                pagina_prop = renderizar_pagina_proposta_futurista(token_prop, entry.get("dados") or {})
                self._enviar_html(200, pagina_prop)
                return

            if not self._esta_autenticado():
                self._enviar_login()
                return

            if rota == "/qrcode.png" and qr_png:
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(qr_png)))
                self.end_headers()
                self.wfile.write(qr_png)
                return

            html = HTML_CALCULADORA.replace("__MOBILE_URL__", url_mobile)
            self._enviar_html(200, html)

        def do_POST(self) -> None:
            tamanho = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(tamanho) if tamanho > 0 else b"{}"
            rota = urllib.parse.urlparse(self.path).path

            if rota == "/login":
                content_type = self.headers.get("Content-Type", "")
                if "application/json" in content_type:
                    try:
                        form = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
                    except Exception:
                        form = {}
                    usuario = str(form.get("usuario") or "").strip()
                    senha = str(form.get("senha") or "").strip()
                else:
                    parsed = urllib.parse.parse_qs(raw.decode("utf-8", errors="ignore"))
                    usuario = (parsed.get("usuario", [""])[0] or "").strip()
                    senha = (parsed.get("senha", [""])[0] or "").strip()

                if hmac.compare_digest(usuario, USUARIO_REMOTO) and hmac.compare_digest(senha, SENHA_REMOTA):
                    token = _gerar_token_sessao(usuario)
                    cookie_val = f"{NOME_COOKIE_SESSAO}={token}; Path=/; HttpOnly; SameSite=Lax"
                    self.send_response(302)
                    self.send_header("Set-Cookie", cookie_val)
                    self.send_header("Location", "/")
                    self.end_headers()
                    return

                self._enviar_login("Usuário ou senha inválidos.")
                return

            match_aceite = re.fullmatch(r"/api/proposta/([A-Za-z0-9_-]+)/aceita", rota)
            if match_aceite:
                token_prop = match_aceite.group(1)
                with PROPOSTAS_LOCK:
                    if token_prop in PROPOSTAS_SALVAS:
                        PROPOSTAS_SALVAS[token_prop]["aceita"] = True
                        PROPOSTAS_SALVAS[token_prop]["aceita_em"] = datetime.now().strftime("%d/%m/%Y %H:%M")
                self._json(200, {"ok": True})
                return

            if not self._esta_autenticado():
                self._json(401, {"erro": "Sessão não autenticada. Faça login para acessar."})
                return

            try:
                dados = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
            except Exception:
                dados = {}

            if rota == "/api/rota":
                cidade = (dados.get("cidade") or "").strip()
                uf = (dados.get("uf") or "SP").strip().upper()
                bairro = (dados.get("bairro") or "").strip()
                info_rota = estimar_rota_e_pedagios(cidade, uf, bairro)
                preco_comb, _ = buscar_combustivel_sp()
                passagem, _ = buscar_passagem_referencia(cidade, uf)
                info_rota["preco_comb"] = preco_comb
                info_rota["passagem_aerea"] = passagem
                info_rota["valor_hora"] = 200.0 if (uf and uf != "SP") else 100.0
                info_rota["periculosidade_dia"] = periculosidade_por_cidade(cidade)
                self._json(200, info_rota)
            elif rota == "/api/calcular":
                self._json(200, calcular_orcamento_completo(dados))
            elif rota == "/api/gerar-link-proposta":
                token_prop = criar_proposta_link(dados)
                url_prop = f"{self._base_url_requisicao()}/p/{token_prop}"
                self._json(200, {"token": token_prop, "url": url_prop})
            else:
                self._json(404, {"erro": "Rota não encontrada"})

        def log_message(self, format, *args) -> None:
            return

    servidor = ThreadingHTTPServer(("0.0.0.0", porta_ativa), Handler)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()

    print(f"Calculadora aberta no navegador: {url_local}")
    print(f"Acesso externo / celular: {url_mobile} (Login: {USUARIO_REMOTO} / {SENHA_REMOTA})")
    print(gerar_qrcode_ascii(url_mobile))

    if abrir_navegador and not os.environ.get("PORT"):
        try:
            webbrowser.open_new_tab(url_local)
        except Exception:
            pass

    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        servidor.shutdown()


if __name__ == "__main__":
    iniciar_calculadora_web(porta=8799, abrir_navegador=True)
