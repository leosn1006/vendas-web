"""Gera static/apps/ferroefe/app.js a partir do JS do site do Bruno (repo gloria-play, site/index.html).

Uso (fora do Docker): python3 scripts/ferroefe/gerar_app_js.py <caminho do index.html do Bruno>

O código do Bruno fica como está ("separar sem reescrever"); só trocamos, por substituições conferidas (cada
trecho tem que aparecer exatamente uma vez, senão o script para):
- os dados embutidos (100 letras) → window.FF, que a página do app manda sem as letras; a letra de cada
  música vem de /app/ferroefe/letra/<k>.json quando ela toca;
- caminhos img/ e audio/ → /static/apps/ferroefe/img/*.webp e /app/ferroefe/audio/<k>.mp3?v=<versão>;
- "Épico viking" → "Épico de guerra";
- pré-carga da próxima música, conferência da sessão num erro de áudio, "Sair" e "Seu acesso vale até".
"""
import re
import sys
from pathlib import Path

DESTINO = Path(__file__).resolve().parents[2] / 'static' / 'apps' / 'ferroefe' / 'app.js'


def trocar(js: str, antigo: str, novo: str) -> str:
    n = js.count(antigo)
    if n != 1:
        sys.exit(f'Trecho encontrado {n} vezes (esperado 1): {antigo[:80]!r}')
    return js.replace(antigo, novo)


