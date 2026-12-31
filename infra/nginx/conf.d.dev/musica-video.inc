# Vídeos da página em vídeo da Música (/musica/v2 e o grupo "vídeo" do teste A/B em /musica/; docs/MUSICA_VIDEO.md).
# Públicos (como os outros arquivos estáticos da Música), mas servidos pelo nginx, não pelo Flask: são 43 MB no caminho
# inteiro e o iPhone pede cada vídeo em vários pedaços (Range) — pelo Gunicorn, ocupariam os 4 workers do site todo.
# ^~ para nenhuma location de expressão regular do bloco passar na frente. A URL leva ?v= (macro arq de video.html):
# vídeo trocado = ?v= novo, por isso o cache pode ser longo e "immutable".
location ^~ /musica/static/video/ {
    alias /usr/share/nginx/musica-video/;
    types {
        video/mp4   mp4;
        image/jpeg  jpg;
    }
    expires 30d;
    add_header Cache-Control "public, immutable";
    # add_header aqui dentro desliga os do bloco server: repetir os de segurança (iguais aos do default.conf).
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
}
