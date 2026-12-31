# Capítulos das novelas (docs/NOVELAS.md). Nunca acessível direto: só o app libera, devolvendo
# X-Accel-Redirect: /_novelas/<slug>/capNN.mp4 depois de conferir se o capítulo está liberado.
# O nginx manda o arquivo (com Range, que o iPhone exige) sem ocupar os workers do Gunicorn.
location /_novelas/ {
    internal;
    alias /usr/share/nginx/novelas/;
    types {
        video/mp4  mp4;
        text/vtt   vtt;
    }
    charset utf-8;
    charset_types text/vtt;
    add_header Cache-Control "private, max-age=3600";
}

# Ferro e Fé: mesma ideia, incluída daqui para valer em todo bloco 443 sem include novo.
include /etc/nginx/conf.d/ferroefe.inc;

# Vídeos da página em vídeo da Música: mesma ideia (todo bloco 443), arquivos públicos com cache longo.
include /etc/nginx/conf.d/musica-video.inc;
