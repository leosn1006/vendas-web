# Músicas do Ferro e Fé (docs/FERROEFE.md). Nunca acessíveis direto: só o app libera, devolvendo
# X-Accel-Redirect: /_ferroefe/audio/<k>.mp3 depois de conferir a sessão e a licença (ou se é uma das 3 amostras).
# O nginx manda o arquivo (com Range, que o iPhone exige) sem ocupar os workers do Gunicorn.
# Cache de 30 dias só no aparelho: a URL pública leva ?v=<data do mp3>, então música refeita é baixada de novo.
location /_ferroefe/ {
    internal;
    alias /usr/share/nginx/ferroefe/;
    types {
        audio/mpeg  mp3;
    }
    add_header Cache-Control "private, max-age=2592000";
    # add_header aqui dentro desliga os do bloco server: repetir os de segurança (iguais aos do default.conf).
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
}
