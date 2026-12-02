#!/usr/bin/env python3
"""Copia data/editorial.json e data/live.json para dentro do index.html (cópia de segurança).

A página sempre tenta ler os arquivos em data/ primeiro; a cópia embutida só é usada
quando eles não estão acessíveis (por exemplo, ao abrir o HTML direto do computador).
"""
import json, os, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
html_path = os.path.join(ROOT, "index.html")
html = open(html_path, encoding="utf-8").read()
for tag, fname, sid in (("ED", "editorial.json", "seed-ed"), ("LIVE", "live.json", "seed-live")):
    data = json.load(open(os.path.join(ROOT, "data", fname), encoding="utf-8"))
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    block = f'<!--SEED:{tag}--><script type="application/json" id="{sid}">{blob}</script><!--/SEED:{tag}-->'
    html, n = re.subn(rf"<!--SEED:{tag}-->.*?<!--/SEED:{tag}-->", lambda m: block, html, flags=re.S)
    assert n == 1, f"marcador SEED:{tag} não encontrado"
open(html_path, "w", encoding="utf-8").write(html)
print("index.html atualizado:", len(html), "bytes")
