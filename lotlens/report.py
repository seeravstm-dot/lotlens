from html import escape


def render(result, reverse=None):
    source = escape(result["source"])
    labels = {"confirmed": "Связь подтверждена", "unknown": "Не хватает данных",
              "not_linked": "Связь не найдена"}
    colors = {"confirmed": "#ffac99", "unknown": "#f9db84", "not_linked": "#a4cdec"}
    inv = {"shipped": "Отгружено", "stock": "На складе"}
    cards = []
    sections = []
    for key, group in result["groups"].items():
        total = sum(group.values())
        count = " · ".join(f"{inv[k]}: {v:,}" for k,v in group.items())
        cards.append(f'<article style="--accent:{colors[key]}"><h2>{labels[key]}</h2>'
                     f'<strong>{total:,}</strong><p>{count}</p></article>')
        rows = []
        for e in result["evidence"][key]:
            line = " → ".join(escape(p) for p in e["witness"])
            line = line or "Нет наблюдаемого пути от указанной партии."
            rows.append(f'<details><summary><b>{escape(e["unit"])}</b> · {inv[e["inventory"]]}</summary>'
                        f'<p class="path">{line}</p></details>')
        sections.append(f'<section><h2>{labels[key]}</h2>{"".join(rows) or "<p>Примеров нет.</p>"}</section>')
    review = ""
    if reverse:
        proofs = "".join(f'<li class="path">{" → ".join(escape(p) for p in row["witness"])}</li>'
                         for row in reverse["purchases"])
        review = (f'<section><h2>Из чего собран экземпляр</h2><p>{escape(reverse["lot"])} · '
                  f'исходных закупок: {reverse["purchase_count"]} · пробелов: '
                  f'{reverse["incomplete_count"]}</p><ul>{proofs}</ul></section>')
    total = sum(sum(g.values()) for g in result["groups"].values())
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LotLens · Карта удержания</title><style>
:root{{color-scheme:dark;--panel:#152434;--line:#2e4458;--text:#edf5fd;--muted:#a2b6c9}}
*{{box-sizing:border-box}}body{{margin:0;background:#0a1520;color:var(--text);font:17px/1.5 system-ui,sans-serif}}
main{{max-width:1080px;padding:38px 22px;margin:auto}}header{{margin-bottom:20px}}p{{color:var(--muted)}}
.eyebrow{{letter-spacing:.17em;font-size:.76rem;color:#9acfe8;font-weight:700}}h1{{font-size:clamp(2.1rem,7vw,4rem);margin:.35em 0;line-height:1.08}}
h2{{font-size:1.15rem;margin:.1em 0 .6em}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px}}
article,section{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:17px}}
article strong{{font-size:2.3rem;color:var(--accent)}}section{{margin-top:14px}}details{{border-top:1px solid var(--line);padding:8px 0}}
summary{{cursor:pointer;color:#e5effa;font-size:.95rem}}.path{{overflow-wrap:anywhere;font: .89rem/1.5 ui-monospace,monospace}}
.note{{border-left:4px solid #e7bb56;padding-left:13px}}
</style><main><header><div class="eyebrow">LOTLENS / СИНТЕТИЧЕСКИЙ СЦЕНАРИЙ</div>
<h1>Партия под подозрением</h1><p>Партия <b>{source}</b> · {total:,} готовых экземпляров в снимке ·
{result["graph"]["edges"]:,} производственных связей</p></header>
<div class="cards">{"".join(cards)}</div>
<p class="note">"Связь не найдена" не означает "можно выпускать". Решение по удержанию принимает служба качества.</p>
{"".join(sections)}{review}</main></html>"""
