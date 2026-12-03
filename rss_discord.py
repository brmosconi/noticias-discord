#!/usr/bin/env python3
"""Lê os feeds de um arquivo OPML e posta as notícias novas em canais do Discord via webhook.

Configuração em config.toml. As URLs dos webhooks vêm de variáveis de ambiente
(no GitHub, dos "secrets" do repositório).

Variáveis úteis para testar no seu PC:
  DRY_RUN=1   -> mostra no terminal o que seria postado, sem enviar nada nem salvar o estado.
"""
import calendar
import hashlib
import html
import json
import os
import re
import sys
import time
import tomllib
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import feedparser
import requests

BASE = Path(__file__).resolve().parent
ARQUIVO_ESTADO = BASE / "state" / "seen.json"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) noticias-discord/1.0"
MAX_IDS_POR_FEED = 500
FEEDER_NS = "https://nononsenseapps.com/feeder"
DRY_RUN = os.environ.get("DRY_RUN") == "1"


# ---------------------------------------------------------------- configuração

def ler_config():
    with open(BASE / "config.toml", "rb") as f:
        cfg = tomllib.load(f)
    cfg.setdefault("opml", "feeds.opml")
    cfg.setdefault("max_idade_horas", 24)
    cfg.setdefault("max_por_execucao", 25)
    cfg.setdefault("silenciar_primeira_leitura", True)
    cfg.setdefault("bloquear", [])
    cfg.setdefault("ignorar_feeds", [])
    cfg.setdefault("nome_do_bot", "Notícias")
    cfg.setdefault("categorias", {})
    return cfg


def ler_opml(caminho):
    """Devolve a lista de feeds (com a pasta/categoria de cada um) e os bloqueios do Feeder."""
    body = ET.parse(caminho).getroot().find("body")
    feeds = []

    def percorrer(no, categoria):
        for o in no.findall("outline"):
            url = (o.get("xmlUrl") or "").strip()
            nome = (o.get("title") or o.get("text") or "").strip()
            if url:
                feeds.append({"titulo": nome or url, "url": url, "categoria": categoria})
            else:
                percorrer(o, nome)

    percorrer(body, None)
    bloqueios = [b.get("pattern") for b in body.iter(f"{{{FEEDER_NS}}}blocked") if b.get("pattern")]
    return feeds, bloqueios


