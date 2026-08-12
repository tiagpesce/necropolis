#!/usr/bin/env python3
"""
Monitor diario do registro de CCT/ACT no sistema Mediador (MTE) pro
Sindicato do Comercio Atacadista e Distribuidor (CNPJ 06.037.567/0001-19).

MECANISMO (validado manualmente em 2026-08-12):
  POST https://mediador.trabalho.gov.br/sistemas/mediador/ConsultarInstColetivo/getConsultaBasica
  Content-Type: application/x-www-form-urlencoded
  Body: nrRegistro=<UF+SEQUENCIAL/ANO>&nrProcesso=&nrRequerimento=

  - ACHOU: HTTP 200, corpo contem "window.open(...ResumoVisualizar?nrSolicitacao=...)"
  - NAO ACHOU: HTTP 500, corpo JSON {"message": "Nenhum registro encontrado."}

  A busca por CNPJ/Razao Social (tela "Consulta Basica" padrao) EXIGE reCAPTCHA
  de verdade e nao e automatizavel. A busca por numero de registro/processo/
  solicitacao NAO tem CAPTCHA nenhum - e a base deste script.

POR QUE UMA FAIXA, NAO UM NUMERO FIXO:
  SC002001/2025 e SC002001/2026 sao ENTIDADES DIFERENTES (nao e o mesmo
  sindicato se repetindo) - o numero e um contador sequencial do estado
  inteiro, reiniciado todo ano. O historico de datas do SC002001 varia de
  30/07 a 22/10 ao longo dos anos (2020-2026) - largo demais pra confiar
  numa janela de mes. Por isso NAO ha filtro de temporada: o script varre a
  FAIXA de numeros TODO DIA, o ano inteiro, e verifica, pra cada um que
  existir, se o CNPJ do sindicato aparece no texto do resumo. Martelo burro
  de proposito - falha por volume de requisicao, nunca por suposicao errada
  de quando a janela "deveria" abrir.

MODO TESTE:
  CCT_TEST_MODE=1 pula a consulta real e dispara um alerta FALSO (dados
  inventados) pelos mesmos canais (ntfy/e-mail), so pra validar que o
  pipeline (secrets, GitHub Actions, entrega) esta funcionando.
"""

import os
import sys
import json
import smtplib
import urllib.request
import urllib.parse
import urllib.error
from email.mime.text import MIMEText

BASE_URL = "https://mediador.trabalho.gov.br/sistemas/mediador"
SEARCH_URL = f"{BASE_URL}/ConsultarInstColetivo/getConsultaBasica"
LANDING_URL = f"{BASE_URL}/ConsultarInstColetivo"
RESUMO_URL = f"{BASE_URL}/Resumo/ResumoVisualizar"

UF = os.environ.get("CCT_UF", "SC")
ANO_ALVO = os.environ.get("CCT_ANO", "2027")
BASE_NUM = int(os.environ.get("CCT_BASE", "2001"))
RANGE_JANELA = int(os.environ.get("CCT_RANGE", "250"))  # +/- ao redor de BASE_NUM
CNPJ_ALVO = os.environ.get("CCT_CNPJ_ALVO", "06.037.567/0001-19")

TEST_MODE = os.environ.get("CCT_TEST_MODE", "").strip().lower() in ("1", "true", "yes")

HEADERS_BASE = {"User-Agent": "Mozilla/5.0 (compatible; cct-monitor/1.0)"}


def nova_sessao():
    req = urllib.request.Request(LANDING_URL, headers=HEADERS_BASE)
    resp = urllib.request.urlopen(req, timeout=20)
    cookie = resp.headers.get("Set-Cookie", "")
    for part in cookie.split(";"):
        if "ASP.NET_SessionId" in part:
            return part.strip()
    return ""


def consultar_registro(numero_registro, session_cookie):
    """Retorna (existe: bool, nr_solicitacao: str|None)."""
    body = f"nrRegistro={urllib.parse.quote(numero_registro, safe='')}&nrProcesso=&nrRequerimento="
    req = urllib.request.Request(
        SEARCH_URL,
        data=body.encode("utf-8"),
        method="POST",
        headers={
            **HEADERS_BASE,
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": LANDING_URL,
            "Origin": BASE_URL.split("/sistemas")[0],
            "Cookie": session_cookie,
        },
    )
    try:
        resp = urllib.request.urlopen(req, timeout=20)
        text = resp.read().decode("utf-8", errors="replace")
        if "window.open" in text:
            marker = "nrSolicitacao="
            start = text.find(marker)
            nr_solicitacao = None
            if start != -1:
                start += len(marker)
                end = text.find("'", start)
                nr_solicitacao = text[start:end]
            return True, nr_solicitacao
    except urllib.error.HTTPError as e:
        if e.code == 500:
            payload = e.read().decode("utf-8", errors="replace")
            try:
                msg = json.loads(payload).get("message", "")
            except json.JSONDecodeError:
                msg = payload[:200]
            if "Nenhum registro encontrado" in msg:
                return False, None
            raise RuntimeError(f"Erro inesperado (500) em {numero_registro}: {msg}")
        raise
    return False, None


