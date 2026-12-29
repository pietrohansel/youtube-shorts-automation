Como usar a fila de links
=========================

1) Coloque os links em:
   pasta do youtube/fila/links.txt
   (1 link por linha; use links.example.txt como modelo)

2) Processe a fila com o script da pasta youtube_uploader/:
   - Baixa o vídeo da fonte (yt-dlp)
   - Gera Shorts verticais (9:16) com legenda e áudio normalizado
   - Salva os MP4 em final/
   - O agendador envia/agenda no YouTube nos horários configurados
   - Remove o link de links.txt depois que o processamento termina

Pastas de trabalho (relativas à raiz do projeto):
- youtube_uploader/ -> scripts, token, metadados e estado dos uploads
- final/             -> Shorts prontos/exportados
- trabalho/          -> arquivos temporários e fontes baixadas
- pasta do youtube/fila/links.txt -> fila de links

Observações:
- Use apenas vídeos que você tem direito de publicar.
- Os arquivos de segredo (client_secret.json, token.json) e os estados
  locais não devem ser versionados no Git.