def main(index_html: str) -> None:
    html = Path(index_html).read_text(encoding='utf-8')
    js = html[html.rfind('<script>') + len('<script>'):html.rfind('</script>')]
    linhas = js.split('\n')

    # Linha dos dados embutidos (RAW e SINC) e a dos versículos (PAL): saem do JS.
    i_raw = next(n for n, l in enumerate(linhas) if l.startswith('const $=i=>document.getElementById(i),RAW='))
    linhas[i_raw] = ("const $=i=>document.getElementById(i),FF=window.FF||{},RAW=FF.musicas||[],SINC={},"
                     "P=FF.prefixo||'',IMG='/static/apps/ferroefe/img/';")
    i_pal = next(n for n, l in enumerate(linhas) if l.startswith('const PAL='))
    linhas[i_pal] = "const PAL=(FF.palavras&&FF.palavras.length)?FF.palavras:[{t:'',r:'',v:''}];"
    js = '\n'.join(linhas)

    js = trocar(js, '"Épico viking"', '"Épico de guerra"')
    js = trocar(js, "'Épico viking':3", "'Épico de guerra':3")
    # Capa que não existe mais na lista não pode derrubar o app.
    js = trocar(js, '.forEach(([t,c])=>by(t).c=c);', '.forEach(([t,c])=>{const s=by(t);if(s)s.c=c});')
    js = trocar(js, "i=all.findIndex(s=>s.t=='Inabalável')", "i=Math.max(0,all.findIndex(s=>s.t=='Inabalável'))")
    js = trocar(js, "localStorage.getItem('fav')", "localStorage.getItem('ferroefe_fav')")
    js = trocar(js, "localStorage.setItem('fav',", "localStorage.setItem('ferroefe_fav',")
    # Imagens: WebP (as fotos grandes em 900 px).
    js = trocar(js, '<img src="img/${c}.jpg" alt="" loading="lazy">', '<img src="${IMG}${c}.webp" alt="" loading="lazy">')
    js = trocar(js, '<img src="img/hero.jpg" alt="">', '<img src="${IMG}hero-900.webp" alt="">')
    js = trocar(js, '<img src="img/cruz.jpg" alt="">', '<img src="${IMG}cruz.webp" alt="" loading="lazy">')
    js = trocar(js, '<img src="img/maosora.jpg" alt="">', '<img src="${IMG}maosora.webp" alt="" loading="lazy">')
    js = trocar(js, '<img src="img/${l.c}.jpg" alt="">', '<img src="${IMG}${l.c}.webp" alt="" loading="lazy">')
    js = trocar(js, "new URL('img/'+s.c+'.jpg',location.href).href,sizes:'512x512',type:'image/jpeg'",
                "new URL(IMG+s.c+'.webp',location.href).href,sizes:'560x560',type:'image/webp'")
    # Início: validade do acesso e "Sair" no fim da página (sem contador regressivo, decisão de 30/12/2026).
    js = trocar(js, ".map(sc).join('')}</div></div>`,\nsearch:",
                ".map(sc).join('')}</div><p class=\"soft\" style=\"margin-top:40px\">Seu acesso vale até ${FF.expira||''}."
                "</p><button class=\"chip\" data-sair=\"1\" style=\"margin-top:12px\">Sair deste aparelho</button></div>`,\nsearch:")
    # Só existe a área de dentro nesta página (a de vendas é /ferroefe).
    js = trocar(js, "$('venda').hidden=true;$('app').hidden=false;", "$('app').hidden=false;")
    js = trocar(js, "if(d.sale){$('app').hidden=true;$('venda').hidden=false;scrollTo(0,0)}",
                "if(d.sale)show('home');if(d.sair)sair();")
    js = trocar(js, "$('wall').innerHTML=LE.map(lc).join('');draw();", "draw();show('home');")
    # Letra: buscada quando a música toca (e a da próxima, na pré-carga).
    js = trocar(js, "const src=s=>s.k,line=()=>SINC[q[i].k];let lk=-1;",
                "const src=s=>s.k,line=()=>SINC[q[i].k]||[];let lk=-1;\n"
                "const url=s=>`${P}/audio/${s.k}.mp3?v=${s.ver}`;\n"
                "const sessao=()=>fetch(P+'/sessao',{credentials:'same-origin',cache:'no-store'}).then(r=>{if(r.status==401)location.href=P+'/entrar';else if(r.status==403)location.reload()}).catch(()=>{});\n"
                "const sair=()=>fetch(P+'/sair',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:'{}'}).finally(()=>location.href=P+'/entrar');\n"
                "const letra=s=>{if(!s||SINC[s.k])return;SINC[s.k]=[];fetch(`${P}/letra/${s.k}.json?v=${s.vl}`,{credentials:'same-origin'})"
                ".then(r=>r.ok?r.json():Promise.reject(r.status)).then(l=>{SINC[s.k]=l;if(q[i]===s){const y=document.querySelector('.lyr');"
                "if(y){y.innerHTML=l.map(w=>`<p>${w[1]}</p>`).join('');lk=-1;tick()}}})"
                ".catch(x=>{delete SINC[s.k];if(x==401||x==403)sessao()})};")
    js = trocar(js, "const draw=()=>{lk=-1;const s=q[i];", "const draw=()=>{lk=-1;const s=q[i];letra(s);")
    # findLastIndex só existe no iOS 15.4+: no iPhone mais antigo a tela ficava preta (o erro parava o início).
    js = trocar(js, "const k=line().findLastIndex(x=>x[0]<=t+.25);",
                "const L=line();let k=L.length-1;while(k>=0&&!(L[k][0]<=t+.25))k--;")
    js = trocar(js, "if(k!=lk){lk=k;const y=document.querySelector('.lyr');",
                "if(k!=lk){const y=document.querySelector('.lyr');if(!y||!y.children.length)return;lk=k;")
    js = trocar(js, "au.src='audio/'+src(s)+'.mp3'", "au.src=url(s)")
    # Pré-carga da próxima música quando faltam 20 s: sem pausa entre faixas (e o arquivo fica no cache).
    js = trocar(js, "au.addEventListener('ended',()=>step(1));",
                "au.addEventListener('ended',()=>step(1));\n"
                "const pre=new Audio();pre.preload='auto';let preK='';\n"
                "au.addEventListener('timeupdate',()=>{const s=q[(i+1)%q.length];if(!s||preK==s.k||!au.duration||au.duration-au.currentTime>20)return;preK=s.k;pre.src=url(s);pre.load();letra(s)});\n"
                "au.addEventListener('error',()=>{if(au.getAttribute('src'))sessao()});")

    for proibido in ('img/', "'audio/", 'viking', '$(\'venda\')', '$(\'wall\')'):
        resto = js.replace('/static/apps/ferroefe/img/', '')
        if proibido in resto:
            sys.exit(f'Sobrou {proibido!r} no JS gerado')
    DESTINO.write_text('// Gerado por scripts/ferroefe/gerar_app_js.py a partir do site do Bruno. Não editar à mão.\n'
                       + js.strip() + '\n', encoding='utf-8')
    print(f'{DESTINO} ({len(js) // 1024} KB)')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