def ler_estado():
    try:
        return json.loads(ARQUIVO_ESTADO.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def salvar_estado(estado):
    ARQUIVO_ESTADO.parent.mkdir(parents=True, exist_ok=True)
    ARQUIVO_ESTADO.write_text(json.dumps(estado, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


# ---------------------------------------------------------------- leitura dos feeds

def baixar(feed):
    try:
        r = requests.get(feed["url"], headers={"User-Agent": USER_AGENT}, timeout=25)
        r.raise_for_status()
        dados = feedparser.parse(r.content)
        if not dados.entries and dados.bozo:
            return feed, None, f"feed inválido ({dados.bozo_exception})"
        return feed, dados, None
    except Exception as e:  # noqa: BLE001 - um feed com problema não pode derrubar os outros
        return feed, None, str(e)[:200]


def id_do_item(e):
    chave = e.get("id") or e.get("link") or e.get("title") or ""
    return hashlib.sha1(chave.encode("utf-8")).hexdigest()[:16]


def data_do_item(e):
    for campo in ("published_parsed", "updated_parsed"):
        t = e.get(campo)
        if t:
            return calendar.timegm(t)
    return None


def limpar_html(texto, limite):
    texto = re.sub(r"<[^>]+>", " ", texto or "")
    texto = re.sub(r"\s+", " ", html.unescape(texto)).strip()
    return texto if len(texto) <= limite else texto[: limite - 1].rstrip() + "…"


def imagem_do_item(e):
    for m in (e.get("media_thumbnail") or []) + (e.get("media_content") or []):
        url = m.get("url")
        if url and (m.get("medium") in (None, "image") or "image" in (m.get("type") or "")):
            return url
    for enc in e.get("enclosures") or []:
        if "image" in (enc.get("type") or "") and enc.get("href"):
            return enc["href"]
    conteudo = (e.get("content") or [{}])[0].get("value", "") + (e.get("summary") or "")
    m = re.search(r'<img[^>]+src=["\']([^"\']+)', conteudo)
    if m and m.group(1).startswith("http"):
        return html.unescape(m.group(1))
    return None


def cor_da_fonte(nome):
    # Cada site ganha sempre a mesma cor na barrinha lateral do card
    return int(hashlib.md5(nome.encode("utf-8")).hexdigest()[:6], 16)


def montar_card(feed, e, quando):
    card = {
        "title": limpar_html(e.get("title") or "(sem título)", 256),
        "url": e.get("link"),
        "description": limpar_html(e.get("summary") or "", 280),
        "color": cor_da_fonte(feed["titulo"]),
        "author": {"name": feed["titulo"][:256]},
    }
    if quando:
        card["timestamp"] = datetime.fromtimestamp(quando, timezone.utc).isoformat()
    img = imagem_do_item(e)
    if img:
        card["image"] = {"url": img}
    if not card["description"]:
        del card["description"]
    return card


# ---------------------------------------------------------------- envio ao Discord

def postar(webhook, payload):
    for _ in range(6):
        r = requests.post(webhook, json=payload, timeout=25)
        if r.status_code == 429:  # limite de mensagens do Discord: espera e tenta de novo
            try:
                espera = float(r.headers.get("Retry-After") or r.json().get("retry_after", 2))
            except ValueError:
                espera = 2
            time.sleep(espera + 0.5)
            continue
        if r.status_code >= 400:
            print(f"  ! Discord recusou ({r.status_code}): {r.text[:200]}")
            return False
        return True
    return False


# ---------------------------------------------------------------- principal

def main():
    cfg = ler_config()
    feeds, bloqueios_opml = ler_opml(BASE / cfg["opml"])
    bloqueios = [b.lower() for b in list(cfg["bloquear"]) + bloqueios_opml]
    ignorar = {x.strip().lower() for x in cfg["ignorar_feeds"]}
    estado = ler_estado()
    agora = time.time()
    idade_max = cfg["max_idade_horas"] * 3600

    # Quais categorias têm webhook configurado
    destinos = {}
    for categoria, segredo in cfg["categorias"].items():
        url = os.environ.get(segredo, "").strip()
        if url or DRY_RUN:
            destinos[categoria] = url
        else:
            print(f"Aviso: categoria '{categoria}' sem webhook (segredo {segredo} vazio) — pulada.")
    if not destinos:
        print("Nenhuma categoria com webhook configurado. Veja o LEIA-ME.")
        return 1

    feeds = [
        f for f in feeds
        if f["categoria"] in destinos
        and f["titulo"].lower() not in ignorar
        and f["url"].lower() not in ignorar
    ]
    print(f"Lendo {len(feeds)} feeds de {len(destinos)} categoria(s)...")

    with ThreadPoolExecutor(max_workers=8) as pool:
        resultados = list(pool.map(baixar, feeds))

    novos_por_categoria = {c: [] for c in destinos}
    falhas = []
    for feed, dados, erro in resultados:
        if erro:
            falhas.append(f"{feed['titulo']}: {erro}")
            continue
        registro = estado.get(feed["url"])
        primeira_vez = registro is None
        vistos = set(registro or [])
        ids_atuais = []
        for e in dados.entries:
            iid = id_do_item(e)
            ids_atuais.append(iid)
            if iid in vistos or (primeira_vez and cfg["silenciar_primeira_leitura"]):
                continue
            quando = data_do_item(e)
            titulo = (e.get("title") or "").lower()
            if quando and agora - quando > idade_max:
                continue
            if any(b in titulo for b in bloqueios):
                continue
            novos_por_categoria[feed["categoria"]].append((quando or agora, iid, feed, e))
        # Guarda tudo que está no feed agora; o que for postado/pulado não volta mais
        estado[feed["url"]] = list(dict.fromkeys(ids_atuais + list(registro or [])))[:MAX_IDS_POR_FEED]

    # Itens que falharem no envio saem da lista de vistos para tentar de novo na próxima
    total = 0
    for categoria, itens in novos_por_categoria.items():
        itens.sort(key=lambda x: x[0])
        if len(itens) > cfg["max_por_execucao"]:
            print(f"[{categoria}] {len(itens)} novas; postando só as {cfg['max_por_execucao']} mais recentes.")
            itens = itens[-cfg["max_por_execucao"]:]
        links_enviados = set()
        for quando, iid, feed, e in itens:
            link = e.get("link")
            if link and link in links_enviados:
                continue
            card = montar_card(feed, e, quando)
            if DRY_RUN:
                print(f"  [{categoria}] {feed['titulo']}: {card['title']}  <{link}>")
                ok = True
            else:
                ok = postar(destinos[categoria], {"username": cfg["nome_do_bot"], "embeds": [card]})
                time.sleep(0.6)
            if ok:
                total += 1
                links_enviados.add(link)
            else:
                estado[feed["url"]] = [x for x in estado[feed["url"]] if x != iid]

    print(f"Postadas: {total} notícia(s).")
    if falhas:
        print(f"{len(falhas)} feed(s) com problema nesta rodada:")
        for f in falhas:
            print("  -", f)
    if not DRY_RUN:
        salvar_estado(estado)
    return 0


if __name__ == "__main__":
    sys.exit(main())