def buscar_resumo_texto(nr_solicitacao, session_cookie):
    url = f"{RESUMO_URL}?nrSolicitacao={urllib.parse.quote(nr_solicitacao)}"
    req = urllib.request.Request(url, headers={**HEADERS_BASE, "Cookie": session_cookie})
    try:
        resp = urllib.request.urlopen(req, timeout=20)
        return resp.read().decode("utf-8", errors="replace")
    except Exception as e:
        print(f"[warn] falha ao buscar resumo de {nr_solicitacao}: {e}", file=sys.stderr)
        return ""


def alertar_ntfy(numero_registro, nr_solicitacao, teste=False):
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        print("[warn] NTFY_TOPIC nao configurado, pulando push", file=sys.stderr)
        return
    prefixo = "[TESTE] " if teste else ""
    titulo = f"{prefixo}CCT ENCONTRADA - agir ja"
    msg = f"{prefixo}CCT publicada: {numero_registro} (solicitacao {nr_solicitacao}). Prazo de 10 dias para renuncia comeca a contar AGORA."
    req = urllib.request.Request(
        f"https://ntfy.sh/{topic}",
        data=msg.encode("utf-8"),
        headers={"Title": titulo, "Priority": "urgent", "Tags": "rotating_light"},
    )
    try:
        urllib.request.urlopen(req, timeout=15)
        print("[ok] push ntfy enviado")
    except Exception as e:
        print(f"[warn] falha ao enviar ntfy: {e}", file=sys.stderr)


def alertar_email(numero_registro, nr_solicitacao, teste=False):
    host = os.environ.get("SMTP_HOST")
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = os.environ.get("SMTP_USER")
    password = os.environ.get("SMTP_PASSWORD")
    dest = os.environ.get("ALERT_EMAIL_TO")
    if not all([host, user, password, dest]):
        print("[warn] SMTP nao configurado (host/user/password/dest), pulando e-mail", file=sys.stderr)
        return
    prefixo = "[TESTE] " if teste else ""
    body = (
        f"{prefixo}O registro {numero_registro} apareceu no Mediador (numero da solicitacao: {nr_solicitacao}).\n\n"
        f"Prazo de 10 dias para protocolar a renuncia comeca a contar a partir de agora.\n\n"
        f"Confirme em: {LANDING_URL}"
    )
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = f"{prefixo}URGENTE: CCT publicada no Mediador - 10 dias para renuncia"
    msg["From"] = user
    msg["To"] = dest
    try:
        with smtplib.SMTP(host, port, timeout=20) as server:
            server.starttls()
            server.login(user, password)
            server.sendmail(user, [dest], msg.as_string())
        print("[ok] e-mail enviado")
    except Exception as e:
        print(f"[warn] falha ao enviar e-mail: {e}", file=sys.stderr)


def disparar_alerta(numero_registro, nr_solicitacao, teste=False):
    alertar_ntfy(numero_registro, nr_solicitacao, teste=teste)
    alertar_email(numero_registro, nr_solicitacao, teste=teste)


def modo_teste():
    print("=== MODO TESTE: gerando alerta falso pra validar o pipeline ===")
    numero_falso = f"{UF}{BASE_NUM:06d}/{ANO_ALVO}"
    solicitacao_falsa = "MR000000/0000-TESTE"
    disparar_alerta(numero_falso, solicitacao_falsa, teste=True)
    print("=== fim do modo teste ===")


def modo_real():
    session_cookie = nova_sessao()
    inicio = max(1, BASE_NUM - RANGE_JANELA)
    fim = BASE_NUM + RANGE_JANELA

    print(f"Varrendo {UF}{inicio:06d}/{ANO_ALVO} ate {UF}{fim:06d}/{ANO_ALVO}...")
    achados = 0
    for n in range(inicio, fim + 1):
        numero = f"{UF}{n:06d}/{ANO_ALVO}"
        try:
            achou, nr_solicitacao = consultar_registro(numero, session_cookie)
        except Exception as e:
            print(f"[erro] {numero}: {e}", file=sys.stderr)
            continue

        if not achou:
            continue

        achados += 1
        resumo = buscar_resumo_texto(nr_solicitacao, session_cookie)
        if CNPJ_ALVO in resumo:
            print(f"[MATCH] {numero} -> solicitacao {nr_solicitacao} contem o CNPJ alvo!")
            disparar_alerta(numero, nr_solicitacao, teste=False)
        else:
            print(f"[existe, mas nao e o nosso] {numero} -> {nr_solicitacao}")

    print(f"Fim da varredura. {achados} registro(s) existente(s) nesta faixa, checados contra o CNPJ alvo.")


def main():
    if TEST_MODE:
        modo_teste()
    else:
        modo_real()


if __name__ == "__main__":
    main()
